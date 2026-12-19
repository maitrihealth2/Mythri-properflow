import asyncio
import uuid
import time
from fastapi import APIRouter, Depends, HTTPException, Response, Request as FastAPIRequest
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy.orm import Session
from sqlalchemy import func
from pydantic import BaseModel, Field, EmailStr

from core.database.models import get_db, SessionLocal, User, UserOnboarding, UserProfile
from modules.authentication.service import (
    hash_password, verify_password,
    create_access_token, create_refresh_token,
    decode_token, store_refresh_token,
    verify_and_rotate_refresh_token, revoke_refresh_token_by_jti
)

router = APIRouter(prefix="/api/auth", tags=["auth"])
bearer = HTTPBearer()

class RegisterRequest(BaseModel):
    username: str = Field(..., min_length=3, max_length=50)
    email: EmailStr
    password: str = Field(..., min_length=8, max_length=128)
    preferred_language: str = Field(default="en-IN", max_length=10)

class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(..., max_length=128)

class GoogleLoginRequest(BaseModel):
    idToken: str

class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    username: str
    needs_onboarding: bool = False
    waitlist_status: str = "approved"
    waitlist_number: int | None = None

def check_needs_onboarding(db: Session, user_id: int) -> bool:
    onboarding = db.query(UserOnboarding).filter(UserOnboarding.user_id == user_id).first()
    if not onboarding:
        print(f"[ONBOARDING] User {user_id}: No UserOnboarding record found -> needs_onboarding=True")
        return True
    needs = not onboarding.is_completed
    print(f"[ONBOARDING] User {user_id}: onboarding.is_completed={onboarding.is_completed} -> needs_onboarding={needs}")
    return needs

_AUTH_CACHE_TTL_SECONDS = 30.0
_AUTH_USER_CACHE: dict[int, tuple[float, User]] = {}


def invalidate_auth_user_cache(user_id: int | None = None) -> None:
    if user_id is None:
        _AUTH_USER_CACHE.clear()
    else:
        for k in [k for k in _AUTH_USER_CACHE if (k[1] if isinstance(k, tuple) else k) == user_id]:
            _AUTH_USER_CACHE.pop(k, None)


def get_current_user(
    request: FastAPIRequest,
    credentials: HTTPAuthorizationCredentials = Depends(bearer),
    db: Session = Depends(get_db)
) -> User:
    import time
    payload = decode_token(credentials.credentials, expected_type="access")
    if not payload:
        raise HTTPException(status_code=401, detail="Invalid or expired token")
    user_id = payload.get("user_id")
    cache_key = (id(db.get_bind()), user_id, payload.get("sub"))
    now = time.monotonic()
    cached = _AUTH_USER_CACHE.get(cache_key) if user_id is not None else None
    if cached and cached[0] > now:
        user = cached[1]
    else:
        user = db.query(User).filter(User.id == user_id).first()
        if not user:
            raise HTTPException(status_code=401, detail="User not found")
        # Eagerly materialize scalar columns before detaching for short-TTL cache
        _ = (user.id, user.username, user.email, user.is_active, user.waitlist_status, user.preferred_language, user.waitlist_number)
        db.expunge(user)
        _AUTH_USER_CACHE[cache_key] = (now + _AUTH_CACHE_TTL_SECONDS, user)
    if not user.is_active:
        raise HTTPException(status_code=403, detail="You are not allowed to access right now")
    request.state.user_id = user.id
    request.state.actor_type = "user"
    request.state.actor_id = str(user.id)
    return user

def get_approved_user(
    current_user: User = Depends(get_current_user)
) -> User:
    status = (current_user.waitlist_status or "approved").lower()
    if status == "waitlisted":
        raise HTTPException(
            status_code=403,
            detail="Your account is currently on the waiting list. Please wait for administrator approval."
        )
    return current_user

def set_refresh_cookie(response: Response, refresh_token: str):
    import os
    is_prod = os.getenv("ENVIRONMENT", "").lower() in ("production", "prod")

    # In production the frontend and backend are on different domains.
    # SameSite=Lax blocks cookies on cross-origin POST (like /api/auth/refresh)
    # → must use SameSite=None + Secure=True so the browser sends the cookie.
    # In local dev (no ENVIRONMENT var set) keep SameSite=Lax + Secure=False
    # so cookies work over plain http://localhost.
    samesite_env = os.getenv("COOKIE_SAMESITE", "").lower()
    if samesite_env in ("strict", "lax", "none"):
        samesite = samesite_env
    elif is_prod:
        samesite = "none"   # required for cross-domain cookie delivery
    else:
        samesite = "lax"

    is_secure = is_prod or samesite == "none"

    response.set_cookie(
        key="refresh_token",
        value=refresh_token,
        httponly=True,
        secure=is_secure,
        samesite=samesite,
        max_age=7 * 24 * 60 * 60,
        path="/"
    )


@router.post("/register", response_model=TokenResponse)
async def register(req: RegisterRequest, response: Response):
    import os
    from providers.firebase.firebase_rest import firebase_client
    from core.logger.terminal import CommandCenter

    email_norm = req.email.strip().lower()
    username_clean = req.username.strip()
    if len(username_clean) < 3:
        raise HTTPException(status_code=400, detail="Username must be at least 3 characters.")

    def _check_existing():
        with SessionLocal() as db:
            if db.query(User).filter(func.lower(User.email) == email_norm).first():
                raise HTTPException(status_code=400, detail="Email already registered")
            if db.query(User).filter(User.username == username_clean).first():
                raise HTTPException(status_code=400, detail="Username already taken")

    await asyncio.to_thread(_check_existing)

    # Register in Firebase without holding a DB pool connection open
    await firebase_client.register(email_norm, req.password)

    default_wl = os.getenv("DEFAULT_WAITLIST_STATUS", "waitlisted").strip().lower()
    if default_wl not in ("approved", "waitlisted"):
        default_wl = "waitlisted"

    def _create_user_db():
        with SessionLocal() as db:
            try:
                highest_number = db.query(func.coalesce(func.max(User.waitlist_number), 0)).scalar() or 0
                next_waitlist_number = highest_number + 1

                user = User(
                    username=username_clean,
                    email=email_norm,
                    hashed_password="firebase_managed",
                    preferred_language=req.preferred_language,
                    is_active=True,
                    waitlist_status=default_wl,
                    waitlist_number=next_waitlist_number,
                )
                db.add(user)
                db.flush()

                db.add(UserProfile(
                    user_id=user.id,
                    preferred_name=username_clean,
                    full_name=username_clean,
                ))
                db.add(UserOnboarding(
                    user_id=user.id,
                    preferred_name=username_clean,
                    language=req.preferred_language,
                    is_completed=True,
                    conversation_style="auto_adaptive",
                ))
                db.commit()
                db.refresh(user)

                token = create_access_token({"user_id": user.id, "username": user.username})
                refresh_str, refresh_jti, refresh_family = create_refresh_token({"user_id": user.id, "username": user.username})
                store_refresh_token(db, user.id, refresh_jti, refresh_family)
                return token, refresh_str, user.username, user.waitlist_status, user.waitlist_number
            except HTTPException:
                db.rollback()
                raise
            except Exception as e:
                db.rollback()
                CommandCenter.log_error(f"Registration DB error for {email_norm}: {e}")
                raise HTTPException(status_code=500, detail="Registration failed while saving your account. Please try again.")

    token, refresh_str, username, waitlist_status, waitlist_number = await asyncio.to_thread(_create_user_db)
    set_refresh_cookie(response, refresh_str)

    return TokenResponse(
        access_token=token,
        username=username,
        needs_onboarding=False,
        waitlist_status=waitlist_status or default_wl,
        waitlist_number=waitlist_number,
    )

@router.post("/login", response_model=TokenResponse)
async def login(request: FastAPIRequest, req: LoginRequest, response: Response):
    from providers.firebase.firebase_rest import firebase_client
    from security.sentinel import sentinel
    from core.middleware.security import _get_real_ip
    client_ip = _get_real_ip(request)

    try:
        await firebase_client.login(req.email, req.password)
    except Exception as e:
        sentinel.record_event(client_ip, "LOGIN_FAILED", req.email)
        raise e

    def _complete_login_db():
        with SessionLocal() as db:
            row = (
                db.query(
                    User.id,
                    User.username,
                    User.is_active,
                    User.waitlist_status,
                    User.waitlist_number,
                    UserOnboarding.is_completed,
                )
                .outerjoin(UserOnboarding, UserOnboarding.user_id == User.id)
                .filter(User.email == req.email)
                .first()
            )
            if not row:
                return None

            user_id, username, is_active, waitlist_status, waitlist_number, onboarding_completed = row
            if not is_active:
                raise HTTPException(status_code=403, detail="You are not allowed to access right now")

            token = create_access_token({"user_id": user_id, "username": username})
            refresh_str, refresh_jti, refresh_family = create_refresh_token({"user_id": user_id, "username": username})
            store_refresh_token(db, user_id, refresh_jti, refresh_family)
            needs_onboarding = True if onboarding_completed is None else (not onboarding_completed)
            return token, refresh_str, username, needs_onboarding, waitlist_status, waitlist_number

    result = await asyncio.to_thread(_complete_login_db)
    if result is None:
        sentinel.record_event(client_ip, "LOGIN_FAILED", req.email)
        raise HTTPException(status_code=401, detail="Invalid email or password")

    token, refresh_str, username, needs_onboarding, waitlist_status, waitlist_number = result
    set_refresh_cookie(response, refresh_str)

    return TokenResponse(
        access_token=token,
        username=username,
        needs_onboarding=needs_onboarding,
        waitlist_status=waitlist_status or "approved",
        waitlist_number=waitlist_number
    )


_GOOGLE_HTTP_CLIENT = None


def _get_google_http_client():
    global _GOOGLE_HTTP_CLIENT
    if _GOOGLE_HTTP_CLIENT is None:
        import httpx
        _GOOGLE_HTTP_CLIENT = httpx.AsyncClient(timeout=15.0)
    return _GOOGLE_HTTP_CLIENT


@router.post("/google", response_model=TokenResponse)
async def google_login(req: GoogleLoginRequest, response: Response):
    from providers.firebase.firebase_rest import FIREBASE_API_KEY
    import httpx

    url = f"https://identitytoolkit.googleapis.com/v1/accounts:lookup?key={FIREBASE_API_KEY}"
    payload = {"idToken": req.idToken}

    client = _get_google_http_client()
    try:
        resp = await client.post(url, json=payload)
    except httpx.RequestError:
        raise HTTPException(status_code=503, detail="Authentication service temporarily unavailable. Please try again.")
    data = resp.json()

    if not resp.is_success or "users" not in data or len(data["users"]) == 0:
        raise HTTPException(status_code=401, detail="Invalid Google token")

    google_user = data["users"][0]
    email = (google_user.get("email") or "").strip().lower()
    display_name = (google_user.get("displayName") or "User").strip()

    if not email:
        raise HTTPException(status_code=400, detail="Google account has no email")

    def _sanitize_google_username(raw_name: str, fallback_email: str) -> str:
        import re as _re
        cleaned = _re.sub(r"[^a-z0-9_]", "", raw_name.replace(" ", "_").lower())
        if len(cleaned) < 3:
            cleaned = _re.sub(r"[^a-z0-9_]", "", fallback_email.split("@")[0].lower())
        if len(cleaned) < 3:
            cleaned = "user"
        return cleaned[:42]

    def _complete_google_db():
        import os
        from core.logger.terminal import CommandCenter
        default_wl = os.getenv("DEFAULT_WAITLIST_STATUS", "waitlisted").strip().lower()
        if default_wl not in ("approved", "waitlisted"):
            default_wl = "waitlisted"
        with SessionLocal() as db:
            try:
                user = db.query(User).filter(func.lower(User.email) == email).first()

                if user and not user.is_active:
                    raise HTTPException(status_code=403, detail="You are not allowed to access right now")

                if not user:
                    base_username = _sanitize_google_username(display_name, email)
                    username = base_username
                    counter = 1
                    while db.query(User).filter(User.username == username).first():
                        suffix = str(counter)
                        username = f"{base_username[:50 - len(suffix)]}{suffix}"
                        counter += 1

                    highest_number = db.query(func.coalesce(func.max(User.waitlist_number), 0)).scalar() or 0
                    next_waitlist_number = highest_number + 1

                    user = User(
                        username=username,
                        email=email,
                        hashed_password="firebase_google_managed",
                        preferred_language="en-IN",
                        is_active=True,
                        waitlist_status=default_wl,
                        waitlist_number=next_waitlist_number,
                    )
                    db.add(user)
                    db.flush()

                    safe_pref_name = (display_name[:50] if display_name else username)
                    db.add(UserProfile(
                        user_id=user.id,
                        preferred_name=safe_pref_name,
                        full_name=(display_name[:100] if display_name else username),
                    ))
                    db.add(UserOnboarding(
                        user_id=user.id,
                        preferred_name=safe_pref_name,
                        language="en-IN",
                        is_completed=True,
                        conversation_style="auto_adaptive",
                    ))
                    db.commit()
                    db.refresh(user)
                    needs_onboarding = False
                else:
                    onboarding_completed = (
                        db.query(UserOnboarding.is_completed)
                        .filter(UserOnboarding.user_id == user.id)
                        .scalar()
                    )
                    needs_onboarding = True if onboarding_completed is None else (not onboarding_completed)

                token = create_access_token({"user_id": user.id, "username": user.username})
                refresh_str, refresh_jti, refresh_family = create_refresh_token({"user_id": user.id, "username": user.username})
                store_refresh_token(db, user.id, refresh_jti, refresh_family)
                return token, refresh_str, user.username, needs_onboarding, user.waitlist_status, user.waitlist_number
            except HTTPException:
                db.rollback()
                raise
            except Exception as e:
                db.rollback()
                CommandCenter.log_error(f"Google login DB error for {email}: {e}")
                raise HTTPException(status_code=500, detail="Google sign-in failed while saving your account. Please try again.")

    token, refresh_str, username, needs_onboarding, waitlist_status, waitlist_number = await asyncio.to_thread(_complete_google_db)
    set_refresh_cookie(response, refresh_str)

    return TokenResponse(
        access_token=token,
        username=username,
        needs_onboarding=needs_onboarding,
        waitlist_status=waitlist_status or "approved",
        waitlist_number=waitlist_number
    )

@router.post("/refresh", response_model=TokenResponse)
def refresh_access_token(request: FastAPIRequest, response: Response, db: Session = Depends(get_db)):
    """
    CRIT-02: Refresh token rotation.
    - Validates the incoming JTI against the DB store
    - Detects reuse (stolen token) and revokes the entire family
    - Issues a new access + refresh token pair
    - Old refresh JTI is marked 'rotated' (consumed)
    """
    refresh_token = request.cookies.get("refresh_token")
    if not refresh_token:
        raise HTTPException(status_code=401, detail="Refresh token missing")

    payload, family = verify_and_rotate_refresh_token(db, refresh_token)
    if not payload or not family:
        from security.sentinel import sentinel
        from core.middleware.security import _get_real_ip
        sentinel.record_event(_get_real_ip(request), "TOKEN_REUSE_DETECTED", "Refresh token invalid/replayed")
        # Clear the cookie on any failure — forces re-login
        response.delete_cookie("refresh_token")
        raise HTTPException(status_code=401, detail="Invalid or expired refresh token. Please log in again.")

    user = db.query(User).filter(User.id == payload.get("user_id")).first()
    if not user or not user.is_active:
        response.delete_cookie("refresh_token")
        raise HTTPException(status_code=401, detail="Session invalid. Please log in again.")

    # Issue new token pair
    new_access = create_access_token({"user_id": user.id, "username": user.username})
    new_refresh_str, new_jti, _ = create_refresh_token(
        {"user_id": user.id, "username": user.username},
        family=family  # keep same family chain
    )
    store_refresh_token(db, user.id, new_jti, family)
    set_refresh_cookie(response, new_refresh_str)

    return TokenResponse(
        access_token=new_access,
        username=user.username,
        waitlist_status=user.waitlist_status or "approved",
        waitlist_number=user.waitlist_number
    )

@router.post("/logout")
def logout(request: FastAPIRequest, response: Response, db: Session = Depends(get_db)):
    """
    MED-08: Server-side token revocation on logout.
    Decodes the refresh token cookie and revokes its JTI in the DB,
    so stolen refresh tokens cannot be replayed after the user logs out.
    """
    refresh_token = request.cookies.get("refresh_token")
    if refresh_token:
        payload = decode_token(refresh_token, expected_type="refresh")
        if payload and payload.get("jti"):
            revoke_refresh_token_by_jti(db, payload["jti"], reason="logout")
    response.delete_cookie("refresh_token")
    return {"status": "success", "message": "Logged out successfully"}


# ---------------------------------------------------------------------------
# WebSocket Ticket (CRIT-04 — replaces token-in-URL)
# ---------------------------------------------------------------------------
import time
from typing import Dict

# Process-local ticket store: {ticket_uuid: (user_id, expires_at)}
# Phase 4 will migrate this to Redis for multi-worker support
_WS_TICKETS: Dict[str, tuple[int, float]] = {}
WS_TICKET_TTL = 30  # seconds — short-lived, single-use

def _prune_ws_tickets(now: float) -> None:
    """CWE-770: Bound ticket memory usage."""
    if len(_WS_TICKETS) > 1000:
        expired = [k for k, (_, exp) in _WS_TICKETS.items() if now > exp]
        for k in expired:
            _WS_TICKETS.pop(k, None)
        if len(_WS_TICKETS) > 1000:
            for k in list(_WS_TICKETS.keys())[:200]:
                _WS_TICKETS.pop(k, None)

@router.post("/ws-ticket")
def issue_ws_ticket(current_user: User = Depends(get_current_user)):
    """
    CRIT-04: Issues a short-lived (30s), single-use WebSocket ticket.
    The client exchanges this ticket for a WebSocket connection instead
    of passing the JWT in a URL query string.
    """
    if (current_user.waitlist_status or "approved").lower() == "waitlisted":
        raise HTTPException(
            status_code=403,
            detail="Your account is currently on the waiting list. Please wait for administrator approval."
        )

    now = time.time()
    _prune_ws_tickets(now)

    ticket = str(uuid.uuid4())
    _WS_TICKETS[ticket] = (current_user.id, now + WS_TICKET_TTL)
    return {"ticket": ticket, "expires_in": WS_TICKET_TTL}


def consume_ws_ticket(ticket: str) -> int | None:
    """
    Validates and consumes (single-use) a WebSocket ticket.
    Returns user_id on success, None on failure.
    Called by the WebSocket endpoint.
    """
    import uuid as _uuid
    try:
        _uuid.UUID(ticket)  # validate format
    except ValueError:
        return None

    entry = _WS_TICKETS.pop(ticket, None)  # atomic pop = single-use
    if not entry:
        return None
    user_id, expires_at = entry
    if time.time() > expires_at:
        return None
    return user_id


@router.get("/me")
def get_me(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    profile = db.query(UserProfile).filter(UserProfile.user_id == current_user.id).first()
    onboarding = db.query(UserOnboarding).filter(UserOnboarding.user_id == current_user.id).first()
    preferred_name = (profile.preferred_name if profile and profile.preferred_name else None) or (onboarding.preferred_name if onboarding and onboarding.preferred_name else None) or current_user.username

    return {
        "id": current_user.id, 
        "username": current_user.username, 
        "preferred_name": preferred_name,
        "email": current_user.email, 
        "preferred_language": current_user.preferred_language,
        "is_active": current_user.is_active,
        "waitlist_status": current_user.waitlist_status or "approved",
        "waitlist_number": current_user.waitlist_number
    }

class ForgotPasswordRequest(BaseModel):
    email: EmailStr

@router.post("/forgot-password")
async def forgot_password(req: ForgotPasswordRequest, db: Session = Depends(get_db)):
    from providers.firebase.firebase_rest import firebase_client
    # Verify user exists in local DB or silently succeed for privacy
    user = db.query(User).filter(User.email == req.email).first()
    if user:
        try:
            await firebase_client.send_password_reset(req.email)
        except Exception as e:
            print(f"[AUTH] Firebase password reset notice: {e}")
            
    return {
        "status": "success",
        "message": "If this email is registered with us, a password reset link has been sent to your inbox."
    }

class CompleteWaitlistRequest(BaseModel):
    intentions: str | None = None
    vibe: str | None = None
    cadence: str | None = None
    agreed_privacy: bool = True
    affirmation: str | None = None

@router.post("/waitlist/complete")
def complete_waitlist(
    request: FastAPIRequest,
    req: CompleteWaitlistRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    from core.database.models import record_audit_log
    from core.middleware.audit import _pseudonymize_ip
    from core.middleware.security import _get_real_ip

    db_user = db.query(User).filter(User.id == current_user.id).first() or db.merge(current_user)
    db_user.waitlist_status = "approved"
    db.commit()
    db.refresh(db_user)
    invalidate_auth_user_cache(current_user.id)
    record_audit_log(
        "WAITLIST_COMPLETE",
        "waitlist",
        actor_type="user",
        actor_id=str(current_user.id),
        target_type="user",
        target_id=str(current_user.id),
        ip_address=_pseudonymize_ip(_get_real_ip(request)),
        details=f"User {current_user.email} (ID: {current_user.id}) completed waitlist onboarding",
        metadata_json={"agreed_privacy": req.agreed_privacy, "vibe": req.vibe, "cadence": req.cadence},
        db=db,
    )
    try:
        from core.logger.terminal import CommandCenter
        CommandCenter.log_db("WAITLIST", f"User {current_user.email} (ID: {current_user.id}) completed 5 steps & entered sanctuary")
    except Exception:
        pass
    return {
        "status": "approved",
        "message": "All 5 steps completed! Welcome to Mythri Sanctuary.",
        "waitlist_status": current_user.waitlist_status
    }

class ReportIssueRequest(BaseModel):
    issue_type: str
    description: str
    contact_email: str | None = None

@router.post("/report-issue")
def report_issue(
    request: FastAPIRequest,
    req: ReportIssueRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    from core.database.models import record_audit_log
    from core.middleware.audit import _pseudonymize_ip
    from core.middleware.security import _get_real_ip

    record_audit_log(
        "ISSUE_REPORT",
        "report",
        actor_type="user",
        actor_id=str(current_user.id),
        target_type="issue",
        ip_address=_pseudonymize_ip(_get_real_ip(request)),
        details=f"User {current_user.email} reported [{req.issue_type}]: {req.description}",
        metadata_json={"issue_type": req.issue_type, "has_contact_email": bool(req.contact_email)},
        db=db,
    )
    try:
        from core.logger.terminal import CommandCenter
        CommandCenter.log_db("REPORT", f"User {current_user.email} reported [{req.issue_type}]: {req.description}")
    except Exception:
        pass
    return {
        "status": "success",
        "message": "Report submitted successfully. Thank you for your feedback!"
    }




class LandingWaitlistRegisterRequest(BaseModel):
    name: str
    email: EmailStr
    terms_read_completed: bool = True
    privacy_read_completed: bool = True
    terms_acknowledged: bool = True
    privacy_acknowledged: bool = True
    consent_timestamp: str
    ticket_number: int | None = None

@router.post("/waitlist/register")
def register_landing_waitlist(
    request: FastAPIRequest,
    req: LandingWaitlistRegisterRequest,
    db: Session = Depends(get_db)
):
    from core.database.models import record_audit_log
    from core.middleware.audit import _pseudonymize_ip
    from core.middleware.security import _get_real_ip

    try:
        from core.logger.terminal import CommandCenter
        CommandCenter.log_db(
            "WAITLIST",
            f"Landing registration: {req.name} ({req.email}), Ticket #{req.ticket_number}, Terms/NDA: {req.terms_acknowledged}, Privacy: {req.privacy_acknowledged} at {req.consent_timestamp}"
        )
    except Exception:
        pass

    existing = db.query(User).filter(User.email == req.email.lower()).first()
    if existing:
        if not existing.waitlist_number and req.ticket_number:
            existing.waitlist_number = req.ticket_number
            db.commit()

    record_audit_log(
        "WAITLIST_REGISTER",
        "waitlist",
        actor_type="user" if existing else "anonymous",
        actor_id=str(existing.id) if existing else req.email.lower(),
        target_type="waitlist",
        target_id=str((existing.waitlist_number if existing else None) or req.ticket_number or 42),
        ip_address=_pseudonymize_ip(_get_real_ip(request)),
        details=f"Landing waitlist registration: {req.name} ({req.email}), Ticket #{req.ticket_number}",
        metadata_json={
            "terms_acknowledged": req.terms_acknowledged,
            "privacy_acknowledged": req.privacy_acknowledged,
            "consent_timestamp": req.consent_timestamp,
        },
        db=db,
    )

    if existing:
        return {
            "status": "success",
            "message": "Welcome back! Your waitlist reservation has been updated.",
            "ticket_number": existing.waitlist_number or req.ticket_number or 42
        }

    return {
        "status": "success",
        "message": "Waitlist reservation secured with full legal consent verified.",
        "ticket_number": req.ticket_number or 42
    }
