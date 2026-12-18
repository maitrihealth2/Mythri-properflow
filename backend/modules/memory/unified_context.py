"""
Unified Cognitive Context Engine Subsystem
Aggregates information from ALL user-related PostgreSQL tables into ONE structured cognitive profile:
1. users (Identity, preferred language)
2. user_onboarding (Name, style, mode, primary goal, goals, reasons)
3. user_persona_profiles (Presenting problem, coping mechanisms, support system, traits, risk level)
4. companion_memories (Long-term facts, relationships, preferences, goals, habits, triggers)
5. consultation_notes (Recent session summaries, key insights, progress)
6. sessions & message_emotions (Session history stats, recent emotional trends, active topics)
7. user_goals & user_journals (Therapeutic goal statuses, reflective entries)
"""

import copy
import re
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Set, Tuple

from sqlalchemy import func
from sqlalchemy.orm import Session

from core.database.models import (
    User,
    UserOnboarding,
    UserPersonaProfile,
    UserProfile,
    CompanionMemory,
    ConsultationNote,
    Session as DBSession,
    Message,
    MessageEmotion,
    UserGoal,
    UserJournal,
)


@dataclass
class UnifiedCognitiveProfile:
    """
    Complete, aggregated cognitive profile representation of a user.
    Structured into three distinct cognitive tiers:
    1. Episodic Memory (Current Session / Active Episode)
    2. Short-Term Memory (Recent Times / Past 1-3 Sessions)
    3. Long-Term Memory (Deep Past Spoken Content & Core Identity)
    """
    user_id: int
    preferred_name: str = "Friend"
    language: str = "en-IN"
    conversation_style: str = "Warm & Empathetic"
    communication_mode: str = "Both"
    primary_goal: str = "Personal growth & emotional balance"
    goals: List[str] = field(default_factory=list)
    reasons_for_joining: List[str] = field(default_factory=list)
    initial_emotion: str = ""
    check_in_preference: str = ""
    onboarding_summary: str = ""
    
    # ── 1. EPISODIC MEMORY (Current Active Session) ──────────────────────────
    current_session_id: Optional[int] = None
    current_session_topics: List[str] = field(default_factory=list)
    current_session_emotion: Optional[str] = None
    current_session_working_facts: List[str] = field(default_factory=list)
    current_session_goal: Optional[str] = None

    # ── 2. SHORT-TERM MEMORY (Recent Times / Past 1-3 Sessions) ──────────────
    recent_session_summaries: List[str] = field(default_factory=list)
    recent_emotional_trend: Optional[str] = None
    living_context_summary: Optional[str] = None
    unresolved_topics: List[str] = field(default_factory=list)
    active_goals: List[str] = field(default_factory=list)

    # ── 3. LONG-TERM MEMORY (Core Profile & Deep Historical Spoken Content) ──
    personal_facts: List[str] = field(default_factory=list)
    relationships: List[str] = field(default_factory=list)
    long_term_preferences: List[str] = field(default_factory=list)
    habits_and_routines: List[str] = field(default_factory=list)
    emotional_triggers: List[str] = field(default_factory=list)
    presenting_problem: str = ""
    coping_mechanisms: str = ""
    support_system: str = ""
    personality_traits: str = ""
    risk_level: str = "Low"
    historical_spoken_content: List[str] = field(default_factory=list)

    # Session & Emotional History
    total_sessions_count: int = 0
    last_session_time: Optional[str] = None
    recent_user_utterances: List[str] = field(default_factory=list)
    journal_highlights: List[str] = field(default_factory=list)

    # Engine Telemetry
    assembly_duration_ms: float = 0.0
    db_acquire_ms: float = 0.0
    query_total_ms: float = 0.0

    def to_formatted_context_block(self, max_tokens: int = 600, is_greeting: bool = False) -> str:
        """
        Formats the unified profile into a structured 3-tier markdown block for AI prompts.
        Guarantees token efficiency by deduplicating facts and capping line count.
        """
        sections = []

        # ── USER IDENTITY ───────────────────────────────────────────────────
        user_disp_name = self.preferred_name if self.preferred_name and self.preferred_name.lower() != "mythri" else "Friend"
        id_parts = [f"User's Name: {user_disp_name}", f"Language: {self.language}"]
        if self.conversation_style:
            id_parts.append(f"Style: {self.conversation_style}")
        sections.append(
            f"[USER IDENTITY]\n• " + " | ".join(str(x) for x in id_parts)
            + f"\n• (Note: The user is {user_disp_name}. You are Mythri, their AI companion. NEVER call the user Mythri.)"
        )

        # ── TIER 1: EPISODIC MEMORY (Current Session - Live) ────────────────
        episodic_items = []
        if self.current_session_emotion:
            episodic_items.append(f"Current Session Mood: {self.current_session_emotion}")
        if self.current_session_topics:
            episodic_items.append(f"Topics Discussed Today: {', '.join(str(t) for t in self.current_session_topics)}")
        if self.current_session_working_facts:
            episodic_items.append(f"Working Turn Notes: {'; '.join(str(f) for f in self.current_session_working_facts[:4])}")
        if self.current_session_goal:
            episodic_items.append(f"Session Focus: {self.current_session_goal}")

        if episodic_items:
            sections.append(f"[EPISODIC MEMORY (CURRENT SESSION - LIVE)]\n• " + "\n• ".join(episodic_items))

        # ── TIER 2: SHORT-TERM MEMORY (Recent Times / Past Sessions) ─────────
        st_items = []
        if self.recent_emotional_trend:
            st_items.append(f"Recent Emotional Baseline: {self.recent_emotional_trend}")
        if self.living_context_summary:
            st_items.append(f"Ongoing Context: {self.living_context_summary}")
        if self.active_goals:
            st_items.append(f"Active Themes: {', '.join(str(g) for g in self.active_goals[:3])}")
        if self.unresolved_topics:
            st_items.append(f"Unresolved from Recent Sessions: {', '.join(str(u) for u in self.unresolved_topics[:3])}")
        if self.recent_session_summaries:
            st_items.append("Recent Sessions History:\n  " + "\n  ".join(f"• {s}" for s in self.recent_session_summaries[:3]))

        if st_items:
            sections.append(f"[SHORT-TERM MEMORY (RECENT TIMES & SESSIONS)]\n• " + "\n• ".join(st_items))

        # ── TIER 3: LONG-TERM MEMORY (Core Profile & Deep Historical Spoken Content) ──
        lt_items = []
        if self.personal_facts:
            lt_items.append(f"Personal Facts: {'; '.join(str(x) for x in self.personal_facts[:6])}")
        if self.relationships:
            lt_items.append(f"Relationships: {'; '.join(str(x) for x in self.relationships[:5])}")
        if self.long_term_preferences:
            lt_items.append(f"Preferences: {'; '.join(str(x) for x in self.long_term_preferences[:4])}")
        if self.habits_and_routines:
            lt_items.append(f"Habits & Routines: {'; '.join(str(x) for x in self.habits_and_routines[:3])}")
        if self.emotional_triggers:
            lt_items.append(f"Known Triggers: {'; '.join(str(x) for x in self.emotional_triggers[:3])}")
        if self.presenting_problem:
            lt_items.append(f"Core Challenge: {self.presenting_problem}")
        if self.coping_mechanisms:
            lt_items.append(f"What Helps: {self.coping_mechanisms}")

        # Deep past user statements/stories retrieved via semantic search
        if self.historical_spoken_content:
            past_statements = "\n  ".join(f"• \"{stmt}\"" for stmt in self.historical_spoken_content[:3])
            lt_items.append(f"Past Content Spoken Long Back (Deep Memory Recall):\n  {past_statements}")

        if lt_items:
            sections.append(f"[LONG-TERM MEMORY (HISTORICAL CONTENT & CORE PROFILE)]\n• " + "\n• ".join(lt_items))

        full_block = "\n\n".join(sections)

        # Token truncation protection (~4 chars per token)
        max_chars = max_tokens * 4
        if len(full_block) > max_chars:
            full_block = full_block[:max_chars] + "\n[...Context truncated for token budget]"

        return full_block


_CONTEXT_CACHE_TTL_SECONDS = 20.0
_CONTEXT_CACHE_MAX_SIZE = 500
_CONTEXT_CACHE_LOCK = threading.Lock()
_CONTEXT_CACHE: Dict[Tuple[int, Optional[int]], Tuple[float, Dict[str, Any]]] = {}


def invalidate_context_cache(user_id: Optional[int] = None, session_id: Optional[int] = None) -> None:
    """Invalidate cached DB context snapshots for a user/session or all entries."""
    with _CONTEXT_CACHE_LOCK:
        if user_id is None and session_id is None:
            _CONTEXT_CACHE.clear()
            return
        keys_to_drop = [
            k for k in _CONTEXT_CACHE
            if (user_id is None or k[0] == user_id) and (session_id is None or k[1] == session_id)
        ]
        for k in keys_to_drop:
            _CONTEXT_CACHE.pop(k, None)


def _prune_context_cache(now: float) -> None:
    if len(_CONTEXT_CACHE) <= _CONTEXT_CACHE_MAX_SIZE:
        return
    expired = [k for k, (exp, _) in _CONTEXT_CACHE.items() if exp <= now]
    for k in expired:
        _CONTEXT_CACHE.pop(k, None)
    if len(_CONTEXT_CACHE) > _CONTEXT_CACHE_MAX_SIZE:
        # Drop oldest entries
        sorted_keys = sorted(_CONTEXT_CACHE.items(), key=lambda kv: kv[1][0])
        for k, _ in sorted_keys[: len(_CONTEXT_CACHE) - _CONTEXT_CACHE_MAX_SIZE + 50]:
            _CONTEXT_CACHE.pop(k, None)


class UnifiedCognitiveContextEngine:
    """
    Unified Context Aggregation Engine.
    Queries user database tables and working memory into a 3-Tier UnifiedCognitiveProfile:
    - Tier 1: Episodic (Current Session / Active Episode)
    - Tier 2: Short-Term (Recent Times / Past Sessions)
    - Tier 3: Long-Term (Deep Past Spoken Content & Core Facts)
    """

    @staticmethod
    def _build_snapshot_from_parts(
        identity_row: Any,
        past_summaries: List[Any],
        memories: List[Any],
        past_user_msg_texts: List[str],
    ) -> Dict[str, Any]:
        snap: Dict[str, Any] = {
            "language": "en-IN",
            "preferred_name": "Friend",
            "conversation_style": "Warm & Empathetic",
            "communication_mode": "Both",
            "onboarding_summary": "",
            "current_session_goal": None,
            "current_session_emotion": None,
            "recent_session_summaries": [],
            "living_context_summary": None,
            "active_goals": [],
            "unresolved_topics": [],
            "recent_emotional_trend": None,
            "relationships": [],
            "long_term_preferences": [],
            "habits_and_routines": [],
            "emotional_triggers": [],
            "personal_facts": [],
            "past_user_msg_texts": past_user_msg_texts,
        }

        if identity_row is not None:
            (
                u_lang,
                u_name,
                up_pref_name,
                ob_pref_name,
                ob_lang,
                ob_style,
                ob_mode,
                ob_summary,
                lc_summary,
                lc_themes,
                lc_unresolved,
                lc_baseline,
                sess_goal,
                sess_emotion,
            ) = identity_row

            if u_lang:
                snap["language"] = u_lang
            if u_name:
                snap["preferred_name"] = u_name
            if up_pref_name:
                snap["preferred_name"] = up_pref_name
            if ob_pref_name:
                snap["preferred_name"] = ob_pref_name
            if ob_lang:
                snap["language"] = ob_lang
            if ob_style:
                snap["conversation_style"] = ob_style
            if ob_mode:
                snap["communication_mode"] = ob_mode
            if ob_summary:
                snap["onboarding_summary"] = ob_summary

            if lc_summary:
                snap["living_context_summary"] = lc_summary
            if lc_themes:
                snap["active_goals"].extend(lc_themes)
            if lc_unresolved:
                snap["unresolved_topics"].extend(lc_unresolved)
            if lc_baseline:
                snap["recent_emotional_trend"] = lc_baseline

            if sess_goal:
                snap["current_session_goal"] = sess_goal
            if sess_emotion:
                snap["current_session_emotion"] = sess_emotion

        for s in past_summaries:
            topics_str = ", ".join(str(x) for x in s.main_topics) if s.main_topics else "General conversation"
            notes_str = s.important_context or ""
            unres_str = f" | Follow-up: {', '.join(str(x) for x in s.unresolved_topics)}" if s.unresolved_topics else ""
            created_str = s.created_at.strftime("%b %d") if s.created_at else "Earlier session"
            summary_formatted = f"[{created_str}]: Topics: {topics_str}. Notes: {notes_str}{unres_str}".strip()
            snap["recent_session_summaries"].append(summary_formatted)

        seen_facts: Set[str] = set()
        for m in memories:
            content_clean = (m.content or "").strip()
            if not content_clean:
                continue
            norm_content = content_clean.lower()
            if norm_content in seen_facts:
                continue
            seen_facts.add(norm_content)

            mtype = (m.memory_type or "").lower()
            if "relationship" in mtype:
                snap["relationships"].append(content_clean)
            elif "preference" in mtype:
                snap["long_term_preferences"].append(content_clean)
            elif "goal" in mtype:
                snap["active_goals"].append(content_clean)
            elif "habit" in mtype:
                snap["habits_and_routines"].append(content_clean)
            elif "trigger" in mtype:
                snap["emotional_triggers"].append(content_clean)
            else:
                snap["personal_facts"].append(content_clean)

        return snap

    @staticmethod
    def _query_identity_row(db: Session, user_id: int, session_id: Optional[int]) -> Any:
        from sqlalchemy import literal
        from core.database.models import (
            LivingUserContext, User, UserOnboarding, UserProfile, Session as DBSession
        )
        if session_id:
            return (
                db.query(
                    User.preferred_language,
                    User.username,
                    UserProfile.preferred_name,
                    UserOnboarding.preferred_name,
                    UserOnboarding.language,
                    UserOnboarding.conversation_style,
                    UserOnboarding.communication_mode,
                    UserOnboarding.summary,
                    LivingUserContext.compact_summary,
                    LivingUserContext.active_themes,
                    LivingUserContext.unresolved_topics,
                    LivingUserContext.emotional_baseline,
                    DBSession.conversation_goal,
                    DBSession.dominant_emotion,
                )
                .select_from(User)
                .outerjoin(UserProfile, UserProfile.user_id == User.id)
                .outerjoin(UserOnboarding, UserOnboarding.user_id == User.id)
                .outerjoin(LivingUserContext, LivingUserContext.user_id == User.id)
                .outerjoin(DBSession, (DBSession.id == session_id) & (DBSession.user_id == User.id))
                .filter(User.id == user_id)
                .first()
            )
        return (
            db.query(
                User.preferred_language,
                User.username,
                UserProfile.preferred_name,
                UserOnboarding.preferred_name,
                UserOnboarding.language,
                UserOnboarding.conversation_style,
                UserOnboarding.communication_mode,
                UserOnboarding.summary,
                LivingUserContext.compact_summary,
                LivingUserContext.active_themes,
                LivingUserContext.unresolved_topics,
                LivingUserContext.emotional_baseline,
                literal(None),
                literal(None),
            )
            .select_from(User)
            .outerjoin(UserProfile, UserProfile.user_id == User.id)
            .outerjoin(UserOnboarding, UserOnboarding.user_id == User.id)
            .outerjoin(LivingUserContext, LivingUserContext.user_id == User.id)
            .filter(User.id == user_id)
            .first()
        )

    @staticmethod
    def _query_past_summaries(db: Session, user_id: int, session_id: Optional[int]) -> List[Any]:
        from core.database.models import SessionSummary
        summary_query = db.query(SessionSummary).filter(SessionSummary.user_id == user_id)
        if session_id:
            summary_query = summary_query.filter(SessionSummary.session_id != session_id)
        return summary_query.order_by(SessionSummary.created_at.desc()).limit(3).all()

    @staticmethod
    def _query_memories(db: Session, user_id: int) -> List[Any]:
        from core.database.models import CompanionMemory
        return (
            db.query(CompanionMemory)
            .filter(CompanionMemory.user_id == user_id)
            .order_by(CompanionMemory.importance_score.desc(), CompanionMemory.created_at.desc())
            .limit(100)
            .all()
        )

    @staticmethod
    def _query_past_user_messages(db: Session, user_id: int, session_id: Optional[int]) -> List[str]:
        from core.database.models import Session as DBSession, Message as DBMessage
        msg_query = (
            db.query(DBMessage.content)
            .join(DBSession, DBMessage.session_id == DBSession.id)
            .filter(DBMessage.role == "user", DBSession.user_id == user_id)
        )
        if session_id:
            msg_query = msg_query.filter(DBSession.id != session_id)
        rows = msg_query.order_by(DBMessage.created_at.desc()).limit(60).all()
        return [r[0].strip() for r in rows if r and r[0] and len(r[0].strip()) >= 15]

    @staticmethod
    def _apply_snapshot_and_episodic(
        profile: UnifiedCognitiveProfile,
        snap: Dict[str, Any],
        user_id: int,
        session_id: Optional[int],
        query: str,
    ) -> None:
        from modules.memory.short_term import short_term_engine

        profile.language = snap["language"]
        profile.preferred_name = snap["preferred_name"]
        profile.conversation_style = snap["conversation_style"]
        profile.communication_mode = snap["communication_mode"]
        profile.onboarding_summary = snap["onboarding_summary"]
        profile.recent_session_summaries = list(snap["recent_session_summaries"])
        profile.living_context_summary = snap["living_context_summary"]
        profile.active_goals = list(snap["active_goals"])
        profile.unresolved_topics = list(snap["unresolved_topics"])
        profile.recent_emotional_trend = snap["recent_emotional_trend"]
        profile.relationships = list(snap["relationships"])
        profile.long_term_preferences = list(snap["long_term_preferences"])
        profile.habits_and_routines = list(snap["habits_and_routines"])
        profile.emotional_triggers = list(snap["emotional_triggers"])
        profile.personal_facts = list(snap["personal_facts"])
        profile.current_session_goal = snap["current_session_goal"]

        # Tier 1: Live working memory (in-memory, 0ms)
        if session_id:
            st_session = short_term_engine.read_working_memory(session_id)
            if st_session:
                profile.current_session_topics = list(st_session.active_topics)
                profile.current_session_emotion = st_session.current_emotion
                profile.current_session_working_facts = [
                    item.content for item in st_session.active_items
                    if item.user_id == user_id and not item.is_expired
                ]
            if not profile.current_session_emotion and snap["current_session_emotion"]:
                profile.current_session_emotion = snap["current_session_emotion"]

        # Deep past content search (in-memory over cached recent user utterances)
        if query and len(query.strip()) > 3:
            clean_q = re.sub(r"[^\w\s]", " ", query.lower())
            query_words = [
                w for w in clean_q.split()
                if len(w) >= 4 and w not in {
                    "what", "when", "where", "which", "about", "there", "their", "remember", "think", "talked", "spoke"
                }
            ]
            if query_words:
                scored_past_msgs = []
                for pm_content in snap["past_user_msg_texts"]:
                    pm_lower = pm_content.lower()
                    match_count = sum(1 for w in query_words if w in pm_lower)
                    if match_count >= 1:
                        scored_past_msgs.append((match_count, pm_content))
                scored_past_msgs.sort(key=lambda x: x[0], reverse=True)
                for _, content in scored_past_msgs[:3]:
                    if content not in profile.historical_spoken_content:
                        profile.historical_spoken_content.append(content)

    def build_context(
        self,
        db: Session,
        user_id: int,
        session_id: Optional[int] = None,
        query: str = "",
    ) -> UnifiedCognitiveProfile:
        start_time = time.time()
        profile = UnifiedCognitiveProfile(user_id=user_id, current_session_id=session_id)

        try:
            cache_key = (user_id, session_id)
            now = time.monotonic()
            snap = None
            with _CONTEXT_CACHE_LOCK:
                cached = _CONTEXT_CACHE.get(cache_key)
                if cached and cached[0] > now:
                    snap = cached[1]

            if snap is None:
                identity_row = self._query_identity_row(db, user_id, session_id)
                past_summaries = self._query_past_summaries(db, user_id, session_id)
                memories = self._query_memories(db, user_id)
                past_user_msg_texts = self._query_past_user_messages(db, user_id, session_id)
                snap = self._build_snapshot_from_parts(
                    identity_row, past_summaries, memories, past_user_msg_texts
                )
                with _CONTEXT_CACHE_LOCK:
                    _prune_context_cache(now)
                    _CONTEXT_CACHE[cache_key] = (now + _CONTEXT_CACHE_TTL_SECONDS, snap)

            self._apply_snapshot_and_episodic(profile, snap, user_id, session_id, query)

        except Exception as e:
            print(f"[UnifiedCognitiveContextEngine] Error building 3-tier profile: {e}")

        profile.assembly_duration_ms = round((time.time() - start_time) * 1000, 2)
        return profile

    async def build_context_async(
        self,
        user_id: int,
        session_id: Optional[int] = None,
        query: str = "",
        user_language: Optional[str] = None
    ) -> UnifiedCognitiveProfile:
        import asyncio
        start_time = time.time()
        profile = UnifiedCognitiveProfile(user_id=user_id, current_session_id=session_id)

        try:
            cache_key = (user_id, session_id)
            now = time.monotonic()
            snap = None
            with _CONTEXT_CACHE_LOCK:
                cached = _CONTEXT_CACHE.get(cache_key)
                if cached and cached[0] > now:
                    snap = cached[1]

            if snap is None:
                from core.database.models import SessionLocal

                def _run_with_session(fn, *args):
                    with SessionLocal() as db:
                        return fn(db, *args)

                t0 = time.time()
                identity_row, past_summaries, memories, past_user_msg_texts = await asyncio.gather(
                    asyncio.to_thread(_run_with_session, self._query_identity_row, user_id, session_id),
                    asyncio.to_thread(_run_with_session, self._query_past_summaries, user_id, session_id),
                    asyncio.to_thread(_run_with_session, self._query_memories, user_id),
                    asyncio.to_thread(_run_with_session, self._query_past_user_messages, user_id, session_id),
                )
                profile.query_total_ms = round((time.time() - t0) * 1000, 2)
                snap = self._build_snapshot_from_parts(
                    identity_row, past_summaries, memories, past_user_msg_texts
                )
                with _CONTEXT_CACHE_LOCK:
                    _prune_context_cache(now)
                    _CONTEXT_CACHE[cache_key] = (now + _CONTEXT_CACHE_TTL_SECONDS, snap)

            self._apply_snapshot_and_episodic(profile, snap, user_id, session_id, query)
        except Exception as e:
            print(f"[UnifiedCognitiveContextEngine] Error building async 3-tier profile: {e}")

        if user_language:
            profile.language = user_language

        profile.assembly_duration_ms = round((time.time() - start_time) * 1000, 2)
        return profile
