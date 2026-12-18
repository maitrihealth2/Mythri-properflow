import time
import logging
import json
import uuid
import re
import hashlib
from typing import Callable
from fastapi import Request
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import Response

import os
from logging.handlers import RotatingFileHandler
from core.middleware.security import _get_real_ip

# Configure structured audit logger
audit_logger = logging.getLogger("audit")
audit_logger.setLevel(logging.INFO)

_log_path = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "audit.log")
file_handler = RotatingFileHandler(_log_path, maxBytes=10 * 1024 * 1024, backupCount=5, encoding="utf-8")
file_handler.setFormatter(logging.Formatter("%(message)s"))
if not audit_logger.handlers:
    audit_logger.addHandler(file_handler)
audit_logger.propagate = False

# Sensitive query fields to redact from request URLs
PII_FIELDS = [
    r"password", r"idToken", r"access_token", r"ticket", r"refresh_token",
    r"token", r"key", r"apiKey", r"api_key", r"secret", r"authorization",
    r"code", r"admin_key", r"credential", r"session_token"
]
REDACT_STRING = "***REDACTED***"

_IP_SALT = os.getenv("SECRET_KEY", "mythri_audit_salt")[:16].encode("utf-8")

def _pseudonymize_ip(ip: str) -> str:
    """
    P1-33: Pseudonymize client IP using salted SHA-256 truncation.
    Preserves audit correlation while protecting individual user identity.
    """
    if not ip or ip in ("127.0.0.1", "::1", "localhost", "unknown"):
        return ip
    return hashlib.sha256(_IP_SALT + ip.encode("utf-8")).hexdigest()[:16]

def _extract_actor_from_request(request: Request) -> tuple[int | None, str, str | None]:
    """
    Correlates HTTP requests to a specific user_id or admin actor.
    Checks request.state populated by auth dependencies first, then safely inspects
    Bearer/cookie JWTs without throwing on missing or malformed tokens.
    """
    state_actor_type = getattr(request.state, "actor_type", None)
    state_user_id = getattr(request.state, "user_id", None)
    state_actor_id = getattr(request.state, "actor_id", None)
    if state_actor_type:
        return state_user_id, state_actor_type, state_actor_id

    raw_token = None
    auth_header = request.headers.get("authorization")
    if auth_header and auth_header.lower().startswith("bearer "):
        raw_token = auth_header.split(" ", 1)[1].strip()
    if not raw_token:
        raw_token = request.cookies.get("mb_token")

    if raw_token:
        try:
            import jwt
            from modules.authentication.service import SECRET_KEY, ALGORITHM, ISSUER, AUDIENCE
            payload = jwt.decode(
                raw_token,
                SECRET_KEY,
                algorithms=[ALGORITHM],
                issuer=ISSUER,
                audience=AUDIENCE,
            )
            token_type = payload.get("type")
            if token_type == "admin_access" or payload.get("role") == "admin":
                return None, "admin", payload.get("email") or "admin"
            if token_type == "access" and payload.get("user_id") is not None:
                uid = payload.get("user_id")
                return uid, "user", str(uid)
        except Exception:
            pass

    refresh_cookie = request.cookies.get("refresh_token")
    if refresh_cookie:
        try:
            from modules.authentication.service import decode_token
            payload = decode_token(refresh_cookie, expected_type="refresh")
            if payload and payload.get("user_id") is not None:
                uid = payload.get("user_id")
                return uid, "user", str(uid)
        except Exception:
            pass

    return None, "anonymous", None


class AuditLoggerMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next: Callable):
        start_time = time.time()
        trace_id = str(uuid.uuid4())
        raw_ip = _get_real_ip(request)
        masked_ip = _pseudonymize_ip(raw_ip)
        
        # We cannot easily log the body in Starlette middleware without consuming the stream,
        # so we log method, path, pseudonymized IP, and correlated user/admin actor.
        
        response: Response = None
        error_msg = None
        try:
            response = await call_next(request)
        except Exception as e:
            error_msg = f"{type(e).__name__}"
            raise e
        finally:
            process_time = time.time() - start_time
            status_code = response.status_code if response else 500
            user_id, actor_type, actor_id = _extract_actor_from_request(request)
            
            # Redact path query parameters if needed (e.g. ?token=...)
            safe_url = str(request.url)
            for field in PII_FIELDS:
                safe_url = re.sub(rf"([?&]{field})=([^&]*)", rf"\1={REDACT_STRING}", safe_url, flags=re.IGNORECASE)
                
            log_data = {
                "trace_id": trace_id,
                "timestamp": time.time(),
                "method": request.method,
                "url": safe_url,
                "client_ip": masked_ip,
                "user_id": user_id,
                "actor_type": actor_type,
                "actor_id": actor_id,
                "status_code": status_code,
                "process_time_ms": round(process_time * 1000, 2),
            }
            if error_msg:
                log_data["error"] = error_msg
                
            audit_logger.info(json.dumps(log_data))
            
            if response:
                response.headers["X-Trace-Id"] = trace_id
                
        return response
