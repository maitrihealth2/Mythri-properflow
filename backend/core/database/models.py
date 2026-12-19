from sqlalchemy import create_engine, Column, Integer, String, Text, DateTime, Float, Boolean, ForeignKey, JSON, Index
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker, relationship
from sqlalchemy.pool import QueuePool
from sqlalchemy.sql import func
from security.encryption import EncryptedText, EncryptedJSON
import os
import time
import re
import pathlib
from dotenv import load_dotenv

_BASE = pathlib.Path(__file__).resolve().parent.parent.parent
load_dotenv(_BASE / ".env")
load_dotenv(_BASE / ".env.local", override=True)

# Expects postgresql://...
DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./affyne_mythri.db")
if DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = DATABASE_URL.replace("postgres://", "postgresql://", 1)

engine_kwargs = {
    "pool_pre_ping": True,  # Validate pooled connections before use to avoid stale Neon SSL disconnects
    "pool_reset_on_return": "rollback",
}

if "sqlite" in DATABASE_URL:
    engine_kwargs["connect_args"] = {"check_same_thread": False}
else:
    # Production PostgreSQL pooling (Neon PgBouncer recommended setup)
    engine_kwargs["poolclass"] = QueuePool
    engine_kwargs["pool_size"] = 20
    engine_kwargs["max_overflow"] = 20
    engine_kwargs["pool_timeout"] = 30
    engine_kwargs["pool_recycle"] = 240
    engine_kwargs["connect_args"] = {
        "connect_timeout": 60,
        "keepalives": 1,
        "keepalives_idle": 30,
        "keepalives_interval": 10,
        "keepalives_count": 5
    }

engine = create_engine(DATABASE_URL, **engine_kwargs)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()

from sqlalchemy import event

@event.listens_for(engine, "before_cursor_execute")
def before_cursor_execute(conn, cursor, statement, parameters, context, executemany):
    try:
        conn.info.setdefault('query_start_time', []).append(time.time())
    except Exception:
        pass

@event.listens_for(engine, "after_cursor_execute")
def after_cursor_execute(conn, cursor, statement, parameters, context, executemany):
    try:
        start_times = conn.info.get('query_start_time', [])
        if start_times:
            duration = time.time() - start_times.pop()
            if duration > 0.500:  # Observability warning threshold for slow queries (>500ms)
                from core.logger.terminal import CommandCenter
                safe_stmt = re.sub(r'(?i)(password|token|secret|key)\s*=\s*[^\s,)]+', r'\1=***', statement.strip()[:70])
                CommandCenter.log_db("SLOW_QUERY", f"{duration*1000:.1f}ms: {safe_stmt}...")
    except Exception:
        pass


class User(Base):
    __tablename__ = "users"
    __table_args__ = {'comment': 'Core user table storing authentication and base preferences'}
    
    id = Column(Integer, primary_key=True, index=True)
    username = Column(String(50), unique=True, index=True, nullable=False, comment="Unique handle chosen by the user")
    email = Column(String(100), unique=True, index=True, nullable=False, comment="User email for login and recovery")
    hashed_password = Column(String(200), nullable=False)
    preferred_language = Column(String(10), default="en-IN", comment="Language code like en-IN, hi-IN, te-IN, ta-IN")
    created_at = Column(DateTime(timezone=True), default=func.now(), comment="When the user account was created")
    updated_at = Column(DateTime(timezone=True), default=func.now(), onupdate=func.now(), comment="Last modification timestamp")
    is_active = Column(Boolean, default=True)
    waitlist_status = Column(String(20), default="approved", server_default="approved", nullable=False, comment="Waiting list status: waitlisted, approved, rejected")
    waitlist_number = Column(Integer, nullable=True, comment="Sequential ticket number on the waitlist")

    # Relationships
    profile = relationship("UserProfile", back_populates="user", uselist=False, cascade="all, delete-orphan")
    preferences = relationship("UserPreferences", back_populates="user", uselist=False, cascade="all, delete-orphan")
    sessions = relationship("Session", back_populates="user", cascade="all, delete-orphan")
    goals = relationship("UserGoal", back_populates="user", cascade="all, delete-orphan")
    journals = relationship("UserJournal", back_populates="user", cascade="all, delete-orphan")
    memories = relationship("CompanionMemory", back_populates="user", cascade="all, delete-orphan")
    persona = relationship("UserPersonaProfile", back_populates="user", uselist=False, cascade="all, delete-orphan")
    exercise_logs = relationship("ExerciseLog", back_populates="user", cascade="all, delete-orphan")
    onboarding_data = relationship("UserOnboarding", back_populates="user", uselist=False, cascade="all, delete-orphan")
    living_context = relationship("LivingUserContext", back_populates="user", uselist=False, cascade="all, delete-orphan")
    # Security: server-side refresh token store for rotation + revocation
    refresh_tokens = relationship("RefreshToken", back_populates="user", cascade="all, delete-orphan")


class RefreshToken(Base):
    """
    Server-side refresh token registry — enables:
    - Token rotation (each refresh issues a new token, invalidates old)
    - Reuse detection (stolen token detected when old JTI reused)
    - Family revocation (entire session wiped when reuse detected)
    - Explicit logout revocation
    """
    __tablename__ = "refresh_tokens"
    __table_args__ = (
        Index("ix_refresh_tokens_user_revoked", "user_id", "revoked"),
        {'comment': 'Server-side refresh token registry'}
    )

    id         = Column(Integer, primary_key=True, index=True)
    jti        = Column(String(36), unique=True, index=True, nullable=False, comment="JWT ID — must match token claim")
    family     = Column(String(36), index=True, nullable=False, comment="Token family UUID — links rotation chain")
    user_id    = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    issued_at  = Column(DateTime(timezone=True), default=func.now(), nullable=False)
    expires_at = Column(DateTime(timezone=True), nullable=False)
    revoked    = Column(Boolean, default=False, nullable=False, index=True)
    revoked_at = Column(DateTime(timezone=True), nullable=True)
    revoke_reason = Column(String(50), nullable=True, comment="logout | reuse_detected | expired | admin")

    user = relationship("User", back_populates="refresh_tokens")

class UserProfile(Base):
    __tablename__ = "user_profiles"
    __table_args__ = {'comment': 'Extended personal and therapeutic profile details'}
    
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False)
    bio = Column(EncryptedText, nullable=True, comment="User-provided biographical context (FLE AES-256-GCM)")
    age = Column(Integer, nullable=True)
    preferred_name = Column(String(50), nullable=True, comment="Name the AI should use to address the user")
    full_name = Column(EncryptedText, nullable=True, comment="User's full real name (FLE AES-256-GCM)")
    profession = Column(String(100), nullable=True, comment="User's profession or occupation")
    therapy_focus = Column(String(100), nullable=True, comment="Main focus area (e.g. anxiety, relationships)")
    created_at = Column(DateTime(timezone=True), default=func.now())
    updated_at = Column(DateTime(timezone=True), default=func.now(), onupdate=func.now())

    user = relationship("User", back_populates="profile")


class UserOnboarding(Base):
    __tablename__ = "user_onboarding"
    __table_args__ = {'comment': 'Initial onboarding preferences and data'}
    
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False)
    preferred_name = Column(String(50), nullable=True)
    language = Column(String(20), nullable=True)
    conversation_style = Column(String(50), nullable=True)
    communication_mode = Column(String(20), nullable=True)
    initial_emotion = Column(String(50), nullable=True)
    primary_goal = Column(String(100), nullable=True)
    check_in_preference = Column(String(50), nullable=True)
    goals = Column(JSON, nullable=True)
    reasons = Column(JSON, nullable=True)
    summary = Column(EncryptedText, nullable=True, comment="LLM-generated detailed summary of onboarding (FLE AES-256-GCM)")
    raw_responses = Column(EncryptedJSON, nullable=True, comment="Raw flexible JSON dump of onboarding data (FLE AES-256-GCM)")
    version = Column(String(20), default="v1")
    completed_at = Column(DateTime(timezone=True), default=func.now())
    is_completed = Column(Boolean, default=False, nullable=False, comment="Dedicated boolean flag for onboarding completion status")
    
    user = relationship("User", back_populates="onboarding_data")


class UserPreferences(Base):
    __tablename__ = "user_preferences"
    __table_args__ = {'comment': 'App settings and interface preferences'}
    
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False)
    theme = Column(String(20), default="system", comment="UI Theme (light, dark, system)")
    notifications_enabled = Column(Boolean, default=True)
    updated_at = Column(DateTime(timezone=True), default=func.now(), onupdate=func.now())

    user = relationship("User", back_populates="preferences")


class UserGoal(Base):
    __tablename__ = "user_goals"
    __table_args__ = {'comment': 'Therapeutic goals set by the user'}
    
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    title = Column(String(100), nullable=False)
    description = Column(Text, nullable=True)
    status = Column(String(20), default="in_progress", comment="Expected values: in_progress, achieved, abandoned")
    created_at = Column(DateTime(timezone=True), default=func.now())
    updated_at = Column(DateTime(timezone=True), default=func.now(), onupdate=func.now())
    target_date = Column(DateTime(timezone=True), nullable=True)

    user = relationship("User", back_populates="goals")


class UserJournal(Base):
    __tablename__ = "user_journals"
    __table_args__ = {'comment': 'Reflective journal entries written by the user'}
    
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    title = Column(EncryptedText, nullable=True, comment="Journal entry title (FLE AES-256-GCM)")
    content = Column(EncryptedText, nullable=False, comment="Journal entry content (FLE AES-256-GCM)")
    mood = Column(String(30), nullable=True, comment="Mood associated with the entry")
    created_at = Column(DateTime(timezone=True), default=func.now())
    updated_at = Column(DateTime(timezone=True), default=func.now(), onupdate=func.now())

    user = relationship("User", back_populates="journals")


class Session(Base):
    __tablename__ = "sessions"
    __table_args__ = (
        Index("ix_sessions_user_started", "user_id", "started_at"),
        {'comment': 'Conversation sessions between user and the companion'}
    )
    
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    session_token = Column(String(100), unique=True, index=True, nullable=False)
    started_at = Column(DateTime(timezone=True), default=func.now())
    ended_at = Column(DateTime(timezone=True), nullable=True)
    channel = Column(String(20), default="web", comment="Interface used: web, voice, mobile")
    is_crisis_flagged = Column(Boolean, default=False, comment="True if any message in this session triggered crisis detection")
    
    # Cognitive Tracking
    summary = Column(Text, nullable=True)
    emotional_summary = Column(Text, nullable=True)
    cognitive_summary = Column(Text, nullable=True)
    behavioral_summary = Column(Text, nullable=True)
    dominant_emotion = Column(String(50), nullable=True)
    risk_level = Column(String(20), default="low")
    risk_score = Column(Float, default=0.0)
    conversation_goal = Column(String(50), nullable=True)
    engagement_score = Column(Float, nullable=True)
    trust_score = Column(Float, nullable=True)
    openness_score = Column(Float, nullable=True)
    message_count = Column(Integer, default=0)
    assistant_message_count = Column(Integer, default=0)
    user_message_count = Column(Integer, default=0)
    session_status = Column(String(20), default="active")

    updated_at = Column(DateTime(timezone=True), default=func.now(), onupdate=func.now())

    # Relationships
    user = relationship("User", back_populates="sessions")
    messages = relationship("Message", back_populates="session", order_by="Message.created_at", cascade="all, delete-orphan")
    note = relationship("ConsultationNote", back_populates="session", uselist=False, cascade="all, delete-orphan")
    feedback = relationship("SessionFeedback", back_populates="session", uselist=False, cascade="all, delete-orphan")
    risk_logs = relationship("RiskLog", back_populates="session", cascade="all, delete-orphan")
    session_summary = relationship("SessionSummary", back_populates="session", uselist=False, cascade="all, delete-orphan")


class Message(Base):
    __tablename__ = "messages"
    __table_args__ = (
        Index("ix_messages_session_created", "session_id", "created_at"),
        {'comment': 'Individual messages within a conversation session'}
    )
    
    id = Column(Integer, primary_key=True, index=True)
    session_id = Column(Integer, ForeignKey("sessions.id", ondelete="CASCADE"), index=True, nullable=False)
    role = Column(String(20), nullable=False, comment="Speaker role: user, assistant, system")
    content = Column(EncryptedText, nullable=False, comment="Message content encrypted at rest via AES-256-GCM")
    created_at = Column(DateTime(timezone=True), default=func.now())
    updated_at = Column(DateTime(timezone=True), default=func.now(), onupdate=func.now())
    language = Column(String(10), default="en-IN")
    is_crisis_flagged = Column(Boolean, default=False)

    # Relationships
    session = relationship("Session", back_populates="messages")
    emotion = relationship("MessageEmotion", back_populates="message", uselist=False, cascade="all, delete-orphan")
    analysis = relationship("MessageAnalysis", back_populates="message", uselist=False, cascade="all, delete-orphan")
    response_metadata = relationship("ResponseMetadata", back_populates="message", uselist=False, cascade="all, delete-orphan")


class MessageEmotion(Base):
    __tablename__ = "message_emotions"
    __table_args__ = {'comment': 'Emotion classification for a specific message'}
    
    id = Column(Integer, primary_key=True, index=True)
    message_id = Column(Integer, ForeignKey("messages.id", ondelete="CASCADE"), unique=True, nullable=False)
    emotion_label = Column(String(50), nullable=False)
    score = Column(Float, nullable=False, comment="Confidence score of the emotion model")
    created_at = Column(DateTime(timezone=True), default=func.now())
    updated_at = Column(DateTime(timezone=True), default=func.now(), onupdate=func.now())

    message = relationship("Message", back_populates="emotion")


class MessageAnalysis(Base):
    __tablename__ = "message_analysis"
    __table_args__ = {'comment': 'Cognitive analysis per message'}
    
    id = Column(Integer, primary_key=True, index=True)
    message_id = Column(Integer, ForeignKey("messages.id", ondelete="CASCADE"), unique=True, nullable=False)
    session_id = Column(Integer, ForeignKey("sessions.id", ondelete="CASCADE"), index=True, nullable=False)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=True)
    speaker = Column(String(20), nullable=False)
    
    # The 10 Core Parameters
    emotion = Column(String(50), nullable=True)
    emotion_intensity = Column(Float, nullable=True)
    distress_score = Column(Float, nullable=True)
    conversation_intent = Column(String(50), nullable=True)
    arousal_score = Column(Float, nullable=True)
    topic_sensitivity_score = Column(Float, nullable=True)
    engagement_score = Column(Float, nullable=True)
    primary_concern = Column(String(200), nullable=True)
    risk_level = Column(String(20), nullable=True)
    risk_score = Column(Float, nullable=True)
    baseline_deviation = Column(Float, nullable=True)

    # Additional Context
    cognitive_signals = Column(JSON, nullable=True)
    response_strategy = Column(String(50), nullable=True)
    created_at = Column(DateTime(timezone=True), default=func.now())

    message = relationship("Message", back_populates="analysis")


class ResponseMetadata(Base):
    __tablename__ = "response_metadata"
    __table_args__ = {'comment': 'Structured rationale for AI responses'}
    
    id = Column(Integer, primary_key=True, index=True)
    message_id = Column(Integer, ForeignKey("messages.id", ondelete="CASCADE"), unique=True, nullable=False)
    response_strategy = Column(String(50), nullable=True)
    conversation_goal = Column(String(50), nullable=True)
    emotional_alignment = Column(String(50), nullable=True)
    context_used = Column(JSON, nullable=True)
    reason_codes = Column(JSON, nullable=True)
    expected_effect = Column(Text, nullable=True)
    improvement_targets = Column(JSON, nullable=True)
    quality_score = Column(Float, nullable=True)
    created_at = Column(DateTime(timezone=True), default=func.now())

    message = relationship("Message", back_populates="response_metadata")


class SessionSummary(Base):
    __tablename__ = "session_summaries"
    __table_args__ = {'comment': 'End of session persistent summary'}
    
    id = Column(Integer, primary_key=True, index=True)
    session_id = Column(Integer, ForeignKey("sessions.id", ondelete="CASCADE"), unique=True, nullable=False)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    main_topics = Column(JSON, nullable=True)
    emotional_progression = Column(JSON, nullable=True)
    important_context = Column(EncryptedText, nullable=True, comment="Encrypted important session context (FLE AES-256-GCM)")
    unresolved_topics = Column(JSON, nullable=True)
    conversation_patterns = Column(JSON, nullable=True)
    risk_summary = Column(Text, nullable=True)
    user_preferences = Column(JSON, nullable=True)
    follow_up_candidates = Column(JSON, nullable=True)
    created_at = Column(DateTime(timezone=True), default=func.now())
    
    session = relationship("Session", back_populates="session_summary")


class LivingUserContext(Base):
    __tablename__ = "living_user_contexts"
    __table_args__ = {'comment': 'Incrementally updated, persistent user understanding'}
    
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False)
    
    # Optimistic Concurrency Control
    version = Column(Integer, nullable=False, default=1)
    
    # Compressed Living State
    compact_summary = Column(EncryptedText, nullable=True, comment="Encrypted compressed living summary (FLE AES-256-GCM)")
    active_themes = Column(JSON, default=list)
    unresolved_topics = Column(JSON, default=list)
    emotional_baseline = Column(Text, nullable=True)
    raw_structured_json = Column(JSON, nullable=True)
    baseline_distress = Column(Float, default=0.0)
    baseline_arousal = Column(Float, default=0.0)
    baseline_engagement = Column(Float, default=0.0)
    
    # Metadata
    last_processed_session_id = Column(Integer, ForeignKey("sessions.id", ondelete="SET NULL"), nullable=True)
    processing_status = Column(String(20), default="ready") # ready, updating, initializing
    updated_at = Column(DateTime(timezone=True), default=func.now(), onupdate=func.now())
    
    # SQLAlchemy OCC Mapper
    __mapper_args__ = {
        "version_id_col": version
    }
    
    user = relationship("User", back_populates="living_context")


class CompanionMemory(Base):
    __tablename__ = "companion_memories"
    __table_args__ = (
        Index("ix_companion_memories_user_type", "user_id", "memory_type"),
        {'comment': 'Extracted context that the AI should remember over time'}
    )
    
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    memory_type = Column(String(50), nullable=False, comment="Category: core_belief, event, preference, etc.")
    content = Column(EncryptedText, nullable=False, comment="Encrypted companion memory content (FLE AES-256-GCM)")
    importance_score = Column(Float, default=1.0)
    created_at = Column(DateTime(timezone=True), default=func.now())
    updated_at = Column(DateTime(timezone=True), default=func.now(), onupdate=func.now())

    user = relationship("User", back_populates="memories")


class UserPersonaProfile(Base):
    """Living psychological persona profile, updated every session.
    Built from onboarding (session 1) and refined through observed behavioral patterns."""
    __tablename__ = "user_persona_profiles"
    __table_args__ = {'comment': 'Living psychological persona — updated each session from behavioral signals'}

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False)

    # Onboarding-derived (session 1)
    onboarding_complete = Column(Boolean, default=False, comment="True once first-session discovery is finished")
    initial_presenting_topic = Column(Text, nullable=True, comment="What brought them here in session 1")

    # Communication style (updated over time)
    communication_style = Column(
        String(20), default="unknown",
        comment="expressive | guarded | chatty | quiet | mixed"
    )
    processing_preference = Column(
        String(20), default="unknown",
        comment="venting | problem_solving | both | unknown"
    )
    life_focus_areas = Column(
        JSON, default=list,
        comment="List of key life domains: work, relationships, health, identity, etc."
    )

    # Evolving behavioral signals (updated each session)
    avg_message_length_trend = Column(
        String(20), default="unknown",
        comment="increasing | decreasing | stable — signals engagement/withdrawal"
    )
    language_absolutism_score = Column(
        Float, default=0.0,
        comment="0–1 score of how often user uses absolute language (always/never/nobody)"
    )
    emotional_range = Column(
        JSON, default=list,
        comment="List of emotion labels observed across all sessions"
    )
    dominant_emotion = Column(String(50), nullable=True, comment="Most frequently observed emotion")
    behavioral_notes = Column(
        Text, nullable=True,
        comment="Free-text AI-generated summary of observed patterns, updated each session"
    )

    created_at = Column(DateTime(timezone=True), default=func.now())
    updated_at = Column(DateTime(timezone=True), default=func.now(), onupdate=func.now())

    user = relationship("User", back_populates="persona")


class ExerciseLog(Base):
    """Tracks the full lifecycle of a therapeutic exercise — from suggestion to completion."""
    __tablename__ = "exercise_logs"
    __table_args__ = {'comment': 'Tracks exercise suggestion, engagement, and outcome per session'}

    id = Column(Integer, primary_key=True, index=True)
    session_id = Column(Integer, ForeignKey("sessions.id", ondelete="CASCADE"), index=True, nullable=False)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)

    exercise_type = Column(
        String(30), nullable=False,
        comment="BREATHING | GROUNDING | REFLECTION | BODY_SCAN | COGNITIVE_REFRAME"
    )
    triggered_by = Column(
        String(30), nullable=False,
        comment="analyst_trajectory | analyst_pattern | analyst_keyword | user_requested"
    )
    state = Column(
        String(30), default="suggested",
        comment="suggested | in_progress | awaiting_feedback | completed | dropped"
    )

    pre_emotion = Column(String(50), nullable=True, comment="Emotion label at time of suggestion")
    post_emotion = Column(String(50), nullable=True, comment="Emotion label after exercise completed")
    user_feedback = Column(Text, nullable=True, comment="What the user said after the exercise")

    started_at = Column(DateTime(timezone=True), default=func.now())
    completed_at = Column(DateTime(timezone=True), nullable=True)

    session = relationship("Session", backref="exercise_logs")
    user = relationship("User", back_populates="exercise_logs")


class ConsultationNote(Base):
    __tablename__ = "consultation_notes"
    __table_args__ = {'comment': 'AI-generated summary and insights for a session'}
    
    id = Column(Integer, primary_key=True, index=True)
    session_id = Column(Integer, ForeignKey("sessions.id", ondelete="CASCADE"), unique=True, nullable=False)
    summary = Column(EncryptedText, nullable=False, comment="Encrypted session summary (FLE AES-256-GCM)")
    key_insights = Column(Text, nullable=True)
    next_steps = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), default=func.now())
    updated_at = Column(DateTime(timezone=True), default=func.now(), onupdate=func.now())

    session = relationship("Session", back_populates="note")


class SessionFeedback(Base):
    __tablename__ = "session_feedbacks"
    __table_args__ = {'comment': 'User feedback ratings for a session'}
    
    id = Column(Integer, primary_key=True, index=True)
    session_id = Column(Integer, ForeignKey("sessions.id", ondelete="CASCADE"), unique=True, nullable=False)
    rating = Column(Integer, nullable=False, comment="Rating from 1 to 5")
    comments = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), default=func.now())
    updated_at = Column(DateTime(timezone=True), default=func.now(), onupdate=func.now())

    session = relationship("Session", back_populates="feedback")


class RiskLog(Base):
    __tablename__ = "risk_logs"
    __table_args__ = {'comment': 'Audit logs of times the system detected high-risk user input'}
    
    id = Column(Integer, primary_key=True, index=True)
    session_id = Column(Integer, ForeignKey("sessions.id", ondelete="CASCADE"), index=True, nullable=False)
    message_id = Column(Integer, ForeignKey("messages.id", ondelete="SET NULL"), nullable=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    trigger_phrase = Column(EncryptedText, nullable=False, comment="Encrypted trigger phrase (FLE AES-256-GCM)")
    system_response = Column(EncryptedText, nullable=False, comment="Encrypted system safety response (FLE AES-256-GCM)")
    helpline_shown = Column(Boolean, default=True)
    created_at = Column(DateTime(timezone=True), default=func.now())
    updated_at = Column(DateTime(timezone=True), default=func.now(), onupdate=func.now())

    session = relationship("Session", back_populates="risk_logs")
    message = relationship("Message")
class UserFeedback(Base):
    __tablename__ = "user_feedback"
    __table_args__ = {'comment': 'User feedback, ratings, and feature requests'}

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    content = Column(Text, nullable=True)
    rating = Column(Integer, default=5, nullable=True, comment="Overall score from 1 to 5")
    ratings = Column(JSON, nullable=True, comment="Multi-question rating breakdown: overall, empathy, helpfulness, fluency")
    session_id = Column(Integer, ForeignKey("sessions.id", ondelete="SET NULL"), nullable=True, index=True)
    feedback_type = Column(String(50), default="general", comment="post_session_exit | general | classic")
    created_at = Column(DateTime(timezone=True), default=func.now())

    user = relationship("User")
    session = relationship("Session")


class FeatureFlag(Base):
    __tablename__ = "feature_flags"
    __table_args__ = {'comment': 'Feature flags for beta testing and gradual rollouts'}

    id = Column(Integer, primary_key=True, index=True)
    feature_name = Column(String(100), unique=True, index=True, nullable=False)
    is_active_for_all = Column(Boolean, default=False)
    beta_users_only = Column(Boolean, default=True)
    created_at = Column(DateTime(timezone=True), default=func.now())
    updated_at = Column(DateTime(timezone=True), default=func.now(), onupdate=func.now())

class UserFeatureAccess(Base):
    __tablename__ = "user_feature_access"
    __table_args__ = {'comment': 'Mapping of beta users to specific features'}

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    feature_name = Column(String(100), ForeignKey("feature_flags.feature_name", ondelete="CASCADE"), index=True, nullable=False)
    granted_at = Column(DateTime(timezone=True), default=func.now())


class AppConfiguration(Base):
    __tablename__ = "app_configuration"
    __table_args__ = {'comment': 'Global application settings (e.g., global themes)'}

    id = Column(Integer, primary_key=True, index=True)
    config_key = Column(String(100), unique=True, index=True, nullable=False)
    config_value = Column(String(255), nullable=False)
    updated_at = Column(DateTime(timezone=True), default=func.now(), onupdate=func.now())


class SystemMaintenance(Base):
    __tablename__ = "system_maintenance"
    __table_args__ = {'comment': 'System maintenance mode state and scheduling'}

    id = Column(Integer, primary_key=True, index=True)
    is_enabled = Column(Boolean, default=False, nullable=False)
    message = Column(Text, default="We are performing scheduled maintenance to improve your experience. Mythri will be back shortly.")
    ends_at = Column(DateTime(timezone=True), nullable=True)
    started_at = Column(DateTime(timezone=True), nullable=True)
    updated_at = Column(DateTime(timezone=True), default=func.now(), onupdate=func.now())
    updated_by = Column(String(100), default="admin")


class AuditLog(Base):
    __tablename__ = "audit_logs"
    __table_args__ = (
        Index("ix_audit_logs_category_created", "category", "created_at"),
        Index("ix_audit_logs_event_created", "event_type", "created_at"),
        {'comment': 'Persistent audit log for admin mutations, waitlist/issue reports, safety, and security events'}
    )

    id = Column(Integer, primary_key=True, index=True)
    event_type = Column(String(64), nullable=False, index=True)
    category = Column(String(32), nullable=False, index=True)
    severity = Column(String(20), nullable=False, default="info")
    actor_type = Column(String(20), nullable=False, default="system")
    actor_id = Column(String(128), nullable=True, index=True)
    target_type = Column(String(50), nullable=True)
    target_id = Column(String(128), nullable=True, index=True)
    ip_address = Column(String(64), nullable=True)
    details = Column(EncryptedText, nullable=True, comment="Encrypted audit details (FLE AES-256-GCM)")
    metadata_json = Column(JSON, nullable=True)
    created_at = Column(DateTime(timezone=True), default=func.now(), index=True, nullable=False)


def _scrub_audit_text(text_val: str | None) -> str | None:
    if not text_val:
        return text_val
    s = str(text_val)
    s = re.sub(
        r'(?i)(key|api_key|token|password|secret|authorization|hashed_password)\s*[:=]\s*["\']?[^\s"\'&,;]+["\']?',
        r'\1=***REDACTED***',
        s,
    )
    s = re.sub(r'(AIzaSy[A-Za-z0-9_-]{33}|nvapi-[A-Za-z0-9_-]{30,}|Bearer\s+[A-Za-z0-9._-]+)', '***REDACTED***', s)
    return s


def record_audit_log(
    event_type: str,
    category: str,
    *,
    severity: str = "info",
    actor_type: str = "system",
    actor_id: str | None = None,
    target_type: str | None = None,
    target_id: str | None = None,
    ip_address: str | None = None,
    details: str | None = None,
    metadata_json: dict | None = None,
    db=None,
) -> None:
    """
    Persists a security, admin, waitlist, report, or safety audit event to the database.
    Uses an isolated session when db is None so caller rollbacks never drop audit records.
    """
    entry = AuditLog(
        event_type=event_type[:64],
        category=category[:32],
        severity=severity[:20],
        actor_type=actor_type[:20],
        actor_id=str(actor_id)[:128] if actor_id is not None else None,
        target_type=target_type[:50] if target_type else None,
        target_id=str(target_id)[:128] if target_id is not None else None,
        ip_address=ip_address[:64] if ip_address else None,
        details=_scrub_audit_text(details),
        metadata_json=metadata_json,
    )
    if db is not None:
        try:
            db.add(entry)
            db.commit()
        except Exception:
            try:
                db.rollback()
            except Exception:
                pass
        return

    local_db = SessionLocal()
    try:
        local_db.add(entry)
        local_db.commit()
    except Exception:
        try:
            local_db.rollback()
        except Exception:
            pass
    finally:
        local_db.close()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def reset_db():
    print("Dropping all tables...")
    Base.metadata.drop_all(bind=engine)
    print("Recreating all tables...")
    Base.metadata.create_all(bind=engine)
    print("Database reset complete.")

def init_db():
    Base.metadata.create_all(bind=engine)
    
    # Auto-synchronize missing columns on existing tables (PostgreSQL / SQLite safe)
    index_statements = [
        'CREATE INDEX IF NOT EXISTS "ix_users_waitlist_status" ON "users" ("waitlist_status");',
        'CREATE INDEX IF NOT EXISTS "ix_refresh_tokens_user_revoked" ON "refresh_tokens" ("user_id", "revoked");',
        'CREATE INDEX IF NOT EXISTS "ix_sessions_user_started" ON "sessions" ("user_id", "started_at");',
        'CREATE INDEX IF NOT EXISTS "ix_messages_session_created" ON "messages" ("session_id", "created_at");',
        'CREATE INDEX IF NOT EXISTS "ix_companion_memories_user_type" ON "companion_memories" ("user_id", "memory_type");',
        'CREATE INDEX IF NOT EXISTS "ix_audit_logs_category_created" ON "audit_logs" ("category", "created_at");',
        'CREATE INDEX IF NOT EXISTS "ix_audit_logs_event_created" ON "audit_logs" ("event_type", "created_at");',
    ]
    migration_statements = [
        'ALTER TABLE "users" ADD COLUMN IF NOT EXISTS "waitlist_status" VARCHAR(20) DEFAULT \'approved\';',
        'ALTER TABLE "users" ADD COLUMN IF NOT EXISTS "waitlist_number" INTEGER;',
        'UPDATE "users" SET "waitlist_status" = \'approved\' WHERE "waitlist_status" IS NULL;',
        'ALTER TABLE "user_feedback" ADD COLUMN IF NOT EXISTS "rating" INTEGER DEFAULT 5;',
        'ALTER TABLE "user_feedback" ADD COLUMN IF NOT EXISTS "ratings" JSON;',
        'ALTER TABLE "user_feedback" ADD COLUMN IF NOT EXISTS "session_id" INTEGER REFERENCES sessions(id) ON DELETE SET NULL;',
        'ALTER TABLE "user_feedback" ADD COLUMN IF NOT EXISTS "feedback_type" VARCHAR(50) DEFAULT \'general\';',
        'ALTER TABLE "user_feedback" ALTER COLUMN "content" DROP NOT NULL;',
        'ALTER TABLE "message_analysis" ADD COLUMN IF NOT EXISTS "user_id" INTEGER REFERENCES users(id) ON DELETE CASCADE;',
        'ALTER TABLE "message_analysis" ADD COLUMN IF NOT EXISTS "distress_score" DOUBLE PRECISION;',
        'ALTER TABLE "message_analysis" ADD COLUMN IF NOT EXISTS "arousal_score" DOUBLE PRECISION;',
        'ALTER TABLE "message_analysis" ADD COLUMN IF NOT EXISTS "topic_sensitivity_score" DOUBLE PRECISION;',
        'ALTER TABLE "message_analysis" ADD COLUMN IF NOT EXISTS "engagement_score" DOUBLE PRECISION;',
        'ALTER TABLE "message_analysis" ADD COLUMN IF NOT EXISTS "primary_concern" VARCHAR(200);',
        'ALTER TABLE "message_analysis" ADD COLUMN IF NOT EXISTS "risk_score" DOUBLE PRECISION;',
        'ALTER TABLE "message_analysis" ADD COLUMN IF NOT EXISTS "baseline_deviation" DOUBLE PRECISION;',
        'ALTER TABLE "message_analysis" ADD COLUMN IF NOT EXISTS "cognitive_signals" JSON;',
        'ALTER TABLE "message_analysis" ADD COLUMN IF NOT EXISTS "response_strategy" VARCHAR(50);',
        'ALTER TABLE "message_analysis" ADD COLUMN IF NOT EXISTS "created_at" TIMESTAMP WITH TIME ZONE DEFAULT NOW();',
        'ALTER TABLE "risk_logs" ADD COLUMN IF NOT EXISTS "message_id" INTEGER REFERENCES messages(id) ON DELETE SET NULL;',
        'ALTER TABLE "risk_logs" ADD COLUMN IF NOT EXISTS "updated_at" TIMESTAMP WITH TIME ZONE DEFAULT NOW();',
        'ALTER TABLE "user_profiles" ALTER COLUMN "full_name" TYPE TEXT;',
        'ALTER TABLE "user_onboarding" ALTER COLUMN "raw_responses" TYPE TEXT USING "raw_responses"::text;',
        'ALTER TABLE "user_journals" ALTER COLUMN "title" TYPE TEXT;',
        # Sync legacy audit_logs table with AuditLog model columns before creating indexes
        'ALTER TABLE "audit_logs" ADD COLUMN IF NOT EXISTS "event_type" VARCHAR(64) DEFAULT \'LEGACY_EVENT\';',
        'ALTER TABLE "audit_logs" ADD COLUMN IF NOT EXISTS "category" VARCHAR(32) DEFAULT \'system\';',
        'ALTER TABLE "audit_logs" ADD COLUMN IF NOT EXISTS "severity" VARCHAR(20) DEFAULT \'info\';',
        'ALTER TABLE "audit_logs" ADD COLUMN IF NOT EXISTS "actor_type" VARCHAR(20) DEFAULT \'system\';',
        'ALTER TABLE "audit_logs" ADD COLUMN IF NOT EXISTS "actor_id" VARCHAR(128);',
        'ALTER TABLE "audit_logs" ADD COLUMN IF NOT EXISTS "target_type" VARCHAR(50);',
        'ALTER TABLE "audit_logs" ADD COLUMN IF NOT EXISTS "target_id" VARCHAR(128);',
        'ALTER TABLE "audit_logs" ADD COLUMN IF NOT EXISTS "metadata_json" JSON;',
        'ALTER TABLE "audit_logs" ALTER COLUMN "action" DROP NOT NULL;',
        'ALTER TABLE "audit_logs" ALTER COLUMN "resource" DROP NOT NULL;',
    ] + index_statements

    if "postgres" in DATABASE_URL:
        from sqlalchemy import text
        with engine.begin() as conn:
            for stmt in migration_statements:
                try:
                    with conn.begin_nested():
                        conn.execute(text(stmt))
                except Exception as e:
                    print(f"[DB MIGRATE WARNING] {e}")
    else:
        sqlite_column_migrations = {
            "users": [
                ("waitlist_status", "VARCHAR(20) DEFAULT 'approved'"),
                ("waitlist_number", "INTEGER"),
            ],
            "user_feedback": [
                ("rating", "INTEGER DEFAULT 5"),
                ("ratings", "JSON"),
                ("session_id", "INTEGER REFERENCES sessions(id) ON DELETE SET NULL"),
                ("feedback_type", "VARCHAR(50) DEFAULT 'general'"),
            ],
            "message_analysis": [
                ("user_id", "INTEGER REFERENCES users(id) ON DELETE CASCADE"),
                ("distress_score", "FLOAT"),
                ("arousal_score", "FLOAT"),
                ("topic_sensitivity_score", "FLOAT"),
                ("engagement_score", "FLOAT"),
                ("primary_concern", "VARCHAR(200)"),
                ("risk_score", "FLOAT"),
                ("baseline_deviation", "FLOAT"),
                ("cognitive_signals", "JSON"),
                ("response_strategy", "VARCHAR(50)"),
                ("created_at", "DATETIME"),
            ],
            "risk_logs": [
                ("message_id", "INTEGER REFERENCES messages(id) ON DELETE SET NULL"),
                ("updated_at", "DATETIME"),
            ],
            "sessions": [
                ("summary", "TEXT"),
                ("emotional_summary", "TEXT"),
                ("cognitive_summary", "TEXT"),
                ("behavioral_summary", "TEXT"),
                ("dominant_emotion", "VARCHAR(50)"),
                ("risk_level", "VARCHAR(20) DEFAULT 'low'"),
                ("risk_score", "FLOAT DEFAULT 0.0"),
                ("conversation_goal", "VARCHAR(50)"),
                ("engagement_score", "FLOAT"),
                ("trust_score", "FLOAT"),
                ("openness_score", "FLOAT"),
                ("message_count", "INTEGER DEFAULT 0"),
                ("assistant_message_count", "INTEGER DEFAULT 0"),
                ("user_message_count", "INTEGER DEFAULT 0"),
                ("session_status", "VARCHAR(20) DEFAULT 'active'"),
                ("updated_at", "DATETIME"),
            ],
        }
        try:
            from sqlalchemy import inspect, text
            with engine.begin() as conn:
                insp = inspect(conn)
                for table_name, columns in sqlite_column_migrations.items():
                    if not insp.has_table(table_name):
                        continue
                    existing_cols = {c["name"] for c in insp.get_columns(table_name)}
                    for col_name, col_def in columns:
                        if col_name not in existing_cols:
                            conn.execute(text(f'ALTER TABLE "{table_name}" ADD COLUMN "{col_name}" {col_def};'))
                            if table_name == "users" and col_name == "waitlist_status":
                                conn.execute(text('UPDATE "users" SET "waitlist_status" = \'approved\' WHERE "waitlist_status" IS NULL;'))

                for idx_stmt in index_statements:
                    try:
                        conn.execute(text(idx_stmt))
                    except Exception as idx_err:
                        print(f"[DB MIGRATE SQLITE INDEX WARNING] {idx_err}")
        except Exception as e:
            print(f"[DB MIGRATE SQLITE WARNING] {e}")

    print("Database tables and schema synchronized.")
