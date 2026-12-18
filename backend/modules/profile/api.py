import json
from datetime import datetime, timezone
from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy.orm import Session, joinedload
from pydantic import BaseModel, Field
from typing import List, Optional, Dict, Any

from core.database.models import (
    get_db,
    User,
    UserOnboarding,
    UserPersonaProfile,
    UserProfile,
    UserPreferences,
    UserGoal,
    UserJournal,
    CompanionMemory,
    LivingUserContext,
    Session as DBSession,
    Message,
    ExerciseLog,
    RiskLog,
    UserFeedback,
    MessageAnalysis,
    RefreshToken,
    UserFeatureAccess,
    record_audit_log,
    func,
)
from modules.authentication.api import get_current_user
from .schemas import ProfileResponse, ProfileUpdate

router = APIRouter(prefix="/api/user", tags=["user"])

class OnboardingData(BaseModel):
    preferred_name: Optional[str] = Field(None, max_length=50)
    age: Optional[int] = Field(None, ge=1, le=120)
    language: Optional[str] = Field(default="en-IN", max_length=15)
    conversation_style: Optional[str] = "auto_adaptive"
    consent: Optional[Dict[str, Any]] = None

@router.post("/onboarding")
def save_onboarding(
    data: OnboardingData,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    print(f"[ONBOARDING] Saving streamlined onboarding for User ID={current_user.id} ({current_user.username})...")
    try:
        # 1. Update or create UserOnboarding record
        onboarding = db.query(UserOnboarding).filter(UserOnboarding.user_id == current_user.id).first()
        
        if not onboarding:
            onboarding = UserOnboarding(user_id=current_user.id)
            db.add(onboarding)
            
        onboarding.preferred_name = data.preferred_name or current_user.username
        onboarding.language = data.language or "en-IN"
        onboarding.conversation_style = "auto_adaptive"
        
        # Generate clean summary
        summary = (
            f"User prefers to be called {data.preferred_name or current_user.username}. "
            f"They communicate primarily in {data.language or 'English'}. "
        )
        if data.age:
            summary += f"Age: {data.age}. "
        summary += "Communication tone is set to auto-adapt organically to their emotional state and needs."
        
        onboarding.summary = summary
        onboarding.raw_responses = data.model_dump()
        onboarding.is_completed = True
        onboarding.completed_at = func.now()

        # 2. Sync UserProfile (age & preferred_name)
        profile = db.query(UserProfile).filter(UserProfile.user_id == current_user.id).first()
        if not profile:
            profile = UserProfile(
                user_id=current_user.id,
                preferred_name=data.preferred_name or current_user.username,
                age=data.age
            )
            db.add(profile)
        else:
            profile.preferred_name = data.preferred_name or profile.preferred_name or current_user.username
            if data.age:
                profile.age = data.age

        # 3. Update User preferred language
        if data.language:
            db_user = db.query(User).filter(User.id == current_user.id).first()
            if db_user:
                db_user.preferred_language = data.language
            from modules.authentication.api import invalidate_auth_user_cache
            invalidate_auth_user_cache(current_user.id)

        # 4. Atomically sync UserPersonaProfile
        persona = db.query(UserPersonaProfile).filter(UserPersonaProfile.user_id == current_user.id).first()
        if not persona:
            persona = UserPersonaProfile(
                user_id=current_user.id,
                onboarding_complete=True,
                initial_presenting_topic="General Well-being & Check-in",
                communication_style="auto_adaptive"
            )
            db.add(persona)
        else:
            persona.onboarding_complete = True
            persona.communication_style = "auto_adaptive"

        # 5. Commit transaction
        db.commit()
        print(f"[ONBOARDING] Onboarding committed for User {current_user.id}: is_completed=True, lang={data.language}, name={data.preferred_name}")
        return {"status": "success", "message": "Onboarding data saved successfully"}
    except Exception as e:
        db.rollback()
        print(f"[ONBOARDING_ERROR] Transaction commit failed for User {current_user.id}, rolled back: {e}")
        raise HTTPException(status_code=500, detail="Failed to save onboarding data. Please try again.")

@router.get("/onboarding/status")
def get_onboarding_status(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    onboarding = db.query(UserOnboarding).filter(UserOnboarding.user_id == current_user.id).first()
    completed = onboarding.is_completed if (onboarding and onboarding.is_completed is not None) else False
    print(f"[ONBOARDING] GET /api/user/onboarding/status for User {current_user.id}: completed={completed}")
    return {
        "completed": completed
    }

@router.get("/profile", response_model=ProfileResponse)
def get_user_profile(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    profile = db.query(UserProfile).filter(UserProfile.user_id == current_user.id).first()
    onboarding = db.query(UserOnboarding).filter(UserOnboarding.user_id == current_user.id).first()
    
    # Calculate setup percentage (e.g. out of 4 core fields)
    core_fields = [
        profile.full_name if profile else None,
        profile.age if profile else None,
        profile.profession if profile else None,
        profile.preferred_name if profile else (onboarding.preferred_name if onboarding else None)
    ]
    completed_fields = sum(1 for f in core_fields if f)
    setup_percentage = int((completed_fields / len(core_fields)) * 100) if len(core_fields) > 0 else 0

    return ProfileResponse(
        username=current_user.username,
        email=current_user.email,
        full_name=profile.full_name if profile else None,
        preferred_name=profile.preferred_name if profile else (onboarding.preferred_name if onboarding else None),
        age=profile.age if profile else None,
        profession=profile.profession if profile else None,
        preferred_language=current_user.preferred_language or "en-IN",
        is_email_verified=True, # Stub
        member_since=current_user.created_at,
        setup_percentage=setup_percentage,
        onboarding_summary=onboarding.summary if onboarding else None,
        onboarding_goals=onboarding.goals if onboarding else [],
        onboarding_reasons=onboarding.reasons if onboarding else [],
        conversation_style=onboarding.conversation_style if onboarding else None
    )

@router.put("/profile", response_model=ProfileResponse)
def update_user_profile(
    data: ProfileUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    try:
        # Update User level fields
        if data.preferred_language is not None:
            current_user.preferred_language = data.preferred_language
            
        # Update Profile level fields
        profile = db.query(UserProfile).filter(UserProfile.user_id == current_user.id).first()
        if not profile:
            profile = UserProfile(user_id=current_user.id)
            db.add(profile)
            
        if data.full_name is not None:
            profile.full_name = data.full_name
        if data.preferred_name is not None:
            profile.preferred_name = data.preferred_name
        if data.age is not None:
            profile.age = data.age
        if data.profession is not None:
            profile.profession = data.profession
            
        db.commit()
        
        return get_user_profile(current_user=current_user, db=db)
    except Exception as e:
        db.rollback()
        print(f"[PROFILE_ERROR] Update failed for User {current_user.id}: {e}")
        raise HTTPException(status_code=500, detail="Failed to update profile. Please try again.")


@router.get("/export")
def export_my_data(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Self-service GDPR / Privacy Policy data access endpoint (PRIVACY_POLICY.md Section B.5).
    Exports all personal, profile, memory, journal, goal, and consultation history for the authenticated user.
    """
    profile = db.query(UserProfile).filter(UserProfile.user_id == current_user.id).first()
    onboarding = db.query(UserOnboarding).filter(UserOnboarding.user_id == current_user.id).first()
    preferences = db.query(UserPreferences).filter(UserPreferences.user_id == current_user.id).first()
    persona = db.query(UserPersonaProfile).filter(UserPersonaProfile.user_id == current_user.id).first()
    living_ctx = db.query(LivingUserContext).filter(LivingUserContext.user_id == current_user.id).first()
    goals = db.query(UserGoal).filter(UserGoal.user_id == current_user.id).order_by(UserGoal.created_at.asc()).all()
    journals = db.query(UserJournal).filter(UserJournal.user_id == current_user.id).order_by(UserJournal.created_at.asc()).all()
    memories = db.query(CompanionMemory).filter(CompanionMemory.user_id == current_user.id).order_by(CompanionMemory.created_at.asc()).all()
    feedbacks = db.query(UserFeedback).filter(UserFeedback.user_id == current_user.id).order_by(UserFeedback.created_at.asc()).all()
    exercise_logs = db.query(ExerciseLog).filter(ExerciseLog.user_id == current_user.id).order_by(ExerciseLog.started_at.asc()).all()

    sessions = (
        db.query(DBSession)
        .options(
            joinedload(DBSession.messages).joinedload(Message.emotion),
            joinedload(DBSession.note),
            joinedload(DBSession.feedback),
            joinedload(DBSession.session_summary),
        )
        .filter(DBSession.user_id == current_user.id)
        .order_by(DBSession.started_at.asc())
        .all()
    )

    export_payload = {
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "account": {
            "id": current_user.id,
            "username": current_user.username,
            "email": current_user.email,
            "preferred_language": current_user.preferred_language,
            "waitlist_status": current_user.waitlist_status,
            "created_at": current_user.created_at.isoformat() if current_user.created_at else None,
        },
        "profile": {
            "preferred_name": profile.preferred_name,
            "full_name": profile.full_name,
            "age": profile.age,
            "profession": profile.profession,
            "therapy_focus": profile.therapy_focus,
            "bio": profile.bio,
        } if profile else None,
        "onboarding": {
            "preferred_name": onboarding.preferred_name,
            "language": onboarding.language,
            "conversation_style": onboarding.conversation_style,
            "communication_mode": onboarding.communication_mode,
            "initial_emotion": onboarding.initial_emotion,
            "primary_goal": onboarding.primary_goal,
            "goals": onboarding.goals,
            "reasons": onboarding.reasons,
            "summary": onboarding.summary,
            "raw_responses": onboarding.raw_responses,
            "completed_at": onboarding.completed_at.isoformat() if onboarding.completed_at else None,
        } if onboarding else None,
        "preferences": {
            "theme": preferences.theme,
            "notifications_enabled": preferences.notifications_enabled,
        } if preferences else None,
        "persona": {
            "communication_style": persona.communication_style,
            "processing_preference": persona.processing_preference,
            "life_focus_areas": persona.life_focus_areas,
            "dominant_emotion": persona.dominant_emotion,
            "behavioral_notes": persona.behavioral_notes,
            "initial_presenting_topic": persona.initial_presenting_topic,
        } if persona else None,
        "living_context": {
            "compact_summary": living_ctx.compact_summary,
            "active_themes": living_ctx.active_themes,
            "unresolved_topics": living_ctx.unresolved_topics,
            "emotional_baseline": living_ctx.emotional_baseline,
        } if living_ctx else None,
        "goals": [
            {
                "id": g.id,
                "title": g.title,
                "description": g.description,
                "status": g.status,
                "created_at": g.created_at.isoformat() if g.created_at else None,
                "target_date": g.target_date.isoformat() if g.target_date else None,
            }
            for g in goals
        ],
        "journals": [
            {
                "id": j.id,
                "title": j.title,
                "content": j.content,
                "mood": j.mood,
                "created_at": j.created_at.isoformat() if j.created_at else None,
            }
            for j in journals
        ],
        "memories": [
            {
                "id": m.id,
                "memory_type": m.memory_type,
                "content": m.content,
                "importance_score": m.importance_score,
                "created_at": m.created_at.isoformat() if m.created_at else None,
            }
            for m in memories
        ],
        "sessions": [
            {
                "session_id": s.id,
                "channel": s.channel,
                "started_at": s.started_at.isoformat() if s.started_at else None,
                "ended_at": s.ended_at.isoformat() if s.ended_at else None,
                "is_crisis_flagged": s.is_crisis_flagged,
                "dominant_emotion": s.dominant_emotion,
                "summary": {
                    "main_topics": s.session_summary.main_topics,
                    "emotional_progression": s.session_summary.emotional_progression,
                    "important_context": s.session_summary.important_context,
                    "unresolved_topics": s.session_summary.unresolved_topics,
                } if s.session_summary else None,
                "note": {
                    "summary": s.note.summary,
                    "key_insights": s.note.key_insights,
                    "next_steps": s.note.next_steps,
                } if s.note else None,
                "feedback": {
                    "rating": s.feedback.rating,
                    "comments": s.feedback.comments,
                } if s.feedback else None,
                "messages": [
                    {
                        "role": msg.role,
                        "content": msg.content,
                        "language": msg.language,
                        "created_at": msg.created_at.isoformat() if msg.created_at else None,
                        "emotion": msg.emotion.emotion_label if msg.emotion else None,
                    }
                    for msg in s.messages
                ],
            }
            for s in sessions
        ],
        "exercise_logs": [
            {
                "id": ex.id,
                "exercise_type": ex.exercise_type,
                "state": ex.state,
                "pre_emotion": ex.pre_emotion,
                "post_emotion": ex.post_emotion,
                "user_feedback": ex.user_feedback,
                "started_at": ex.started_at.isoformat() if ex.started_at else None,
                "completed_at": ex.completed_at.isoformat() if ex.completed_at else None,
            }
            for ex in exercise_logs
        ],
        "feedbacks": [
            {
                "id": fb.id,
                "rating": fb.rating,
                "ratings": fb.ratings,
                "content": fb.content,
                "feedback_type": fb.feedback_type,
                "created_at": fb.created_at.isoformat() if fb.created_at else None,
            }
            for fb in feedbacks
        ],
    }

    record_audit_log(
        "USER_DATA_EXPORT",
        "user",
        actor_type="user",
        actor_id=str(current_user.id),
        target_type="user",
        target_id=str(current_user.id),
        details=f"User {current_user.id} exported personal data archive",
        db=db,
    )

    body = json.dumps(export_payload, ensure_ascii=False, indent=2)
    return Response(
        content=body,
        media_type="application/json",
        headers={
            "Content-Disposition": f"attachment; filename=mythri_data_export_{current_user.id}.json"
        },
    )


@router.delete("/history")
def delete_my_history(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Self-service conversation history & memory deletion endpoint (PRIVACY_POLICY.md Section B.5).
    Removes all sessions, messages, summaries, risk logs, memories, journals, and living context
    while keeping the user's account active.
    """
    try:
        user_sessions = db.query(DBSession).filter(DBSession.user_id == current_user.id).all()
        session_ids = [s.id for s in user_sessions]

        # Clear in-memory state trackers for deleted sessions
        try:
            from rag.brain.state_tracker import tracker
            for sid in session_ids:
                tracker.clear_session(sid) if hasattr(tracker, "clear_session") else None
        except Exception:
            pass

        db.query(RiskLog).filter(RiskLog.user_id == current_user.id).delete(synchronize_session=False)
        db.query(MessageAnalysis).filter(MessageAnalysis.user_id == current_user.id).delete(synchronize_session=False)
        db.query(ExerciseLog).filter(ExerciseLog.user_id == current_user.id).delete(synchronize_session=False)

        for sess in user_sessions:
            db.delete(sess)

        deleted_memories = db.query(CompanionMemory).filter(CompanionMemory.user_id == current_user.id).delete(synchronize_session=False)
        deleted_journals = db.query(UserJournal).filter(UserJournal.user_id == current_user.id).delete(synchronize_session=False)
        db.query(LivingUserContext).filter(LivingUserContext.user_id == current_user.id).delete(synchronize_session=False)
        db.query(UserPersonaProfile).filter(UserPersonaProfile.user_id == current_user.id).delete(synchronize_session=False)

        db.commit()

        record_audit_log(
            "USER_HISTORY_DELETE",
            "user",
            severity="warning",
            actor_type="user",
            actor_id=str(current_user.id),
            target_type="user_history",
            target_id=str(current_user.id),
            details=(
                f"User {current_user.id} deleted conversation history "
                f"(sessions={len(session_ids)}, memories={deleted_memories}, journals={deleted_journals})"
            ),
            db=db,
        )

        return {
            "status": "success",
            "deleted_sessions": len(session_ids),
            "deleted_memories": deleted_memories,
            "deleted_journals": deleted_journals,
            "message": "Your conversation history and memory data have been permanently deleted.",
        }
    except Exception as e:
        db.rollback()
        print(f"[PROFILE_HISTORY_DELETE_ERROR] User {current_user.id}: {e}")
        raise HTTPException(status_code=500, detail="Failed to delete conversation history. Please try again.")


@router.delete("/account")
def delete_my_account(
    response: Response,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Self-service permanent account & data deletion endpoint (PRIVACY_POLICY.md Section B.5).
    Deletes the user account, revokes refresh tokens, removes all associated records,
    and attempts best-effort Firebase user removal.
    """
    user_id = current_user.id
    user_email = current_user.email

    try:
        # Best-effort Firebase removal if Admin SDK is initialized
        try:
            import firebase_admin
            import firebase_admin.auth as fb_auth
            if firebase_admin._apps:
                fb_user = fb_auth.get_user_by_email(user_email)
                fb_auth.delete_user(fb_user.uid)
        except Exception:
            pass

        # Explicit cleanup for child tables that may not cascade in SQLite without PRAGMA foreign_keys
        db.query(UserFeedback).filter(UserFeedback.user_id == user_id).delete(synchronize_session=False)
        db.query(RiskLog).filter(RiskLog.user_id == user_id).delete(synchronize_session=False)
        db.query(MessageAnalysis).filter(MessageAnalysis.user_id == user_id).delete(synchronize_session=False)
        db.query(UserFeatureAccess).filter(UserFeatureAccess.user_id == user_id).delete(synchronize_session=False)
        db.query(RefreshToken).filter(RefreshToken.user_id == user_id).delete(synchronize_session=False)

        db.delete(current_user)
        db.commit()

        response.delete_cookie("refresh_token")

        record_audit_log(
            "USER_ACCOUNT_DELETE",
            "user",
            severity="warning",
            actor_type="user",
            actor_id=str(user_id),
            target_type="user",
            target_id=str(user_id),
            details=f"User {user_id} permanently deleted their account and all associated data",
        )

        return {
            "status": "success",
            "message": "Your account and all associated data have been permanently deleted.",
        }
    except Exception as e:
        db.rollback()
        print(f"[PROFILE_ACCOUNT_DELETE_ERROR] User {user_id}: {e}")
        raise HTTPException(status_code=500, detail="Failed to delete account. Please try again.")
