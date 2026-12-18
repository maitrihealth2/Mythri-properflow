import threading
import time
from datetime import datetime, timezone
from typing import Any, Dict, Optional
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from core.database.models import get_db
from modules.admin.api import require_admin
from modules.maintenance.service import (
    get_maintenance_status,
    set_maintenance_mode,
    disable_maintenance_mode
)

router = APIRouter(tags=["maintenance"])

_MAINTENANCE_CACHE_TTL_SECONDS = 20.0
_maintenance_cache_lock = threading.Lock()
_maintenance_cache_value: Optional[Dict[str, Any]] = None
_maintenance_cache_ts: float = 0.0
_maintenance_cache_gen: int = 0


def _invalidate_maintenance_cache() -> None:
    global _maintenance_cache_value, _maintenance_cache_ts, _maintenance_cache_gen
    with _maintenance_cache_lock:
        _maintenance_cache_value = None
        _maintenance_cache_ts = 0.0
        _maintenance_cache_gen += 1


def _get_cached_maintenance_status() -> Optional[Dict[str, Any]]:
    global _maintenance_cache_value, _maintenance_cache_ts, _maintenance_cache_gen
    with _maintenance_cache_lock:
        if (
            _maintenance_cache_value is None
            or (time.monotonic() - _maintenance_cache_ts) >= _MAINTENANCE_CACHE_TTL_SECONDS
        ):
            return None
        cached = dict(_maintenance_cache_value)

    now = datetime.now(timezone.utc)
    if cached.get("enabled") and cached.get("ends_at"):
        ends_at = datetime.fromisoformat(cached["ends_at"])
        if ends_at.tzinfo is None:
            ends_at = ends_at.replace(tzinfo=timezone.utc)
        if now >= ends_at:
            # Expired: invalidate so the DB handler can persist the auto-disable.
            _invalidate_maintenance_cache()
            return None
        cached["remaining_seconds"] = max(0, int((ends_at - now).total_seconds()))

    cached["server_time"] = now.isoformat()
    return cached


class SetMaintenanceRequest(BaseModel):
    enabled: bool = True
    duration_minutes: Optional[int] = Field(None, ge=1, le=43200) # up to 30 days
    ends_at: Optional[str] = None
    message: Optional[str] = None

# Public endpoint for system status check
@router.get("/api/system/maintenance")
def check_maintenance(db: Session = Depends(get_db)):
    cached = _get_cached_maintenance_status()
    if cached is not None:
        return cached

    with _maintenance_cache_lock:
        gen_before = _maintenance_cache_gen

    status = get_maintenance_status(db)

    with _maintenance_cache_lock:
        if _maintenance_cache_gen == gen_before:
            global _maintenance_cache_value, _maintenance_cache_ts
            _maintenance_cache_value = dict(status)
            _maintenance_cache_ts = time.monotonic()

    return status

# Admin endpoints
@router.get("/api/admin/maintenance")
def admin_get_maintenance(admin=Depends(require_admin), db: Session = Depends(get_db)):
    return get_maintenance_status(db)

@router.post("/api/admin/maintenance/set")
def admin_set_maintenance(
    req: SetMaintenanceRequest,
    admin=Depends(require_admin),
    db: Session = Depends(get_db)
):
    from core.database.models import record_audit_log
    admin_email = admin.get("email", "admin")
    result = set_maintenance_mode(
        db=db,
        enabled=req.enabled,
        duration_minutes=req.duration_minutes,
        ends_at_iso=req.ends_at,
        message=req.message,
        updated_by=admin_email
    )
    _invalidate_maintenance_cache()
    record_audit_log(
        "ADMIN_MAINTENANCE_SET",
        "admin",
        actor_type="admin",
        actor_id=admin_email,
        target_type="config",
        target_id="system_maintenance",
        details=f"Admin {admin_email} set maintenance enabled={req.enabled}",
        metadata_json={"enabled": req.enabled, "duration_minutes": req.duration_minutes},
        db=db,
    )
    return result

@router.post("/api/admin/maintenance/disable")
def admin_disable_maintenance(admin=Depends(require_admin), db: Session = Depends(get_db)):
    from core.database.models import record_audit_log
    admin_email = admin.get("email", "admin")
    result = disable_maintenance_mode(db=db, updated_by=admin_email)
    _invalidate_maintenance_cache()
    record_audit_log(
        "ADMIN_MAINTENANCE_DISABLE",
        "admin",
        actor_type="admin",
        actor_id=admin_email,
        target_type="config",
        target_id="system_maintenance",
        details=f"Admin {admin_email} disabled maintenance mode",
        db=db,
    )
    return result
