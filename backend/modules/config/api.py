import threading
import time
from typing import Dict, Optional
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session
from core.database.models import get_db, AppConfiguration

router = APIRouter(prefix="/api/config", tags=["config"])

_FEEDBACK_MODE_CACHE_TTL_SECONDS = 20.0
_feedback_mode_cache_lock = threading.Lock()
_feedback_mode_cache_value: Optional[Dict[str, str]] = None
_feedback_mode_cache_ts: float = 0.0
_feedback_mode_cache_gen: int = 0


def invalidate_feedback_mode_cache() -> None:
    global _feedback_mode_cache_value, _feedback_mode_cache_ts, _feedback_mode_cache_gen
    with _feedback_mode_cache_lock:
        _feedback_mode_cache_value = None
        _feedback_mode_cache_ts = 0.0
        _feedback_mode_cache_gen += 1


@router.get("/feedback_mode")
def get_feedback_mode(db: Session = Depends(get_db)):
    global _feedback_mode_cache_value, _feedback_mode_cache_ts
    with _feedback_mode_cache_lock:
        if (
            _feedback_mode_cache_value is not None
            and (time.monotonic() - _feedback_mode_cache_ts) < _FEEDBACK_MODE_CACHE_TTL_SECONDS
        ):
            return dict(_feedback_mode_cache_value)
        gen_before = _feedback_mode_cache_gen

    config = db.query(AppConfiguration).filter(AppConfiguration.config_key == "feedback_flow_version").first()
    mode = config.config_value if config else "new"
    result = {"feedback_mode": mode, "mode": mode}

    with _feedback_mode_cache_lock:
        if _feedback_mode_cache_gen == gen_before:
            _feedback_mode_cache_value = dict(result)
            _feedback_mode_cache_ts = time.monotonic()

    return result



