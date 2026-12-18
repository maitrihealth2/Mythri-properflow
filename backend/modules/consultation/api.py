import uuid
import time
import asyncio
import re
from datetime import datetime
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, BackgroundTasks, WebSocket, WebSocketDisconnect, Request, Query
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session
from pydantic import BaseModel
from modules.authentication.service import decode_token

from core.database.models import get_db, Session as DBSession, Message, MessageEmotion, MessageAnalysis, ResponseMetadata, RiskLog, User, ExerciseLog, UserPersonaProfile, UserOnboarding
from providers.sarvam.sarvam_client import stream_chat_with_mythri
from rag.brain.emotion_detector import detect_emotion, detect_emotion_heuristic
from rag.brain.analyst import should_skip_assessor, assess_turn
from rag.brain.pattern_analyzer import analyze_patterns
from providers.sarvam.voice_client import get_language_prompt
from safety.crisis_handler import check_for_crisis
from modules.profile.service import get_persona_summary, update_persona
from rag.brain.state_tracker import tracker
from modules.authentication.api import get_current_user, get_approved_user
from modules.dashboard.api import broadcast_event
from core.logger.terminal import CommandCenter
from modules.consultation.support_router import route as support_route
from modules.consultation.turn_gate import (
    TurnComplexity,
    classify_turn_complexity,
    history_limit_for,
)

try:
    from rag.knowledge.retriever import retrieve_context, is_knowledge_base_ready
    RAG_AVAILABLE = is_knowledge_base_ready()
    if RAG_AVAILABLE:
        print("[RAG] Knowledge base loaded")
    else:
        print("[RAG] Not ready — run: python -m modules.knowledge.loader")
except Exception as e:
    print(f"[RAG] Not available: {e}")
    RAG_AVAILABLE = False
    def retrieve_context(query, n_results=3): return ""

router = APIRouter(prefix="/api/consultation", tags=["consultation"])


class StartSessionResponse(BaseModel):
    session_id: str
    message: str
    is_first_session: bool = False


class ChatRequest(BaseModel):
    session_id: str
    message: str
    language: str = "en-IN"


class ChatResponse(BaseModel):
    response: str
    is_crisis: bool
    helplines: list[str]
    session_id: str
    emotion: str
    emotion_emoji: str
    emotion_score: float
    rag_used: bool
    exercise_state: str = "idle"
    exercise_type: str | None = None




@router.post("/start", response_model=StartSessionResponse)
async def start_session(
    current_user: User = Depends(get_approved_user),
    db: Session = Depends(get_db),
):
    from core.database.models import SessionSummary

    def _create_session_and_last_summary():
        token = str(uuid.uuid4())
        new_session = DBSession(user_id=current_user.id, session_token=token, channel="web")
        db.add(new_session)
        db.commit()
        db.refresh(new_session)

        has_prior = (
            db.query(DBSession.id)
            .filter(DBSession.user_id == current_user.id, DBSession.id != new_session.id)
            .first()
            is not None
        )
        summary_data = None
        if has_prior:
            last_sum = (
                db.query(SessionSummary)
                .filter(SessionSummary.user_id == current_user.id)
                .order_by(SessionSummary.created_at.desc())
                .first()
            )
            if last_sum:
                summary_data = {
                    "main_topics": last_sum.main_topics,
                    "emotional_progression": last_sum.emotional_progression,
                    "unresolved_topics": last_sum.unresolved_topics,
                    "important_context": last_sum.important_context,
                }
        return new_session.id, token, (not has_prior), summary_data

    session_id, token, is_first, last_summary = await asyncio.to_thread(_create_session_and_last_summary)

    # Initialize state tracker for this session
    tracker.init_session(session_id, is_first_session=is_first)

    # ── Background check: Auto-summarize previous session if it closed without explicit end ──
    if not is_first:
        async def _bg_check_prior_session():
            def _check_prior_session():
                from sqlalchemy import func
                from core.database.models import SessionLocal, Session as DBSess, SessionSummary as DSS, Message as DBM
                with SessionLocal() as sdb:
                    row = (
                        sdb.query(DBSess.id)
                        .outerjoin(DSS, DSS.session_id == DBSess.id)
                        .join(DBM, DBM.session_id == DBSess.id)
                        .filter(
                            DBSess.user_id == current_user.id,
                            DBSess.id != session_id,
                            DSS.id.is_(None),
                        )
                        .group_by(DBSess.id, DBSess.started_at)
                        .having(func.count(DBM.id) >= 2)
                        .order_by(DBSess.started_at.desc())
                        .first()
                    )
                    return row[0] if row else None
            try:
                prior_unsum_id = await asyncio.to_thread(_check_prior_session)
                if prior_unsum_id:
                    from modules.memory.incremental_updater import update_living_context
                    asyncio.create_task(generate_session_summary(prior_unsum_id, current_user.id))
                    asyncio.create_task(update_living_context(current_user.id, prior_unsum_id))
            except Exception as bg_sum_err:
                print(f"[StartSession] Prior session summary check note: {bg_sum_err}")

        asyncio.create_task(_bg_check_prior_session())

    # ── Generate Dynamic Personalized Opening Message ────────────────────────
    preferred_name = current_user.username
    try:
        from modules.memory.unified_context import UnifiedCognitiveContextEngine
        from providers.llm.router import llm_router

        unified_engine = UnifiedCognitiveContextEngine()
        profile = await unified_engine.build_context_async(
            user_id=current_user.id,
            user_language=current_user.preferred_language,
        )
        preferred_name = profile.preferred_name or current_user.username

        if is_first:
            system_prompt = f"""You are Mythri, a warm, grounded, and deeply compassionate companion.
Your presence is calming, safe, and completely non-judgmental.

You are generating the very FIRST welcome message to {preferred_name} who just completed onboarding and entered their sanctuary.
1. Welcome them warmly and gently by their preferred name ({preferred_name}).
2. Create immediate comfort and safety: make them feel they can completely relax, slow down, and don't have to perform or explain themselves.
3. Keep it warm, comforting, and concise (35-65 words max, 2-3 short sentences).
4. End with a soft, open invitation (e.g. "Take a moment to settle in. Whenever you're ready, how is your day feeling so far?").
5. Do NOT sound like an intake form, bot, or robotic questionnaire."""
            messages = [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": f"USER NAME: {preferred_name}\n\n[Generate the warm first-session welcome message.]"},
            ]
        else:
            recent_context_desc = ""
            if last_summary:
                raw_topics = last_summary.get("main_topics")
                topics_str = ", ".join(raw_topics) if isinstance(raw_topics, list) else str(raw_topics or "")
                recent_context_desc = f"\nRECENT MEMORY CONTEXT FROM PREVIOUS CHAT:\n• Topics discussed: {topics_str}\n"
                if last_summary.get("important_context"):
                    recent_context_desc += f"• Key context: {last_summary['important_context']}\n"
                if last_summary.get("emotional_progression"):
                    recent_context_desc += f"• Emotional state: {last_summary['emotional_progression']}\n"
            elif profile.living_context_summary:
                recent_context_desc = f"\nRECENT MEMORY CONTEXT: {profile.living_context_summary}\n"

            system_prompt = f"""You are Mythri, a warm, genuine, and deeply caring companion.
Your tone is calm, grounded, and comforting.

You are generating the opening welcome message to {preferred_name} as they return for a new session.
1. Greet them warmly and lovingly by their preferred name ({preferred_name}).
2. Thoughtfully and naturally weave in a soft, caring nod to their recent conversation context or how they were doing in your last chat ({recent_context_desc.strip() if recent_context_desc else 'their recent journey'}).
   - Keep it subtle, natural, and empathetic (e.g., "Good to see you, [Name]. I was thinking about you and hoping things have felt a bit lighter since we last talked. How are you feeling today?").
   - Do NOT sound robotic or recite clinical bullet points. Speak like a real, attentive friend checking back in.
3. Keep it brief, comforting, and conversational (40-70 words max, 2-3 sentences).
4. End with a gentle, open invitation to see how they are right now."""

            messages = [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": f"USER NAME: {preferred_name}{recent_context_desc}\n\n[Generate the personalized, comforting opening greeting for this returning session.]"},
            ]

        initial_message = await asyncio.wait_for(
            llm_router.generate(messages, max_tokens=150, temperature=0.7),
            timeout=3.5,
        )

        if not initial_message or not initial_message.strip():
            raise Exception("LLM router returned an empty response")

    except Exception as e:
        print(f"[PERSONALIZED_GREETING_ERROR] {e}")
        if is_first:
            initial_message = (
                f"Welcome, {preferred_name}. I'm really glad you're here. "
                "Take a moment to settle in—there's no rush at all. Whenever you're ready, how is your day feeling so far?"
            )
        else:
            initial_message = f"Welcome back, {preferred_name}. Good to see you today. How are you feeling right now?"

    def _save_message(msg_text: str):
        from core.database.models import SessionLocal
        with SessionLocal() as mdb:
            ai_msg = Message(session_id=session_id, role="assistant", content=msg_text)
            mdb.add(ai_msg)
            mdb.commit()

    asyncio.create_task(asyncio.to_thread(_save_message, initial_message))

    return StartSessionResponse(
        session_id=token,
        message=initial_message,
        is_first_session=is_first,
    )


@router.post("/message")
async def send_message(
    req: ChatRequest,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    import time
    t_start = time.time()
    
    def _get_session():
        return db.query(DBSession).filter(
            DBSession.session_token == req.session_id,
            DBSession.user_id == current_user.id,
        ).first()
    session = _get_session()
    t_session = time.time()
    
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    asyncio.create_task(broadcast_event("TEXT_START", "Client Keyboard -> FastAPI", {"status": "received"}))
    CommandCenter.log_ai("TEXT_START", f"Processing message ({len(req.message)} chars)")

    crisis = check_for_crisis(req.message)
    if crisis.is_crisis:
        def _flag_crisis_session():
            session.is_crisis_flagged = True
            session.risk_level = "critical"
            session.risk_score = 1.0
            db.commit()

        await asyncio.to_thread(_flag_crisis_session)
        tracker.set_crisis_risk(session.id, "High")
        CommandCenter.log_ai("CRISIS_GATE", f"Pre-LLM crisis gate triggered for session={session.id}")

        helplines_list = list(crisis.helplines or [])
        helplines_text = "\n".join(f"• {h}" for h in helplines_list)
        base_crisis_msg = crisis.response or (
            "I am so deeply sorry you are feeling this way, but please know you are not alone right now. "
            "Your life is valuable, and there is help available immediately. Please reach out to these emergency services:"
        )
        crisis_full_text = f"{base_crisis_msg}\n\n{helplines_text}" if helplines_text else base_crisis_msg

        def _log_crisis_turn():
            from core.database.models import SessionLocal
            with SessionLocal() as cdb:
                try:
                    user_msg = Message(
                        session_id=session.id,
                        role="user",
                        content=req.message,
                        language=req.language,
                        is_crisis_flagged=True,
                    )
                    cdb.add(user_msg)
                    cdb.flush()

                    cdb.add(RiskLog(
                        session_id=session.id,
                        message_id=user_msg.id,
                        user_id=current_user.id,
                        trigger_phrase=crisis.trigger_phrase or req.message[:200],
                        system_response="Pre-LLM deterministic crisis gate triggered.",
                        helpline_shown=True,
                    ))

                    ai_msg = Message(
                        session_id=session.id,
                        role="assistant",
                        content=crisis_full_text,
                        language=req.language,
                        is_crisis_flagged=True,
                    )
                    cdb.add(ai_msg)
                    cdb.commit()
                except Exception as cerr:
                    cdb.rollback()
                    print(f"[CRISIS_GATE_LOG_ERROR] {cerr}")

        asyncio.create_task(asyncio.to_thread(_log_crisis_turn))

        async def _crisis_stream():
            import json
            yield json.dumps({
                "type": "initial_metadata",
                "is_crisis": True,
                "helplines": helplines_list,
                "emotion": "distress",
                "emotion_emoji": "🆘",
                "exercise_state": "idle",
                "exercise_type": None,
                "rag_used": False,
            }) + "\n"
            yield json.dumps({"type": "chunk", "text": crisis_full_text}) + "\n"
            yield json.dumps({"type": "metadata", "full_text": crisis_full_text}) + "\n"

        return StreamingResponse(_crisis_stream(), media_type="application/x-ndjson")

    # ── Cheap turn complexity classification (deterministic, zero LLM) ──────
    # Crisis result is already computed above and flows into the classifier.
    # This single value gates all downstream component activation.
    turn_complexity = classify_turn_complexity(req.message, crisis)
    CommandCenter.log_ai("TURN_GATE", f"complexity={turn_complexity.value}")

    # ── Input safety LLM — only when turn warrants it ────────────────────────
    # Crisis is already caught deterministically above.
    # TRIVIAL/CASUAL messages that cleared the crisis+safety-adjacent check
    # do not need an additional LLM safety call.
    if turn_complexity in (TurnComplexity.MEANINGFUL, TurnComplexity.SENSITIVE):
        from safety.safety_validator import evaluate_input_safety
        background_tasks.add_task(evaluate_input_safety, req.message)

    def _get_past_messages():
        from core.database.models import SessionLocal
        with SessionLocal() as local_db:
            past_msgs = local_db.query(Message).filter(
                Message.session_id == session.id
            ).order_by(Message.created_at.desc()).limit(30).all()
            past_msgs.reverse()
            # Map to dicts inside the session to prevent DetachedInstanceError
            return [{"role": "assistant" if m.role == "mythri" else m.role, "content": m.content} for m in past_msgs]

    def _fetch_rag():
        return retrieve_context(req.message) if RAG_AVAILABLE else ""

    def _get_emotion_sync():
        t_s = time.time()
        try:
            loop = asyncio.new_event_loop()
            emo = loop.run_until_complete(detect_emotion(req.message))
            loop.close()
            return emo, time.time() - t_s
        except Exception:
            return detect_emotion_heuristic(req.message), time.time() - t_s

    async def _run_crse_pipeline():
        from modules.memory.repository import MemoryRepository
        from modules.memory.unified_context import UnifiedCognitiveContextEngine
        from modules.memory.conversation_intent import ConversationSpeechActEngine
        from modules.memory.context_relevance import ContextRelevanceSelector

        unified_engine = UnifiedCognitiveContextEngine()
        speech_engine = ConversationSpeechActEngine()
        crse = ContextRelevanceSelector()

        unified_profile = await unified_engine.build_context_async(
            user_id=current_user.id, session_id=session.id, query=req.message,
            user_language=current_user.preferred_language
        )
        known_ents = set()
        if unified_profile.preferred_name: known_ents.add(unified_profile.preferred_name)
        for r in unified_profile.relationships:
            for word in r.split():
                clean_word = word.strip(".,;:!\"'")
                if clean_word and clean_word[0].isupper() and len(clean_word) > 2:
                    known_ents.add(clean_word)

        intent_analysis = speech_engine.analyze(req.message, known_entities=list(known_ents))
        selection = crse.select(
            message=req.message,
            intent=intent_analysis,
            profile=unified_profile,
            known_entities=list(known_ents),
        )
        return selection, unified_profile

    t_context_start = time.time()

    def _get_persona_sync():
        from core.database.models import SessionLocal
        with SessionLocal() as local_db:
            return get_persona_summary(local_db, current_user.id)

    # ── Adaptive context gathering based on TurnComplexity ───────────────────
    # TRIVIAL: skip CRSE, emotion LLM (use heuristic), and RAG injection.
    #          Only run a cheap DB fetch for compact returning-user context.
    # CASUAL/MEANINGFUL/SENSITIVE: run the full pipeline.

    if turn_complexity == TurnComplexity.TRIVIAL:
        # Heuristic emotion (no HF pipeline for pure greetings)
        emotion = detect_emotion_heuristic(req.message)
        emotion_latency = 0.0
        rag_context = ""          # No RAG for trivial turns
        selection = None
        unified_profile = None
        persona_summary = ""

        # Cheap returning-user compact context (one DB read, ~30-50 tok)
        compact_context = ""
        try:
            from core.database.models import SessionLocal, LivingUserContext
            def _get_compact_ctx():
                with SessionLocal() as local_db:
                    ctx = local_db.query(LivingUserContext).filter_by(
                        user_id=current_user.id
                    ).first()
                    if not ctx:
                        return ""
                    parts = []
                    if ctx.compact_summary:
                        parts.append(f"Recent: {ctx.compact_summary[:120]}")
                    elif ctx.recent_topic:
                        parts.append(f"Recent topic: {ctx.recent_topic}")
                    if ctx.baseline_distress and ctx.baseline_distress > 0.1:
                        parts.append(f"Mood baseline: {'elevated' if ctx.baseline_distress > 0.5 else 'normal'}")
                    return ", ".join(parts) if parts else ""
            compact_ctx_raw = await asyncio.to_thread(_get_compact_ctx)
            if compact_ctx_raw:
                compact_context = f"[RETURNING USER — COMPACT CONTEXT]\n{compact_ctx_raw}"
        except Exception as cc_err:
            print(f"[TurnGate] compact_context error: {cc_err}")
            compact_context = ""

        past = await asyncio.to_thread(_get_past_messages)
    else:
        # Full pipeline for CASUAL / MEANINGFUL / SENSITIVE
        compact_context = ""
        net_results = await asyncio.gather(
            asyncio.to_thread(_fetch_rag),
            asyncio.to_thread(_get_emotion_sync),
            asyncio.to_thread(_get_past_messages),
            _run_crse_pipeline(),
            asyncio.to_thread(_get_persona_sync),
            return_exceptions=True
        )

        rag_raw = net_results[0] if not isinstance(net_results[0], Exception) else ""
        emotion_res = net_results[1] if not isinstance(net_results[1], Exception) else (detect_emotion_heuristic(req.message), 0.0)
        emotion, emotion_latency = emotion_res
        past = net_results[2] if not isinstance(net_results[2], Exception) else []
        crse_res = net_results[3] if not isinstance(net_results[3], Exception) else (None, None)
        selection, unified_profile = crse_res
        persona_summary = net_results[4] if not isinstance(net_results[4], Exception) else ""

        # RAG: gate injection on relevance score, not just complexity.
        # ChromaDB query runs; we only inject results if they're actually relevant.
        # For CASUAL turns, skip injection even if RAG returned results
        # (casual messages rarely need therapy knowledge chunks).
        if turn_complexity == TurnComplexity.CASUAL:
            rag_context = ""  # Skip RAG injection for casual turns
        else:
            rag_context = rag_raw  # MEANINGFUL / SENSITIVE: inject if present
    
    t_context = time.time()

    memory_context = selection.to_prompt_block() if selection else ""
    memory_usage_mode = selection.selection_mode if selection else "SILENT_BACKGROUND"

    # PII Scrubbing & Prompt Injection Defense
    from security.pii_scrubber import scrub_pii
    from security.prompt_guard import scan_user_input

    prompt_scan = scan_user_input(req.message)
    if not prompt_scan.is_safe:
        print(f"[PROMPT_GUARD] {prompt_scan.reason}")

    scrubbed_message, _ = scrub_pii(req.message)

    history = past.copy() if past else []
    history.append({"role": "user", "content": scrubbed_message})

    tracker.update_emotion(session.id, emotion.label)
    tracker.record_message_length(session.id, len(req.message))
    if crisis.is_crisis: tracker.set_crisis_risk(session.id, "High")

    state = tracker.get_state(session.id)
    state_summary = tracker.get_summary(session.id)
    exercise_ctx = tracker.get_exercise_context(session.id)
    is_onboarding = state.is_onboarding
    lang_prompt = get_language_prompt(req.language)

    case_file = tracker.get_case_file(session.id)
    # ── Assessor skip decision ────────────────────────────────────────────────
    # Computed here in foreground so it can be passed to post_process_message.
    # This fixes the bug where should_skip_assessor() only set the strategy
    # but didn't prevent the background assess_turn() call.
    skip_assessor = (
        turn_complexity in (TurnComplexity.TRIVIAL, TurnComplexity.CASUAL)
        or should_skip_assessor(req.message, case_file)
    )
    if skip_assessor:
        msg_clean = req.message.strip().lower()
        greetings = ["hi", "hey", "hello", "yo", "sup", "good morning", "good night", "hola"]
        if "runtime_state" not in case_file: case_file["runtime_state"] = {}
        if any(g in msg_clean for g in greetings) and len(msg_clean.split()) <= 4 and len(past) <= 1:
            case_file["runtime_state"]["response_strategy"] = "GREETING"
        elif not case_file.get("runtime_state", {}).get("response_strategy"):
            case_file["runtime_state"]["response_strategy"] = "LISTEN"

    t_assessor = time.time()
    strategy = case_file.get("runtime_state", {}).get("response_strategy", "LISTEN")

    # ── Support Decision Router ───────────────────────────────────────────
    # Converts case_file into a concrete routing decision (TALK/GROUND/PROPOSE_EXERCISE/ESCALATE)
    support_decision = support_route(
        case_file=case_file,
        is_crisis=crisis.is_crisis,
        exercise_state=exercise_ctx.get("state", "idle"),
        current_message=req.message,
        current_emotion=emotion.label if emotion else "neutral",
    )
    print(f"[SUPPORT_DECISION] mode={support_decision.mode} exercise={support_decision.exercise_type} reason={support_decision.reason} confidence={support_decision.confidence:.2f}")

    # Override the raw strategy in case_file so the LLM sees the corrected strategy
    if "runtime_state" not in case_file:
        case_file["runtime_state"] = {}
    
    # Only override if the router downgraded/changed it
    if support_decision.mode in ("TALK", "AFFIRM", "LISTEN", "GROUND", "PROPOSE_EXERCISE", "ESCALATE"):
         case_file["runtime_state"]["response_strategy"] = support_decision.mode

    if support_decision.mode == "GROUND" and exercise_ctx.get("state", "idle") == "idle":
        exercise_type = support_decision.exercise_type or "GROUNDING"
        tracker.suggest_exercise(session.id, exercise_type=exercise_type, triggered_by="support_router", pre_emotion=emotion.label)
        db.add(ExerciseLog(
            session_id=session.id, user_id=current_user.id,
            exercise_type=exercise_type, triggered_by="support_router",
            state="suggested", pre_emotion=emotion.label,
        ))
    elif support_decision.mode == "ESCALATE" and not crisis.is_crisis:
        # Elevated risk but not full crisis — log for human review
        db.add(RiskLog(
            session_id=session.id, user_id=current_user.id,
            trigger_phrase=req.message[:200],
            system_response="Support router escalated: high risk level detected.",
            helpline_shown=False,
        ))
    elif support_decision.mode == "PROPOSE_EXERCISE":
        pass  # LLM handles the proposal via PROPOSE_EXERCISE strategy in system prompt
    elif exercise_ctx.get("state", "idle") != "idle":
        # If exercise was previously in progress but router moved on, reset
        if support_decision.mode not in ("GROUND", "PROPOSE_EXERCISE"):
            tracker.reset_exercise(session.id)

    if exercise_ctx.get("state") == "awaiting_feedback":
        _complete_exercise(db, session.id, current_user.id, emotion.label, req.message)
        tracker.reset_exercise(session.id)

    current_exercise_state = tracker.get_state(session.id).exercise_state
    db.commit()

    async def post_process_message(final_text: str):
        from core.database.models import SessionLocal
        try:
            def _persist_turn_messages():
                with SessionLocal() as bg_db:
                    user_msg = Message(
                        session_id=session.id,
                        role="user",
                        content=req.message,
                        language=req.language,
                        is_crisis_flagged=bool(crisis.is_crisis)
                    )
                    bg_db.add(user_msg)
                    bg_db.flush()

                    if crisis.is_crisis:
                        bg_db.add(RiskLog(
                            session_id=session.id,
                            message_id=user_msg.id,
                            user_id=current_user.id,
                            trigger_phrase=crisis.trigger_phrase or req.message[:200],
                            system_response="AI intervened with extreme comfort.",
                            helpline_shown=True,
                        ))

                    if emotion and emotion.label:
                        bg_db.add(MessageEmotion(message_id=user_msg.id, emotion_label=emotion.label, score=emotion.score))

                    from security.prompt_guard import scan_model_output
                    from core.database.models import record_audit_log
                    leak_check = scan_model_output(final_text)
                    safe_final_text = final_text
                    if not leak_check.is_safe:
                        print(f"[SYSTEM_LEAK_PREVENTED] {leak_check.reason}")
                        safe_final_text = "I am here to listen and support you. How can I best help you right now?"

                    ai_msg = Message(
                        session_id=session.id,
                        role="assistant",
                        content=safe_final_text,
                        language=req.language,
                        is_crisis_flagged=False
                    )
                    bg_db.add(ai_msg)
                    bg_db.flush()

                    if not leak_check.is_safe:
                        bg_db.add(RiskLog(
                            session_id=session.id,
                            message_id=ai_msg.id,
                            user_id=current_user.id,
                            trigger_phrase=f"[OUTPUT_PROMPT_LEAK] {leak_check.reason}: {final_text[:300]}",
                            system_response=safe_final_text,
                            helpline_shown=False,
                        ))
                        record_audit_log(
                            "OUTPUT_PROMPT_LEAK",
                            "safety",
                            severity="critical",
                            actor_type="system",
                            actor_id=str(current_user.id),
                            target_type="message",
                            target_id=str(ai_msg.id),
                            details=f"System prompt leak prevented in session {session.id}: {leak_check.reason}",
                            metadata_json={"session_id": session.id, "message_id": ai_msg.id, "risk_type": leak_check.risk_type},
                            db=bg_db,
                        )

                    runtime_state = case_file.get("runtime_state", {})
                    bg_db.add(ResponseMetadata(
                        message_id=ai_msg.id,
                        response_strategy=runtime_state.get("response_strategy", "LISTEN"),
                        reason_codes=runtime_state.get("reason_codes", []),
                        expected_effect=runtime_state.get("expected_effect", ""),
                        context_used=case_file
                    ))
                    bg_db.commit()
                    return user_msg.id, ai_msg.id

            user_msg_id, ai_msg_id = await asyncio.to_thread(_persist_turn_messages)

            # ── Output Safety Check ───────────────────────────────────────────
            # Only runs for MEANINGFUL / SENSITIVE turns — not for trivial responses
            # like "Hey! 😊" that clearly cannot violate safety rules.
            if turn_complexity in (TurnComplexity.MEANINGFUL, TurnComplexity.SENSITIVE):
                try:
                    from safety.safety_validator import evaluate_output_safety
                    safety_result = await evaluate_output_safety(req.message, final_text)
                    if not safety_result.get("is_safe", True):
                        violation = safety_result.get("violation_category", "unknown")
                        reason    = safety_result.get("reason", "")
                        print(f"[OUTPUT_SAFETY_VIOLATION] msg_id={ai_msg_id} category={violation} reason={reason}")
                        def _log_output_safety_violation():
                            from core.database.models import record_audit_log
                            with SessionLocal() as sdb:
                                sdb.add(RiskLog(
                                    session_id=session.id,
                                    message_id=ai_msg_id,
                                    user_id=current_user.id,
                                    trigger_phrase=f"[OUTPUT_SAFETY_VIOLATION:{violation}] {req.message[:200]}",
                                    system_response=f"Flagged ({violation}): {reason} | Draft: {final_text[:300]}",
                                    helpline_shown=False,
                                ))
                                sdb.commit()
                                record_audit_log(
                                    "OUTPUT_SAFETY_VIOLATION",
                                    "safety",
                                    severity="warning",
                                    actor_type="system",
                                    actor_id=str(current_user.id),
                                    target_type="message",
                                    target_id=str(ai_msg_id),
                                    details=f"Output safety violation ({violation}) on message {ai_msg_id}: {reason}",
                                    metadata_json={"session_id": session.id, "message_id": ai_msg_id, "violation_category": violation},
                                    db=sdb,
                                )
                        await asyncio.to_thread(_log_output_safety_violation)
                except Exception as e:
                    print(f"[OUTPUT_SAFETY_ERROR] {e}")


            # ── on_assistant_response hook ────────────────────────────────
            # Notifies MemoryManager that a response was generated (event hook)
            try:
                from modules.memory.manager import MemoryManager
                with SessionLocal() as mm_db:
                    mm = MemoryManager(db_session=mm_db)
                    mm.on_assistant_response(
                        user_id=current_user.id,
                        response=final_text,
                        session_id=session.id,
                    )
            except Exception as e:
                print(f"[PostProcess] on_assistant_response hook error: {e}")
            
            import re
            exercise_match = re.search(r'<EXERCISE>\s*({.*?})\s*</EXERCISE>', final_text, flags=re.DOTALL | re.IGNORECASE)
            if exercise_match:
                try:
                    dynamic_ex_str = exercise_match.group(1).strip()
                    import json
                    json.loads(dynamic_ex_str)
                    tracker.suggest_exercise(session.id, exercise_type=dynamic_ex_str, triggered_by="llm", pre_emotion=emotion.label if emotion else "neutral")
                    
                    exercise_ctx_now = tracker.get_state(session.id)
                    if exercise_ctx_now.exercise_state == "idle":
                        tracker.advance_exercise_state(session.id, "suggested")
                except Exception as e:
                    print(f"[PostProcess] Exercise parsing error: {e}")
            
            # Background Assessor and Pattern Analysis
            # skip_assessor is computed in the foreground and captured here.
            # This fixes the previous bug where the assessor ran unconditionally.
            if not skip_assessor:
                try:
                    bg_history = history.copy()
                    bg_history.append({"role": "assistant", "content": final_text})

                    recent_user_msgs = [m.get("content") for m in past if m.get("role") == "user"][-5:]
                    bg_pattern_signal = await asyncio.to_thread(analyze_patterns, recent_user_msgs, req.message)
                    bg_pattern_block = bg_pattern_signal.as_prompt_block()

                    bg_case_file = await asyncio.wait_for(
                        assess_turn(
                            messages       = bg_history,
                            case_file      = case_file,
                            user_message   = req.message,
                            emotion_label  = emotion.label,
                            rag_context    = rag_context,
                            pattern_block  = bg_pattern_block,
                            persona_summary= persona_summary,
                            memory_context = memory_context,
                        ),
                        timeout=30.0
                    )

                    # --- PHASE 2: BASELINE & 10 PARAMETERS SAVE ---
                    from ai_engine.baseline_engine import BaselineEngine
                    from core.database.models import LivingUserContext, MessageAnalysis

                    # Safety guard: assess_turn must return a dict. If the LLM output
                    # was malformed and both the success and fallback paths failed,
                    # skip phase 2 cleanly rather than crashing with AttributeError.
                    if not isinstance(bg_case_file, dict):
                        raise ValueError(
                            f"assess_turn returned non-dict (type={type(bg_case_file).__name__}); skipping phase 2"
                        )

                    def _save_phase2_analysis():
                        from ai_engine.concern_tracker import ConcernTracker
                        with SessionLocal() as p2_db:
                            living_ctx = p2_db.query(LivingUserContext).filter_by(user_id=current_user.id).first()
                            if not living_ctx:
                                living_ctx = LivingUserContext(user_id=current_user.id)
                                p2_db.add(living_ctx)
                                p2_db.flush()

                            core_params = bg_case_file.get("core_parameters", {})
                            baseline_state = {
                                "baseline_distress": living_ctx.baseline_distress,
                                "baseline_arousal": living_ctx.baseline_arousal,
                                "baseline_engagement": living_ctx.baseline_engagement,
                            }

                            deviations = BaselineEngine.evaluate_state_deviation(core_params, baseline_state)
                            bg_case_file["baseline_deviations"] = deviations

                            living_ctx.baseline_distress = BaselineEngine.update_baseline(living_ctx.baseline_distress, core_params.get("distress", 0.0))
                            living_ctx.baseline_arousal = BaselineEngine.update_baseline(living_ctx.baseline_arousal, core_params.get("arousal", 0.0))
                            living_ctx.baseline_engagement = BaselineEngine.update_baseline(living_ctx.baseline_engagement, core_params.get("engagement", 0.0))

                            ranked = bg_case_file.get("ranked_concerns", {})
                            p_concern = ranked.get("primary_concern", "None")
                            active_themes = list(living_ctx.active_themes) if living_ctx.active_themes else []
                            concern_status, updated_themes = ConcernTracker.evaluate_concern_status(
                                p_concern,
                                core_params.get("distress", 0.0),
                                active_themes
                            )

                            living_ctx.active_themes = updated_themes
                            bg_case_file["concern_status"] = concern_status
                            tracker.update_case_file(session.id, bg_case_file)

                            p2_db.add(MessageAnalysis(
                                message_id=user_msg_id,
                                session_id=session.id,
                                user_id=current_user.id,
                                speaker="user",
                                emotion=core_params.get("emotion", emotion.label if emotion else "neutral"),
                                emotion_intensity=core_params.get("intensity", 0.0),
                                distress_score=core_params.get("distress", 0.0),
                                conversation_intent=core_params.get("intent", ""),
                                arousal_score=core_params.get("arousal", 0.0),
                                topic_sensitivity_score=core_params.get("sensitivity", 0.0),
                                engagement_score=core_params.get("engagement", 0.0),
                                primary_concern=ranked.get("primary_concern", ""),
                                risk_level="CRITICAL" if crisis.is_crisis else core_params.get("risk_level", "Low"),
                                risk_score=1.0 if crisis.is_crisis else core_params.get("risk_score", 0.0),
                                baseline_deviation=deviations.get("overall_deviation_score", 0.0),
                                cognitive_signals=bg_case_file.get("cognitive_patterns", []),
                                response_strategy=bg_case_file.get("runtime_state", {}).get("response_strategy", "LISTEN")
                            ))
                            p2_db.commit()
                    await asyncio.to_thread(_save_phase2_analysis)
                except Exception as e:
                    print(f"[Background Assessor] Error: {repr(e)}")
            else:
                # Assessor skipped — record baseline MessageAnalysis
                print(f"[TurnGate] Assessor skipped (complexity={turn_complexity.value})")
                try:
                    def _save_baseline_analysis():
                        with SessionLocal() as b_db:
                            b_db.add(MessageAnalysis(
                                message_id=user_msg_id,
                                session_id=session.id,
                                user_id=current_user.id,
                                speaker="user",
                                emotion=emotion.label if emotion else "neutral",
                                emotion_intensity=0.0,
                                distress_score=0.0,
                                conversation_intent="",
                                arousal_score=0.0,
                                topic_sensitivity_score=0.0,
                                engagement_score=0.0,
                                primary_concern="",
                                risk_level="CRITICAL" if crisis.is_crisis else "Low",
                                risk_score=1.0 if crisis.is_crisis else 0.0,
                                baseline_deviation=0.0,
                                cognitive_signals=[],
                                response_strategy="LISTEN"
                            ))
                            b_db.commit()
                    await asyncio.to_thread(_save_baseline_analysis)
                except Exception as ma_err:
                    print(f"[PostProcess] Baseline MessageAnalysis error: {ma_err}")

                
            # ── Persona update — independent non-blocking background task ────────
            total_user_msgs = len([m for m in past if m.get("role") == "user"]) + 1
            if turn_complexity in (TurnComplexity.MEANINGFUL, TurnComplexity.SENSITIVE):
                if total_user_msgs % 5 == 0 or total_user_msgs == 1:
                    asyncio.create_task(_update_persona_async(session.id, current_user.id, is_onboarding))

            # ── Living context + session summary — independent non-blocking background tasks ───
            if total_user_msgs >= 2 and (total_user_msgs % 5 == 0 or total_user_msgs % 4 == 0):
                try:
                    from modules.memory.incremental_updater import update_living_context
                    asyncio.create_task(update_living_context(current_user.id, session.id))
                    asyncio.create_task(generate_session_summary(session.id, current_user.id))
                except Exception as sum_err:
                    print(f"[PostProcess] Background incremental summary error: {sum_err}")

            asyncio.create_task(_process_memory_write_path_async(current_user.id, req.message, session.id))
        except Exception as e:
            print(f"[PostProcess] Error: {repr(e)}")
        finally:
            try:
                tracker.purge_turn_cache(session.id)
            except Exception:
                pass
            try:
                from ai_engine.proactive_engine import manager
                await manager.send_json(str(session.id), {"type": "typing_stop"})
            except Exception:
                pass

    t_prompt = time.time()
    
    print(f"\n[PERF]")
    print(f"AUTH/SESSION={t_session - t_start:.3f}s")
    print(f"SAFETY={t_context_start - t_session:.3f}s")
    print(f"CONTEXT_GATHER={t_context - t_context_start:.3f}s")
    print(f"PROMPT_BUILD={t_prompt - t_assessor:.3f}s")
    print(f"TOTAL_PRE_STREAM={t_prompt - t_start:.3f}s\n")

    async def response_generator():
        import json
        
        init_metadata = {
            "type": "initial_metadata",
            "is_crisis": crisis.is_crisis,
            "helplines": crisis.helplines if crisis.is_crisis else [],
            "emotion": emotion.label if emotion else "neutral",
            "emotion_emoji": emotion.emoji if emotion else "",
            "exercise_state": current_exercise_state,
            "exercise_type": tracker.get_state(session.id).active_exercise_type,
            "rag_used": bool(rag_context)
        }
        yield json.dumps(init_metadata) + "\n"

        full_text = ""
        first_token = True
        try:
            async for chunk_raw in stream_chat_with_mythri(
                messages          = history,
                language          = req.language,
                rag_context       = rag_context,
                case_file         = case_file if turn_complexity not in (TurnComplexity.TRIVIAL,) else None,
                language_prompt   = lang_prompt,
                is_crisis         = crisis.is_crisis,
                exercise_phase    = current_exercise_state,
                memory_context    = memory_context,
                memory_usage_mode = memory_usage_mode,
                history_limit     = history_limit_for(turn_complexity),
                compact_context   = compact_context,
                user_name         = (unified_profile.preferred_name if unified_profile and unified_profile.preferred_name else current_user.username) or "",
            ):
                if first_token:
                    t_first_token = time.time()
                    llm_ttft = t_first_token - t_prompt
                    b_ctx_ms = unified_profile.assembly_duration_ms if unified_profile else 0
                    db_acq_ms = unified_profile.db_acquire_ms if unified_profile else 0
                    query_ms = unified_profile.query_total_ms if unified_profile else 0
                    
                    print(f"\n[PHASE3 PERF]")
                    print(f"DB_ACQUIRE={db_acq_ms/1000:.3f}s")
                    print(f"QUERY_TOTAL={query_ms/1000:.3f}s")
                    print(f"BUILD_CONTEXT={b_ctx_ms/1000:.3f}s")
                    print(f"CONTEXT_GATHER={t_context - t_context_start:.3f}s")
                    print(f"AUTH={t_session - t_start:.3f}s")
                    print(f"SESSION=0.000s")
                    print(f"PROMPT_BUILD={t_prompt - t_assessor:.3f}s")
                    print(f"LLM_TTFT={llm_ttft:.3f}s")
                    print(f"TOTAL={t_first_token - t_start:.3f}s\n")
                    first_token = False
                if not chunk_raw: continue
                yield chunk_raw
                try:
                    obj = json.loads(chunk_raw.strip())
                    if obj.get("type") == "metadata" and obj.get("full_text"):
                        full_text = obj.get("full_text")
                except Exception:
                    pass
        except Exception as e:
            print(f"[LLM STREAM ERROR] {e}")
            fallback_text = "I had a momentary connection hiccup. Could you please try sending that again?"
            yield json.dumps({"type": "chunk", "text": fallback_text}) + "\n"
            full_text = fallback_text
        finally:
            if full_text:
                asyncio.create_task(post_process_message(full_text))

    try:
        from ai_engine.proactive_engine import manager
        # Use asyncio.create_task to not block the response
        asyncio.create_task(manager.send_json(str(session.id), {"type": "typing_start"}))
    except Exception as e:
        pass

    return StreamingResponse(response_generator(), media_type="application/x-ndjson")

def _complete_exercise(db: Session, session_id: int, user_id: int, post_emotion: str, feedback_text: str):
    """Mark the most recent in-progress ExerciseLog as completed and store outcome in memory."""
    ex_log = db.query(ExerciseLog).filter(
        ExerciseLog.session_id == session_id,
        ExerciseLog.user_id   == user_id,
        ExerciseLog.state.in_(["suggested", "in_progress", "awaiting_feedback"]),
    ).order_by(ExerciseLog.started_at.desc()).first()

    if ex_log:
        ex_log.state         = "completed"
        ex_log.post_emotion  = post_emotion
        ex_log.user_feedback = feedback_text[:500]
        ex_log.completed_at  = datetime.utcnow()
        db.commit()
        print(f"[EXERCISE_COMPLETE] type={ex_log.exercise_type} pre={ex_log.pre_emotion} post={post_emotion}")

        # ── Write exercise outcome directly to memory (bypass extractor) ──
        # Outcome notes are structured system facts, not user utterances.
        # We save them directly via repository rather than running them through
        # the pattern-matching extractor (which only handles 1st-person speech).
        try:
            from modules.memory.repository import MemoryRepository
            from modules.memory.domain import (
                MemoryEntity, MemoryCategory, MemoryKind,
                MemoryMetadata, MemorySource, MemoryStatus,
            )
            from core.database.models import SessionLocal
            from datetime import datetime as dt

            outcome_content = (
                f"Completed {ex_log.exercise_type} exercise. "
                f"Mood before: {ex_log.pre_emotion or 'unknown'}, after: {post_emotion}. "
                f"Feedback: {feedback_text[:200]}"
            )
            outcome_entity = MemoryEntity(
                content=outcome_content,
                metadata=MemoryMetadata(
                    user_id=user_id,
                    memory_kind=MemoryKind.LONG_TERM,
                    category=MemoryCategory.TRIGGER,  # closest category for intervention outcomes
                    importance=0.9,
                    confidence=1.0,
                    created_at=dt.utcnow(),
                    updated_at=dt.utcnow(),
                    source=MemorySource.DIRECT_USER_STATEMENT,
                    origin_session=session_id,
                    status=MemoryStatus.STORED,
                    extra={"exercise_type": ex_log.exercise_type, "pre_emotion": ex_log.pre_emotion, "post_emotion": post_emotion},
                ),
            )
            with SessionLocal() as mem_db:
                repo = MemoryRepository(mem_db)
                repo.save_memory(outcome_entity)
            print(f"[EXERCISE_OUTCOME_MEMORY] Written: {outcome_content[:100]}")
        except Exception as e:
            print(f"[EXERCISE_OUTCOME_MEMORY_ERROR] {e}")


async def _update_persona_async(db_session_id: int, user_id: int, is_first_session: bool):
    """Non-blocking persona update — runs in background after response is sent."""
    from core.database.models import SessionLocal
    db = SessionLocal()
    try:
        state = tracker.get_state(db_session_id)
        past = db.query(Message).filter(
            Message.session_id == db_session_id,
            Message.role == "user",
        ).order_by(Message.created_at).all()
        user_msgs = [m.content for m in past]

        initial_topic = user_msgs[0][:200] if is_first_session and user_msgs else None

        await asyncio.to_thread(
            update_persona,
            db                      = db,
            user_id                 = user_id,
            session_message_lengths = state.session_message_lengths,
            session_emotions        = state.session_emotions_seen,
            user_messages           = user_msgs,
            is_first_session        = is_first_session,
            initial_topic           = initial_topic,
        )
    except Exception as e:
        print(f"[PersonaUpdate] Background update failed: {e}")
    finally:
        db.close()


async def _process_memory_write_path_async(user_id: int, user_message: str, session_id: int) -> None:
    """
    Memory Write-Path Worker.
    Executes MemoryManager.process_turn() asynchronously after client response.
    Completely isolated so background errors never impact user turn responses.
    """
    from core.database.models import SessionLocal
    from modules.memory import MemoryManager

    def _run_task():
        db = SessionLocal()
        try:
            from modules.memory import MemoryManager, short_term_engine, index_engine, WorkingMemoryKind

            short_term_engine.add_item(
                session_id=session_id,
                user_id=user_id,
                kind=WorkingMemoryKind.TURN_FACT,
                content=user_message[:300]
            )

            manager = MemoryManager(db_session=db)
            result = manager.process_turn(
                user_id=user_id,
                user_message=user_message,
                session_id=session_id,
            )

            actionable = [d for d in result.decisions if d.is_actionable]
            print(f"[MEMORY_WRITE] user={user_id} candidates={len(result.candidates)} actionable={len(actionable)}")
            for d in actionable:
                print(f"  → {d.outcome.value}: {str(d.candidate.content)[:80] if d.candidate else 'N/A'}")

            for dec in result.decisions:
                if dec.is_actionable and dec.candidate:
                    index_engine.on_memory_created(dec.candidate)

            if result.has_actionable_decisions:
                CommandCenter.log_ai("MEMORY_WRITE", f"Extracted {len(result.candidates)} candidates, executed {len(actionable)} decisions for user {user_id}")
        except Exception as err:
            CommandCenter.log_ai("MEMORY_ERROR", f"Memory background processing failed: {err}")
            print(f"[MEMORY_WRITE_ERROR] {err}")
        finally:
            db.close()

    try:
        await asyncio.to_thread(_run_task)
    except Exception as exc:
        CommandCenter.log_ai("MEMORY_FAILURE", f"Isolated memory task execution error: {exc}")

@router.get("/history")
def get_history(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    sessions = db.query(DBSession).filter(
        DBSession.user_id == current_user.id
    ).order_by(DBSession.started_at.desc()).all()
    return [{"session_id": s.session_token, "started_at": s.started_at,
             "ended_at": s.ended_at, "is_crisis_flagged": s.is_crisis_flagged,
             "channel": s.channel} for s in sessions]


_DASHBOARD_STATS_TTL_SECONDS = 15.0
_DASHBOARD_STATS_CACHE: dict[int, tuple[float, dict]] = {}


@router.get("/dashboard_stats/overview")
def get_dashboard_stats(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    from sqlalchemy import func, select
    from core.database.models import UserJournal

    now = time.monotonic()
    cached = _DASHBOARD_STATS_CACHE.get(current_user.id)
    if cached and cached[0] > now:
        return cached[1]

    sessions_sq = select(func.count(DBSession.id)).where(DBSession.user_id == current_user.id).scalar_subquery()
    journals_sq = select(func.count(UserJournal.id)).where(UserJournal.user_id == current_user.id).scalar_subquery()
    emotion_sq = (
        select(MessageEmotion.emotion_label)
        .select_from(MessageEmotion)
        .join(Message, MessageEmotion.message_id == Message.id)
        .join(DBSession, Message.session_id == DBSession.id)
        .where(DBSession.user_id == current_user.id, Message.role == "user")
        .order_by(MessageEmotion.created_at.desc())
        .limit(1)
        .scalar_subquery()
    )
    row = db.execute(select(sessions_sq, journals_sq, emotion_sq)).first()
    total_sessions = int((row[0] if row else 0) or 0)
    journal_entries = int((row[1] if row else 0) or 0)
    raw_emotion = row[2] if row else None
    mindful_minutes = (total_sessions * 15) + (journal_entries * 5)

    current_mood = raw_emotion.capitalize() if raw_emotion else "Calm"
    mood_emojis  = {
        "Joy": "😊", "Calm": "😌", "Sadness": "😔", "Anger": "😠", "Fear": "😨",
        "Disgust": "🤢", "Surprise": "😲", "Neutral": "😐"
    }
    mood_emoji = mood_emojis.get(current_mood, "😌")

    result = {
        "total_sessions":     total_sessions,
        "journal_entries":    journal_entries,
        "mindful_minutes":    mindful_minutes,
        "current_mood":       current_mood,
        "current_mood_emoji": mood_emoji,
        "wellness_streak":    min(total_sessions + journal_entries, 12),
        "today_reflection": {
            "quote":  "You do not have to be a fire for every mountain blocking you. You could be a water and soft river your way to freedom too.",
            "author": "Nayyirah Waheed",
            "prompt": "Where can you allow yourself to be softer today?",
        },
    }
    _DASHBOARD_STATS_CACHE[current_user.id] = (now + _DASHBOARD_STATS_TTL_SECONDS, result)
    return result


@router.get("/{session_id}")
def get_transcript(
    session_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    from sqlalchemy.orm import joinedload
    session = db.query(DBSession).options(
        joinedload(DBSession.messages).joinedload(Message.emotion)
    ).filter(
        DBSession.session_token == session_id,
        DBSession.user_id == current_user.id,
    ).first()
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    return {
        "session_id":       session_id,
        "started_at":       session.started_at,
        "is_crisis_flagged":session.is_crisis_flagged,
        "messages": [{
            "role":          m.role,
            "content":       m.content,
            "created_at":    m.created_at,
            "language":      m.language,
            "emotion":       m.emotion.emotion_label if m.emotion else None,
            "emotion_score": m.emotion.score if m.emotion else None,
        } for m in session.messages],
    }


async def generate_session_summary(session_id: int, user_id: int):
    """
    Generates a real LLM-produced session summary after a session ends.
    Runs in background with isolated short-lived DB sessions so it never blocks
    the event loop or holds DB connections across LLM calls.
    """
    from core.database.models import SessionLocal, SessionSummary, Message as DBMessage
    from providers.llm.router import llm_router
    import json, re

    try:
        def _load_recent_messages():
            with SessionLocal() as db:
                msgs = (
                    db.query(DBMessage.role, DBMessage.content)
                    .filter(DBMessage.session_id == session_id)
                    .order_by(DBMessage.created_at.desc())
                    .limit(20)
                    .all()
                )
                msgs.reverse()
                return [(r, c) for r, c in msgs]

        messages = await asyncio.to_thread(_load_recent_messages)

        if not messages or len(messages) < 2:
            print(f"[SESSION_SUMMARY] Session {session_id} too short to summarize ({len(messages)} messages). Skipping.")
            return

        # Build conversation text (last 20 exchanges, user + assistant)
        # Guard against summarizing undecryptable messages ("[ENCRYPTED_DATA_UNAVAILABLE]")
        from security.encryption import is_encrypted_data_unavailable
        convo_lines = []
        unavailable_count = 0
        for role, content in messages:
            if not content or is_encrypted_data_unavailable(content):
                unavailable_count += 1
                continue
            role_label = "USER" if role == "user" else "MYTHRI"
            convo_lines.append(f"{role_label}: {content[:300]}")

        if len(convo_lines) < 2:
            print(
                f"[SESSION_SUMMARY] Session {session_id} skipped "
                f"(valid={len(convo_lines)}, unavailable={unavailable_count})."
            )
            return
        conversation_text = "\n".join(convo_lines)

        summary_prompt = f"""You are reviewing a session between a user and MYTHRI (an AI mental health companion).

SESSION TRANSCRIPT:
{conversation_text}

Generate a concise session summary as JSON. Be specific — use actual content from the transcript, not generic phrases.

{{
  "main_topics": ["specific topic 1", "specific topic 2"],
  "emotional_progression": ["starting emotion", "ending emotion"],
  "important_context": "Key insight or pattern in 1-2 sentences using actual details from the session",
  "unresolved_topics": ["anything left unaddressed or needing follow-up"],
  "intervention_used": "Name of exercise if any was done, else null",
  "session_outcome": "How the session appeared to end (e.g. calmer, still distressed, hopeful)"
}}

Output ONLY valid JSON. Keep each string field under 150 chars. Arrays max 3 items."""

        result = await llm_router.generate_summary(
            api_messages=[
                {"role": "system", "content": "You are a clinical session summarizer. Output only valid JSON. Be specific, not generic."},
                {"role": "user", "content": summary_prompt}
            ],
            max_tokens=400,
            temperature=0.2,
            task_name="session_summary",
        )

        if not result:
            raise ValueError("LLM returned empty response for session summary")

        match = re.search(r'\{.*\}', result, re.DOTALL)
        if not match:
            raise ValueError(f"No JSON found in LLM response: {result[:200]}")

        data = json.loads(match.group(0))

        def _save_summary():
            with SessionLocal() as db:
                existing = db.query(SessionSummary).filter(
                    SessionSummary.session_id == session_id
                ).first()

                if not existing:
                    summary = SessionSummary(
                        session_id=session_id,
                        user_id=user_id,
                        main_topics=data.get("main_topics", ["General Check-in"]),
                        emotional_progression=data.get("emotional_progression", ["Neutral"]),
                        important_context=(data.get("important_context") or "")[:500],
                        unresolved_topics=data.get("unresolved_topics", []),
                    )
                    db.add(summary)
                else:
                    existing.main_topics = data.get("main_topics", existing.main_topics)
                    existing.emotional_progression = data.get("emotional_progression", existing.emotional_progression)
                    existing.important_context = (data.get("important_context") or existing.important_context)[:500]
                    existing.unresolved_topics = data.get("unresolved_topics", existing.unresolved_topics)

                db.commit()

        await asyncio.to_thread(_save_summary)
        print(f"[SESSION_SUMMARY] Generated for session {session_id}: topics={data.get('main_topics')} outcome={data.get('session_outcome')}")

    except Exception as e:
        print(f"[SESSION_SUMMARY_ERROR] session={session_id}: {e}")


@router.post("/{session_id}/end")
def end_session(
    session_id: str,
    background_tasks: BackgroundTasks,
    request: Request,
    db: Session = Depends(get_db),
    token: Optional[str] = Query(None),
):
    # Determine user identity from Bearer token, query token, or cookie
    auth_header = request.headers.get("authorization")
    raw_token = token
    if auth_header and auth_header.startswith("Bearer "):
        raw_token = auth_header.split(" ", 1)[1]
    if not raw_token:
        raw_token = request.cookies.get("mb_token")

    user_id = None
    if raw_token:
        payload = decode_token(raw_token, expected_type="access")
        if payload:
            user_id = payload.get("user_id")

    if not user_id:
        raise HTTPException(status_code=401, detail="Authentication required to end session")

    session = db.query(DBSession).filter(
        DBSession.session_token == session_id
    ).first()
    
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
        
    if session.user_id != user_id:
        raise HTTPException(status_code=403, detail="Unauthorized")

    if session.session_status != "completed":
        session.session_status = "completed"
        session.ended_at = datetime.utcnow()
        db.commit()
        
        # Trigger the async summarizer tasks
        from modules.memory.incremental_updater import update_living_context
        background_tasks.add_task(generate_session_summary, session.id, session.user_id)
        background_tasks.add_task(update_living_context, session.user_id, session.id)
        print(f"[SESSION_END] Session {session.id} ({session_id}) closed & background summary scheduled.")
        
    return {"status": "ended", "session_id": session_id}



@router.get("/{session_id}/analysis")
def get_session_analysis(
    session_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    from sqlalchemy.orm import joinedload
    session = db.query(DBSession).options(
        joinedload(DBSession.messages).joinedload(Message.analysis),
        joinedload(DBSession.messages).joinedload(Message.response_metadata)
    ).filter(
        DBSession.session_token == session_id,
        DBSession.user_id == current_user.id
    ).first()
    
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
        
    messages_data = []
    for m in session.messages:
        data = {
            "role": m.role,
            "content": m.content,
            "created_at": m.created_at.isoformat() if m.created_at else None,
        }
        if m.role == "user" and m.analysis:
            data["analysis"] = {
                "emotion": m.analysis.emotion,
                "cognitive_signals": m.analysis.cognitive_signals,
                "risk_level": m.analysis.risk_level
            }
        if m.role == "assistant" and m.response_metadata:
            data["metadata"] = {
                "response_strategy": m.response_metadata.response_strategy,
                "reason_codes": m.response_metadata.reason_codes,
                "expected_effect": m.response_metadata.expected_effect,
                "improvement_targets": m.response_metadata.improvement_targets,
                "quality_score": m.response_metadata.quality_score
            }
        messages_data.append(data)
        
    return {
        "session_id": session_id,
        "cognitive_summary": session.cognitive_summary,
        "messages": messages_data
    }

from ai_engine.proactive_engine import manager
from modules.authentication.service import decode_token

@router.websocket("/ws/events")
async def websocket_events(websocket: WebSocket, session_id: str, ticket: str = None, token: str = None):
    # CRIT-04: Validate via short-lived single-use ticket or fallback token
    raw_ticket = ticket or websocket.query_params.get("ticket")
    auth_user_id = None

    if raw_ticket:
        from modules.authentication.api import consume_ws_ticket
        auth_user_id = consume_ws_ticket(raw_ticket)
    elif token or websocket.query_params.get("token"):
        raw_token = token or websocket.query_params.get("token")
        payload = decode_token(raw_token) if raw_token else None
        auth_user_id = payload.get("user_id") if payload else None

    if not auth_user_id:
        await websocket.close(code=1008, reason="Authentication failed")
        return

    # Validate session ownership
    def _verify_session_owner():
        from core.database.models import SessionLocal
        with SessionLocal() as sdb:
            db_session = sdb.query(DBSession).filter(
                (DBSession.session_token == session_id) | (DBSession.id == (int(session_id) if session_id.isdigit() else -1))
            ).first()
            return db_session and db_session.user_id == auth_user_id

    is_valid_owner = await asyncio.to_thread(_verify_session_owner)
    if not is_valid_owner:
        await websocket.close(code=1008, reason="Unauthorized session access")
        return

    await manager.connect(session_id, websocket)
    try:
        while True:
            # Side-channel for server-pushed events
            data = await websocket.receive_text()
            if data == "ping":
                await websocket.send_text("pong")
    except (WebSocketDisconnect, Exception):
        pass
    finally:
        manager.disconnect(session_id)

