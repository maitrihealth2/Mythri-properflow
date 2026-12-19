import os
import uuid
from typing import Optional
from datetime import datetime, timedelta, timezone
import csv
from io import StringIO
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from sqlalchemy.orm import Session
from sqlalchemy import func
from pydantic import BaseModel, Field
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
import jwt

from core.database.models import (
    get_db,
    User,
    UserOnboarding,
    UserFeedback,
    UserProfile,
    Session as DBSession,
    Message,
    MessageEmotion,
    AppConfiguration,
    AuditLog,
    record_audit_log,
)
from core.middleware.audit import _pseudonymize_ip
from core.middleware.security import _get_real_ip
from modules.authentication.service import SECRET_KEY, ALGORITHM, ISSUER, AUDIENCE

def _sanitize_csv_cell(value):
    """CWE-1236: Neutralize formula injection in CSV exports."""
    if isinstance(value, str) and value:
        if value[0] in ('=', '+', '-', '@', '\t', '\r', '|', '%'):
            return f"'{value}"
    return value


def _mask_email(email: str | None) -> str:
    """Masks an email address for privacy-preserving admin exports (e.g. a***z@domain.com)."""
    if not email or "@" not in email:
        return "" if not email else "***"
    local, domain = email.split("@", 1)
    if len(local) <= 1:
        masked_local = "*"
    elif len(local) == 2:
        masked_local = f"{local[0]}*"
    else:
        masked_local = f"{local[0]}***{local[-1]}"
    return f"{masked_local}@{domain}"


def _pseudonymize_username(username: str | None, user_id: int | None = None) -> str:
    """Pseudonymizes/masks a username so CSV exports do not leak raw user handles."""
    if not username:
        return f"user_{user_id}" if user_id is not None else "unknown"
    if len(username) <= 2:
        return f"{username[0]}*"
    return f"{username[0]}***{username[-1]}"


router = APIRouter(prefix="/api/admin", tags=["admin"])
admin_bearer = HTTPBearer()

_REVOKED_ADMIN_JTIS: set = set()

def require_admin(request: Request, credentials: HTTPAuthorizationCredentials = Depends(admin_bearer)):
    try:
        payload = jwt.decode(
            credentials.credentials,
            SECRET_KEY,
            algorithms=[ALGORITHM],
            issuer=ISSUER,
            audience=AUDIENCE
        )
        if payload.get("type") != "admin_access" or payload.get("role") != "admin":
            raise HTTPException(status_code=403, detail="Not authorized")
        jti = payload.get("jti")
        if jti and jti in _REVOKED_ADMIN_JTIS:
            raise HTTPException(status_code=403, detail="Admin session revoked")
        request.state.actor_type = "admin"
        request.state.actor_id = payload.get("email") or "admin"
        return payload
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=403, detail="Invalid admin token")

@router.post("/logout")
def admin_logout(admin=Depends(require_admin)):
    jti = admin.get("jti")
    if jti:
        _REVOKED_ADMIN_JTIS.add(jti)
    return {"status": "success", "message": "Admin session terminated"}

import secrets

class AdminLoginRequest(BaseModel):
    email: str
    password: str

@router.post("/login")
def admin_login(request: Request, req: AdminLoginRequest):
    admin_email = os.getenv("ADMIN_EMAIL")   # No default — must be explicitly configured
    admin_pass  = os.getenv("ADMIN_PASSWORD")

    # Both must be explicitly set; never fall back to a predictable default
    if not admin_email or not admin_pass:
        raise HTTPException(status_code=403, detail="Not authorized")

    if secrets.compare_digest(req.email, admin_email) and secrets.compare_digest(req.password, admin_pass):
        now = datetime.now(timezone.utc)
        # HIGH-02: Constrain admin token lifetime to 2 hours (was 12 hours)
        payload = {
            "role": "admin",
            "email": req.email,
            "exp": now + timedelta(hours=2),
            "iat": now,
            "nbf": now,
            "iss": ISSUER,
            "aud": AUDIENCE,
            "jti": str(uuid.uuid4()),
            "type": "admin_access"
        }
        token = jwt.encode(payload, SECRET_KEY, algorithm=ALGORITHM)
        record_audit_log(
            "ADMIN_LOGIN_SUCCESS",
            "admin",
            actor_type="admin",
            actor_id=req.email,
            target_type="admin_session",
            ip_address=_pseudonymize_ip(_get_real_ip(request)),
            details=f"Admin {req.email} authenticated successfully",
        )
        return {"token": token}

    from security.sentinel import sentinel
    client_ip = _get_real_ip(request)
    sentinel.record_event(client_ip, "ADMIN_LOGIN_FAILED", req.email)
    raise HTTPException(status_code=401, detail="Invalid admin credentials")

@router.get("/consents")
def get_consents(admin=Depends(require_admin), db: Session = Depends(get_db)):
    results = db.query(UserOnboarding, User).join(User, UserOnboarding.user_id == User.id).all()
    consents = []
    for onboarding, user in results:
        consents.append({
            "user_id": user.id,
            "username": user.username,
            "email": user.email,
            "completed_at": onboarding.completed_at,
            "raw_responses": onboarding.raw_responses,
        })
    return {"consents": consents}

class FeedbackModeUpdate(BaseModel):
    mode: str = Field(..., pattern="^(new|old)$")

@router.get("/feedback/mode")
def get_admin_feedback_mode(admin=Depends(require_admin), db: Session = Depends(get_db)):
    config = db.query(AppConfiguration).filter(AppConfiguration.config_key == "feedback_flow_version").first()
    mode = config.config_value if config else "new"
    return {"feedback_mode": mode, "mode": mode}

@router.post("/feedback/mode")
def set_admin_feedback_mode(payload: FeedbackModeUpdate, admin=Depends(require_admin), db: Session = Depends(get_db)):
    from modules.config.api import invalidate_feedback_mode_cache

    config = db.query(AppConfiguration).filter(AppConfiguration.config_key == "feedback_flow_version").first()
    if not config:
        config = AppConfiguration(config_key="feedback_flow_version", config_value=payload.mode)
        db.add(config)
    else:
        config.config_value = payload.mode
    db.commit()
    invalidate_feedback_mode_cache()
    admin_email = admin.get("email", "admin")
    record_audit_log(
        "ADMIN_CONFIG_UPDATE",
        "admin",
        actor_type="admin",
        actor_id=admin_email,
        target_type="config",
        target_id="feedback_flow_version",
        details=f"Admin {admin_email} set feedback_flow_version={payload.mode}",
        db=db,
    )
    return {"status": "success", "feedback_mode": config.config_value, "mode": config.config_value}

@router.get("/feedback")
def get_feedback(admin=Depends(require_admin), db: Session = Depends(get_db)):
    results = db.query(UserFeedback, User).join(User, UserFeedback.user_id == User.id).order_by(UserFeedback.created_at.desc()).all()
    feedbacks = []
    for feedback, user in results:
        feedbacks.append({
            "id": feedback.id,
            "user_id": user.id,
            "username": user.username,
            "email": user.email,
            "content": feedback.content,
            "rating": feedback.rating or 5,
            "ratings": feedback.ratings,
            "feedback_type": feedback.feedback_type or "general",
            "session_id": feedback.session_id,
            "created_at": feedback.created_at,
        })
    return {"feedbacks": feedbacks}

@router.get("/users")
def get_users(admin=Depends(require_admin), db: Session = Depends(get_db), search: str = "", status: str = "", skip: int = 0, limit: int = 50):
    # MED-07: Cap maximum page size to prevent full-table dump
    limit = min(limit, 100)
    base_query = db.query(User)
    if search:
        search_term = f"%{search}%"
        base_query = base_query.filter((User.username.ilike(search_term)) | (User.email.ilike(search_term)))
    
    if status == "waitlisted":
        base_query = base_query.filter(User.waitlist_status == "waitlisted")
    elif status == "approved":
        base_query = base_query.filter((User.waitlist_status == "approved") | (User.waitlist_status == None))
    elif status == "blocked":
        base_query = base_query.filter(User.is_active == False)

    total = base_query.count()

    waitlist_count = db.query(User).filter(User.waitlist_status == "waitlisted").count()
    approved_count = db.query(User).filter((User.waitlist_status == "approved") | (User.waitlist_status == None)).count()
    blocked_count = db.query(User).filter(User.is_active == False).count()

    query = db.query(
        User, 
        func.count(DBSession.id).label('session_count'),
        func.max(DBSession.updated_at).label('last_active')
    ).outerjoin(DBSession, User.id == DBSession.user_id)
    
    if search:
        search_term = f"%{search}%"
        query = query.filter((User.username.ilike(search_term)) | (User.email.ilike(search_term)))

    if status == "waitlisted":
        query = query.filter(User.waitlist_status == "waitlisted")
    elif status == "approved":
        query = query.filter((User.waitlist_status == "approved") | (User.waitlist_status == None))
    elif status == "blocked":
        query = query.filter(User.is_active == False)
        
    query = query.group_by(User.id).order_by(User.created_at.desc()).offset(skip).limit(limit)
    
    users = []
    for user, session_count, last_active in query.all():
        users.append({
            "id": user.id,
            "username": user.username,
            "email": user.email,
            "preferred_language": user.preferred_language,
            "created_at": user.created_at,
            "is_active": user.is_active,
            "waitlist_status": user.waitlist_status or "approved",
            "waitlist_number": user.waitlist_number,
            "session_count": session_count,
            "last_active": last_active or user.updated_at
        })
    return {
        "users": users,
        "total": total,
        "waitlist_count": waitlist_count,
        "approved_count": approved_count,
        "blocked_count": blocked_count
    }

@router.get("/users/{user_id}")
def get_user_detail(user_id: int, admin=Depends(require_admin), db: Session = Depends(get_db)):
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
        
    profile = db.query(UserProfile).filter(UserProfile.user_id == user_id).first()
    session_count = db.query(func.count(DBSession.id)).filter(DBSession.user_id == user_id).scalar()
    
    return {
        "id": user.id,
        "username": user.username,
        "email": user.email,
        "preferred_language": user.preferred_language,
        "created_at": user.created_at,
        "is_active": user.is_active,
        "waitlist_status": user.waitlist_status or "approved",
        "waitlist_number": user.waitlist_number,
        "profile": {
            "bio": profile.bio if profile else None,
            "age": profile.age if profile else None,
            "preferred_name": profile.preferred_name if profile else None,
            "full_name": profile.full_name if profile else None,
            "profession": profile.profession if profile else None,
            "therapy_focus": profile.therapy_focus if profile else None,
        } if profile else None,
        "activity_summary": {
            "total_sessions": session_count,
            "last_activity": user.updated_at
        }
    }

@router.get("/users/{user_id}/sessions")
def get_user_sessions(user_id: int, admin=Depends(require_admin), db: Session = Depends(get_db)):
    sessions = db.query(DBSession).filter(DBSession.user_id == user_id).order_by(DBSession.started_at.desc()).all()
    results = []
    for sess in sessions:
        msg_count = db.query(func.count(Message.id)).filter(Message.session_id == sess.id).scalar()
        results.append({
            "id": sess.id,
            "session_token": sess.session_token,
            "started_at": sess.started_at,
            "ended_at": sess.ended_at,
            "channel": sess.channel,
            "is_crisis_flagged": sess.is_crisis_flagged,
            "message_count": msg_count
        })
    return {"sessions": results}

@router.get("/sessions/{session_id}")
def get_session_messages(session_id: int, admin=Depends(require_admin), db: Session = Depends(get_db)):
    from core.logger.terminal import CommandCenter
    from security.pii_scrubber import scrub_pii
    session = db.query(DBSession).filter(DBSession.id == session_id).first()
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
        
    messages = db.query(Message).filter(Message.session_id == session_id).order_by(Message.created_at.asc()).all()
    results = []
    for msg in messages:
        # PII Minimization: Scrub sensitive PII in admin inspection
        clean_content, _ = scrub_pii(msg.content)
        results.append({
            "id": msg.id,
            "role": msg.role,
            "content": clean_content,
            "created_at": msg.created_at,
            "emotion": msg.emotion.emotion_label if msg.emotion else None
        })
        
    admin_email = admin.get("email", "admin")
    CommandCenter.log_db("ADMIN", f"Admin {admin_email} viewed session {session_id}")
    record_audit_log(
        "ADMIN_SESSION_VIEW",
        "admin",
        actor_type="admin",
        actor_id=admin_email,
        target_type="session",
        target_id=str(session_id),
        details=f"Admin {admin_email} viewed session {session_id}",
        db=db,
    )
    return {"messages": results, "session": {"started_at": session.started_at, "channel": session.channel}}

@router.get("/users/{user_id}/export")
def export_user_data(user_id: int, admin=Depends(require_admin), db: Session = Depends(get_db)):
    from core.logger.terminal import CommandCenter
    from security.pii_scrubber import scrub_pii
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
        
    output = StringIO()
    writer = csv.writer(output, quoting=csv.QUOTE_MINIMAL)
    def write_row_sanitized(row):
        writer.writerow([_sanitize_csv_cell(c) for c in row])

    masked_username = _pseudonymize_username(user.username, user.id)
    masked_email = _mask_email(user.email)
    
    write_row_sanitized([
        "user_id", "username", "email", "preferred_language", "created_at",
        "session_id", "session_crisis_flagged", "session_risk_level",
        "session_started_at", "session_ended_at",
        "message_id", "sender", "timestamp",
        "message_risk_level", "message_risk_score", "is_crisis_message",
        "message"
    ])
    
    sessions = db.query(DBSession).filter(DBSession.user_id == user_id).order_by(DBSession.started_at.asc()).all()
    
    for sess in sessions:
        session_crisis_str = "Yes" if sess.is_crisis_flagged else "No"
        session_risk_lvl = sess.risk_level or "low"
        messages = db.query(Message).filter(Message.session_id == sess.id).order_by(Message.created_at.asc()).all()
        if not messages:
            write_row_sanitized([
                user.id, masked_username, masked_email, user.preferred_language, user.created_at.isoformat() if user.created_at else "",
                sess.id, session_crisis_str, session_risk_lvl,
                sess.started_at.isoformat() if sess.started_at else "", sess.ended_at.isoformat() if sess.ended_at else "",
                "", "", "", "", "", "", ""
            ])
        else:
            for msg in messages:
                is_user = (msg.role == "user")
                is_crisis_msg = "Yes" if (is_user and msg.is_crisis_flagged) else "No"
                if is_user:
                    msg_risk_level = msg.analysis.risk_level if (msg.analysis and msg.analysis.risk_level) else ("CRITICAL" if msg.is_crisis_flagged else "Low")
                    msg_risk_score = msg.analysis.risk_score if (msg.analysis and msg.analysis.risk_score is not None) else (1.0 if msg.is_crisis_flagged else 0.0)
                else:
                    msg_risk_level = ""
                    msg_risk_score = ""
                clean_content, _ = scrub_pii(msg.content)
                write_row_sanitized([
                    user.id, masked_username, masked_email, user.preferred_language, user.created_at.isoformat() if user.created_at else "",
                    sess.id, session_crisis_str, session_risk_lvl,
                    sess.started_at.isoformat() if sess.started_at else "", sess.ended_at.isoformat() if sess.ended_at else "",
                    msg.id, msg.role, msg.created_at.isoformat() if msg.created_at else "",
                    msg_risk_level, msg_risk_score, is_crisis_msg,
                    clean_content
                ])
                
    response = Response(content=output.getvalue(), media_type="text/csv")
    date_str = datetime.now().strftime("%Y%m%d")
    response.headers["Content-Disposition"] = f"attachment; filename=mythri_user_{user_id}_{date_str}.csv"
    
    admin_email = admin.get("email", "admin")
    CommandCenter.log_db("ADMIN", f"Admin {admin_email} exported CSV for user {user_id}")
    record_audit_log(
        "ADMIN_USER_EXPORT",
        "admin",
        actor_type="admin",
        actor_id=admin_email,
        target_type="user",
        target_id=str(user_id),
        details=f"Admin {admin_email} exported CSV for user {user_id}",
        db=db,
    )
    return response

@router.get("/sessions/{session_id}/export")
def export_session_data(session_id: int, admin=Depends(require_admin), db: Session = Depends(get_db)):
    """Export a specific single session and all its messages to CSV (with sensitive fields redacted)."""
    from core.logger.terminal import CommandCenter
    from security.pii_scrubber import scrub_pii
    session = db.query(DBSession).filter(DBSession.id == session_id).first()
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
        
    user = db.query(User).filter(User.id == session.user_id).first()
    
    output = StringIO()
    writer = csv.writer(output, quoting=csv.QUOTE_MINIMAL)
    def write_row_sanitized(row):
        writer.writerow([_sanitize_csv_cell(c) for c in row])
    
    write_row_sanitized([
        "session_id", "user_id", "username", "email",
        "channel", "session_crisis_flagged", "session_risk_level", "session_risk_score",
        "session_started_at", "session_ended_at",
        "message_id", "sender", "timestamp",
        "message_risk_level", "message_risk_score", "is_crisis_message",
        "emotion", "message"
    ])
    
    messages = db.query(Message).filter(Message.session_id == session.id).order_by(Message.created_at.asc()).all()
    
    user_id = user.id if user else session.user_id
    masked_username = _pseudonymize_username(user.username if user else None, user_id)
    masked_email = _mask_email(user.email if user else None)
    session_crisis_str = "Yes" if session.is_crisis_flagged else "No"
    session_risk_lvl = session.risk_level or "low"
    session_risk_scr = session.risk_score if session.risk_score is not None else 0.0
    
    if not messages:
        write_row_sanitized([
            session.id, user_id, masked_username, masked_email,
            session.channel, session_crisis_str, session_risk_lvl, session_risk_scr,
            session.started_at.isoformat() if session.started_at else "",
            session.ended_at.isoformat() if session.ended_at else "",
            "", "", "", "", "", "", "", ""
        ])
    else:
        for msg in messages:
            emotion_lbl = msg.emotion.emotion_label if msg.emotion else ""
            is_user = (msg.role == "user")
            is_crisis_msg = "Yes" if (is_user and msg.is_crisis_flagged) else "No"
            
            if is_user:
                if msg.analysis and msg.analysis.risk_level:
                    msg_risk_level = msg.analysis.risk_level
                else:
                    msg_risk_level = "CRITICAL" if msg.is_crisis_flagged else "Low"
                    
                if msg.analysis and msg.analysis.risk_score is not None:
                    msg_risk_score = msg.analysis.risk_score
                else:
                    msg_risk_score = 1.0 if msg.is_crisis_flagged else 0.0
            else:
                msg_risk_level = ""
                msg_risk_score = ""
                
            clean_content, _ = scrub_pii(msg.content)
            write_row_sanitized([
                session.id, user_id, masked_username, masked_email,
                session.channel, session_crisis_str, session_risk_lvl, session_risk_scr,
                session.started_at.isoformat() if session.started_at else "",
                session.ended_at.isoformat() if session.ended_at else "",
                msg.id, msg.role, msg.created_at.isoformat() if msg.created_at else "",
                msg_risk_level, msg_risk_score, is_crisis_msg,
                emotion_lbl, clean_content
            ])
            
    response = Response(content=output.getvalue(), media_type="text/csv")
    date_str = datetime.now().strftime("%Y%m%d_%H%M%S")
    response.headers["Content-Disposition"] = f"attachment; filename=mythri_session_{session_id}_{date_str}.csv"
    
    admin_email = admin.get("email", "admin")
    CommandCenter.log_db("ADMIN", f"Admin {admin_email} exported CSV for session {session_id}")
    record_audit_log(
        "ADMIN_SESSION_EXPORT",
        "admin",
        actor_type="admin",
        actor_id=admin_email,
        target_type="session",
        target_id=str(session_id),
        details=f"Admin {admin_email} exported CSV for session {session_id}",
        db=db,
    )
    return response


class BulkDeleteRequest(BaseModel):
    user_ids: list[int] = Field(..., min_length=1, max_length=100)

@router.post("/users/bulk-delete")
async def bulk_delete_users(req: BulkDeleteRequest, admin=Depends(require_admin), db: Session = Depends(get_db)):
    """Delete multiple users from the database and Firebase Auth."""
    from core.logger.terminal import CommandCenter

    admin_email = admin.get("email", "admin")

    if not req.user_ids:
        raise HTTPException(status_code=400, detail="No user IDs provided")

    deleted = []
    errors = []

    # Check if Firebase Admin SDK is initialized
    firebase_admin_available = False
    try:
        import firebase_admin
        import firebase_admin.auth as fb_auth
        firebase_admin_available = bool(firebase_admin._apps)
    except ImportError:
        pass

    for uid in req.user_ids:
        user = db.query(User).filter(User.id == uid).first()
        if not user:
            errors.append({"id": uid, "error": "User not found"})
            continue

        user_email = user.email
        firebase_note = "skipped (Admin SDK not initialized)"

        # 1. Delete from Firebase Auth (best-effort via Admin SDK)
        if firebase_admin_available:
            try:
                fb_user = fb_auth.get_user_by_email(user_email)
                fb_auth.delete_user(fb_user.uid)
                firebase_note = "deleted from Firebase"
                CommandCenter.log_db("ADMIN", f"Firebase user {fb_user.uid} ({user_email}) deleted")
            except fb_auth.UserNotFoundError:
                firebase_note = "not found in Firebase"
            except Exception as fb_err:
                firebase_note = f"Firebase error: {str(fb_err)}"
                CommandCenter.log_db("ADMIN", f"Firebase delete failed for {user_email}: {fb_err}")

        # 2. Delete from DB — cascade removes sessions, messages, profile, memory, etc.
        try:
            db.delete(user)
            db.commit()
            deleted.append({"id": uid, "email": user_email, "firebase": firebase_note})
            CommandCenter.log_db("ADMIN", f"Admin {admin_email} deleted user {uid} ({user_email}) from DB")
            record_audit_log(
                "ADMIN_USER_DELETE",
                "admin",
                severity="warning",
                actor_type="admin",
                actor_id=admin_email,
                target_type="user",
                target_id=str(uid),
                details=f"Admin {admin_email} deleted user {uid} ({user_email}); firebase={firebase_note}",
                db=db,
            )
        except Exception as db_err:
            db.rollback()
            errors.append({"id": uid, "error": str(db_err)})

    return {
        "deleted": deleted,
        "errors": errors,
        "message": f"Deleted {len(deleted)} user(s). {len(errors)} error(s)."
    }


class UserWaitlistRequest(BaseModel):
    status: str = Field(..., pattern="^(waitlisted|approved|rejected)$")

@router.put("/users/{user_id}/waitlist")
def update_user_waitlist_status(user_id: int, req: UserWaitlistRequest, admin=Depends(require_admin), db: Session = Depends(get_db)):
    """Update a user's waitlist access status (e.g. approve or move to waitlist)."""
    from core.logger.terminal import CommandCenter
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    user.waitlist_status = req.status
    if req.status == "approved":
        user.is_active = True
    elif req.status == "waitlisted" and not user.waitlist_number:
        highest_number = db.query(func.coalesce(func.max(User.waitlist_number), 0)).scalar() or 0
        user.waitlist_number = highest_number + 1

    db.commit()
    db.refresh(user)

    admin_email = admin.get("email", "admin")
    CommandCenter.log_db("ADMIN", f"Admin {admin_email} set waitlist status to {req.status} for user {user_id} ({user.email})")
    record_audit_log(
        "ADMIN_WAITLIST_UPDATE",
        "admin",
        actor_type="admin",
        actor_id=admin_email,
        target_type="user",
        target_id=str(user_id),
        details=f"Admin {admin_email} set waitlist status to {req.status} for user {user_id} ({user.email})",
        metadata_json={"status": req.status},
        db=db,
    )

    return {
        "id": user.id,
        "username": user.username,
        "email": user.email,
        "is_active": user.is_active,
        "waitlist_status": user.waitlist_status,
        "waitlist_number": user.waitlist_number,
        "message": f"User waitlist status updated to {req.status}"
    }


class BulkWaitlistRequest(BaseModel):
    user_ids: list[int] = Field(..., min_length=1, max_length=100)
    status: str = Field(..., pattern="^(waitlisted|approved|rejected)$")

@router.post("/users/bulk-waitlist")
def bulk_update_waitlist_status(req: BulkWaitlistRequest, admin=Depends(require_admin), db: Session = Depends(get_db)):
    """Bulk update waitlist status for multiple users."""
    from core.logger.terminal import CommandCenter
    if not req.user_ids:
        raise HTTPException(status_code=400, detail="No user IDs provided")

    users = db.query(User).filter(User.id.in_(req.user_ids)).all()
    highest_number = None
    for user in users:
        user.waitlist_status = req.status
        if req.status == "approved":
            user.is_active = True
        elif req.status == "waitlisted" and not user.waitlist_number:
            if highest_number is None:
                highest_number = db.query(func.coalesce(func.max(User.waitlist_number), 0)).scalar() or 0
            highest_number += 1
            user.waitlist_number = highest_number

    db.commit()

    admin_email = admin.get("email", "admin")
    CommandCenter.log_db("ADMIN", f"Admin {admin_email} bulk updated {len(users)} users to waitlist status {req.status}")
    record_audit_log(
        "ADMIN_WAITLIST_BULK_UPDATE",
        "admin",
        actor_type="admin",
        actor_id=admin_email,
        target_type="user_batch",
        details=f"Admin {admin_email} bulk updated {len(users)} users to waitlist status {req.status}",
        metadata_json={"user_ids": [u.id for u in users], "status": req.status},
        db=db,
    )

    return {
        "updated_count": len(users),
        "status": req.status,
        "message": f"Successfully updated {len(users)} user(s) to {req.status}"
    }


class UserStatusRequest(BaseModel):
    is_active: bool

@router.put("/users/{user_id}/status")
def update_user_status(user_id: int, req: UserStatusRequest, admin=Depends(require_admin), db: Session = Depends(get_db)):
    """Block or unblock a user."""
    from core.logger.terminal import CommandCenter
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    
    user.is_active = req.is_active
    db.commit()
    db.refresh(user)
    
    admin_email = admin.get("email", "admin")
    action_str = "unblocked" if req.is_active else "blocked"
    CommandCenter.log_db("ADMIN", f"Admin {admin_email} {action_str} user {user_id} ({user.email})")
    record_audit_log(
        "ADMIN_USER_STATUS",
        "admin",
        severity="warning" if not req.is_active else "info",
        actor_type="admin",
        actor_id=admin_email,
        target_type="user",
        target_id=str(user_id),
        details=f"Admin {admin_email} {action_str} user {user_id} ({user.email})",
        metadata_json={"is_active": req.is_active},
        db=db,
    )
    
    return {
        "id": user.id,
        "username": user.username,
        "email": user.email,
        "is_active": user.is_active,
        "message": f"User successfully {action_str}"
    }


class BulkStatusRequest(BaseModel):
    user_ids: list[int] = Field(..., min_length=1, max_length=100)
    is_active: bool

@router.post("/users/bulk-status")
def bulk_update_user_status(req: BulkStatusRequest, admin=Depends(require_admin), db: Session = Depends(get_db)):
    """Bulk block or unblock multiple users."""
    from core.logger.terminal import CommandCenter
    if not req.user_ids:
        raise HTTPException(status_code=400, detail="No user IDs provided")
    
    users = db.query(User).filter(User.id.in_(req.user_ids)).all()
    for user in users:
        user.is_active = req.is_active
    db.commit()
    
    admin_email = admin.get("email", "admin")
    action_str = "unblocked" if req.is_active else "blocked"
    CommandCenter.log_db("ADMIN", f"Admin {admin_email} bulk {action_str} {len(users)} user(s)")
    record_audit_log(
        "ADMIN_USER_BULK_STATUS",
        "admin",
        severity="warning" if not req.is_active else "info",
        actor_type="admin",
        actor_id=admin_email,
        target_type="user_batch",
        details=f"Admin {admin_email} bulk {action_str} {len(users)} user(s)",
        metadata_json={"user_ids": [u.id for u in users], "is_active": req.is_active},
        db=db,
    )
    
    return {
        "updated_count": len(users),
        "is_active": req.is_active,
        "message": f"Successfully {action_str} {len(users)} user(s)"
    }


class AllUsersStatusRequest(BaseModel):
    is_active: bool
    confirmation_phrase: str

@router.post("/users/all-status")
def update_all_users_status(req: AllUsersStatusRequest, admin=Depends(require_admin), db: Session = Depends(get_db)):
    """
    HIGH-03: Block or unblock ALL users in the system.
    Requires explicit confirmation_phrase to prevent catastrophic accidental or automated lockouts.
    """
    expected_phrase = "CONFIRM_UNBLOCK_ALL_USERS" if req.is_active else "CONFIRM_BLOCK_ALL_USERS"
    if req.confirmation_phrase != expected_phrase:
        raise HTTPException(
            status_code=400,
            detail=f"Safety check failed. To modify all users at once, confirmation_phrase must be '{expected_phrase}'."
        )

    from core.logger.terminal import CommandCenter
    updated_count = db.query(User).update({User.is_active: req.is_active})
    db.commit()
    
    admin_email = admin.get("email", "admin")
    action_str = "unblocked" if req.is_active else "blocked"
    CommandCenter.log_db("ADMIN", f"Admin {admin_email} {action_str} ALL {updated_count} users")
    record_audit_log(
        "ADMIN_ALL_USERS_STATUS",
        "admin",
        severity="critical" if not req.is_active else "warning",
        actor_type="admin",
        actor_id=admin_email,
        target_type="all_users",
        details=f"Admin {admin_email} {action_str} ALL {updated_count} users",
        metadata_json={"is_active": req.is_active, "updated_count": updated_count},
        db=db,
    )
    
    return {
        "updated_count": updated_count,
        "is_active": req.is_active,
        "message": f"Successfully {action_str} all {updated_count} users"
    }


# ── Threat Sentinel & Persistent Audit Log Endpoints ─────────────────────────

@router.get("/audit-logs")
def get_audit_logs(
    category: str = "",
    event_type: str = "",
    limit: int = 100,
    skip: int = 0,
    admin=Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Query persistent database audit logs for admin mutations, waitlist, reports, safety, and security events."""
    limit = min(max(limit, 1), 200)
    query = db.query(AuditLog)
    if category:
        query = query.filter(AuditLog.category == category)
    if event_type:
        query = query.filter(AuditLog.event_type == event_type)
    total = query.count()
    logs = query.order_by(AuditLog.created_at.desc()).offset(skip).limit(limit).all()
    return {
        "total": total,
        "logs": [
            {
                "id": entry.id,
                "event_type": entry.event_type,
                "category": entry.category,
                "severity": entry.severity,
                "actor_type": entry.actor_type,
                "actor_id": entry.actor_id,
                "target_type": entry.target_type,
                "target_id": entry.target_id,
                "ip_address": entry.ip_address,
                "details": entry.details,
                "metadata": entry.metadata_json,
                "created_at": entry.created_at,
            }
            for entry in logs
        ],
    }


@router.get("/security/threat-summary")
def get_threat_summary(admin=Depends(require_admin)):
    """Provides real-time visibility into active IP quarantines and elevated risk hosts."""
    from security.sentinel import sentinel
    return sentinel.get_threat_summary()


class UnbanRequest(BaseModel):
    ip: str

@router.post("/security/unban")
def unban_host(req: UnbanRequest, admin=Depends(require_admin), db: Session = Depends(get_db)):
    """Allows administrators to manually lift an automated IP quarantine."""
    from security.sentinel import sentinel
    unbanned = sentinel.manual_unban(req.ip)
    admin_email = admin.get("email", "admin")
    record_audit_log(
        "ADMIN_SECURITY_UNBAN",
        "admin",
        actor_type="admin",
        actor_id=admin_email,
        target_type="ip",
        target_id=_pseudonymize_ip(req.ip),
        details=f"Admin {admin_email} unbanned host (unbanned={unbanned})",
        db=db,
    )
    return {"status": "success", "unbanned": unbanned, "ip": req.ip}


# ── Overview, Safety/Risk Logs & Feature Flags Management ────────────────────

@router.get("/overview")
def get_admin_overview(admin=Depends(require_admin), db: Session = Depends(get_db)):
    """Live system overview metrics for the Admin Operations Dashboard."""
    from core.database.models import RiskLog, SystemMaintenance, FeatureFlag
    from core.logger.terminal import CommandCenter

    total_users = db.query(func.count(User.id)).scalar() or 0
    waitlist_users = db.query(func.count(User.id)).filter(User.waitlist_status == "waitlisted").scalar() or 0
    blocked_users = db.query(func.count(User.id)).filter(User.is_active == False).scalar() or 0
    approved_users = total_users - waitlist_users
    total_sessions = db.query(func.count(DBSession.id)).scalar() or 0
    total_messages = db.query(func.count(Message.id)).scalar() or 0
    total_feedbacks = db.query(func.count(UserFeedback.id)).scalar() or 0
    avg_rating_raw = db.query(func.avg(UserFeedback.rating)).filter(UserFeedback.rating != None).scalar()
    total_risk_logs = db.query(func.count(RiskLog.id)).scalar() or 0
    crisis_sessions = db.query(func.count(DBSession.id)).filter(DBSession.is_crisis_flagged == True).scalar() or 0

    try:
        total_audit_logs = db.query(func.count(AuditLog.id)).scalar() or 0
    except Exception:
        total_audit_logs = 0

    total_flags = db.query(func.count(FeatureFlag.id)).scalar() or 0
    active_flags = db.query(func.count(FeatureFlag.id)).filter(FeatureFlag.is_active_for_all == True).scalar() or 0

    maint = db.query(SystemMaintenance).order_by(SystemMaintenance.id.desc()).first()
    maint_enabled = bool(maint and maint.is_enabled)
    fb_cfg = db.query(AppConfiguration).filter(AppConfiguration.config_key == "feedback_flow_version").first()
    feedback_mode = fb_cfg.config_value if fb_cfg else "new"

    return {
        "users": {
            "total": total_users,
            "approved": approved_users,
            "waitlisted": waitlist_users,
            "blocked": blocked_users,
        },
        "conversations": {
            "total_sessions": total_sessions,
            "total_messages": total_messages,
            "crisis_sessions": crisis_sessions,
        },
        "feedback": {
            "total": total_feedbacks,
            "average_rating": round(float(avg_rating_raw), 2) if avg_rating_raw is not None else None,
            "active_mode": feedback_mode,
        },
        "safety": {
            "risk_logs_total": total_risk_logs,
            "audit_logs_total": total_audit_logs,
        },
        "features": {
            "total_flags": total_flags,
            "active_global_flags": active_flags,
        },
        "maintenance_enabled": maint_enabled,
        "system_health": getattr(CommandCenter, "health_status", {}),
    }


@router.get("/risk-logs")
def get_admin_risk_logs(
    limit: int = 100,
    admin=Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Returns safety/crisis RiskLog events with masked user identity for clinical/safety review."""
    from core.database.models import RiskLog

    capped_limit = max(1, min(limit, 300))
    rows = (
        db.query(RiskLog, User)
        .outerjoin(User, RiskLog.user_id == User.id)
        .order_by(RiskLog.created_at.desc())
        .limit(capped_limit)
        .all()
    )
    return {
        "count": len(rows),
        "logs": [
            {
                "id": r.id,
                "session_id": r.session_id,
                "message_id": r.message_id,
                "user_id": r.user_id,
                "user_label": _pseudonymize_username(u.username, u.id) if u else f"user_{r.user_id}",
                "user_email_masked": _mask_email(u.email) if u else "",
                "trigger_phrase": r.trigger_phrase,
                "system_response": r.system_response,
                "helpline_shown": bool(r.helpline_shown),
                "created_at": r.created_at,
            }
            for r, u in rows
        ],
    }


class FeatureFlagToggleRequest(BaseModel):
    feature_name: str = Field(..., min_length=2, max_length=100)
    is_active_for_all: bool
    description: Optional[str] = Field(default=None, max_length=255)


@router.get("/feature-flags")
def get_admin_feature_flags(admin=Depends(require_admin), db: Session = Depends(get_db)):
    """Lists all feature flags and their global rollout state."""
    from core.database.models import FeatureFlag, UserFeatureAccess

    flags = db.query(FeatureFlag).order_by(FeatureFlag.feature_name.asc()).all()
    beta_counts = dict(
        db.query(UserFeatureAccess.feature_name, func.count(UserFeatureAccess.id))
        .group_by(UserFeatureAccess.feature_name)
        .all()
    )
    return {
        "flags": [
            {
                "id": f.id,
                "feature_name": f.feature_name,
                "description": getattr(f, "description", None) or "",
                "is_active_for_all": bool(f.is_active_for_all),
                "beta_user_count": int(beta_counts.get(f.feature_name, 0)),
            }
            for f in flags
        ]
    }


@router.post("/feature-flags")
def upsert_admin_feature_flag(
    req: FeatureFlagToggleRequest,
    admin=Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Creates or toggles a global feature flag with persistent audit logging."""
    from core.database.models import FeatureFlag

    name = req.feature_name.strip().lower().replace(" ", "_")
    flag = db.query(FeatureFlag).filter(FeatureFlag.feature_name == name).first()
    if not flag:
        kwargs = {"feature_name": name, "is_active_for_all": req.is_active_for_all}
        if hasattr(FeatureFlag, "description") and req.description is not None:
            kwargs["description"] = req.description.strip()
        flag = FeatureFlag(**kwargs)
        db.add(flag)
    else:
        flag.is_active_for_all = req.is_active_for_all
        if hasattr(FeatureFlag, "description") and req.description is not None:
            flag.description = req.description.strip()
    db.commit()
    db.refresh(flag)

    admin_email = admin.get("email", "admin")
    record_audit_log(
        "ADMIN_FEATURE_FLAG_UPDATE",
        "admin",
        actor_type="admin",
        actor_id=admin_email,
        target_type="feature_flag",
        target_id=name,
        details=f"Admin {admin_email} set feature flag '{name}' is_active_for_all={req.is_active_for_all}",
        metadata_json={"feature_name": name, "is_active_for_all": req.is_active_for_all},
        db=db,
    )
    return {
        "status": "success",
        "flag": {
            "id": flag.id,
            "feature_name": flag.feature_name,
            "description": getattr(flag, "description", None) or "",
            "is_active_for_all": bool(flag.is_active_for_all),
        },
    }
