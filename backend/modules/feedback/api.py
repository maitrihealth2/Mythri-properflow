from typing import Optional, Dict
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session

from core.database.models import get_db, User, UserFeedback, Session as DBSession
from modules.authentication.api import get_current_user

router = APIRouter(prefix="/api/feedback", tags=["feedback"])


class FeedbackRequest(BaseModel):
    content: Optional[str] = Field(default="", max_length=5000)
    rating: Optional[int] = Field(default=None, ge=1, le=5)
    ratings: Optional[Dict[str, int]] = Field(default=None)
    session_id: Optional[int] = None
    feedback_type: Optional[str] = Field(default="general", max_length=50)

    @field_validator("ratings")
    @classmethod
    def validate_ratings(cls, v: Optional[Dict[str, int]]) -> Optional[Dict[str, int]]:
        if v is None:
            return None
        if len(v) > 20:
            raise ValueError("Too many rating fields (maximum 20).")
        for k, score in v.items():
            if not k or len(str(k)) > 64:
                raise ValueError("Invalid rating key.")
            if not isinstance(score, int) or score < 1 or score > 5:
                raise ValueError(f"Rating for '{k}' must be an integer between 1 and 5.")
        return v


@router.post("/submit")
def submit_feedback(
    request: FeedbackRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    content_clean = (request.content or "").strip()

    # Require either text content or structured rating
    if not content_clean and not request.ratings and request.rating is None:
        raise HTTPException(status_code=400, detail="Please provide a rating or feedback message.")

    # Verify session ownership before attaching feedback (prevents IDOR)
    if request.session_id is not None:
        owned = (
            db.query(DBSession.id)
            .filter(DBSession.id == request.session_id, DBSession.user_id == current_user.id)
            .first()
        )
        if not owned:
            raise HTTPException(status_code=404, detail="Referenced session not found.")

    # Scrub PII from feedback text before persistence
    if content_clean:
        try:
            from security.pii_scrubber import scrub_pii
            content_clean, _ = scrub_pii(content_clean)
        except Exception:
            pass

    # Derive overall rating honestly instead of silently defaulting to 5
    effective_rating = request.rating
    if effective_rating is None and request.ratings:
        vals = list(request.ratings.values())
        effective_rating = max(1, min(5, round(sum(vals) / len(vals))))

    feedback = UserFeedback(
        user_id=current_user.id,
        content=content_clean,
        rating=effective_rating,
        ratings=request.ratings,
        session_id=request.session_id,
        feedback_type=(request.feedback_type or "general").strip()[:50],
    )
    db.add(feedback)
    db.commit()
    db.refresh(feedback)

    return {
        "status": "success",
        "message": "Thank you for sharing your feedback with Mythri!",
        "feedback_id": feedback.id,
    }
