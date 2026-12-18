"""
Verification suite for all 10 security, encryption, audit, backup, and privacy-compliance tasks.
Runs completely isolated against temporary SQLite databases and temporary directories.
"""
import asyncio
import csv
import importlib.util
import io
import json
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch, MagicMock

BACKEND_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_DIR))


def _ensure_optional_stubs():
    """Stub heavy optional third-party packages only if absent in the test environment."""
    optional_pkgs = [
        "openai",
        "sse_starlette",
        "sse_starlette.sse",
        "soundfile",
        "scipy",
        "scipy.signal",
        "imageio_ffmpeg",
        "chromadb",
        "tiktoken",
        "psutil",
        "loguru",
    ]
    for mod_name in optional_pkgs:
        root_name = mod_name.split(".")[0]
        if mod_name in sys.modules:
            continue
        if root_name in sys.modules or importlib.util.find_spec(root_name) is None:
            stub = types.ModuleType(mod_name)
            if mod_name == "openai":
                stub.OpenAI = MagicMock
                stub.AsyncOpenAI = MagicMock
                stub.APITimeoutError = type("APITimeoutError", (Exception,), {})
                stub.APIConnectionError = type("APIConnectionError", (Exception,), {})
                stub.APIStatusError = type("APIStatusError", (Exception,), {})
            elif mod_name == "sse_starlette.sse":
                stub.EventSourceResponse = MagicMock
            elif mod_name == "scipy":
                stub.signal = types.ModuleType("scipy.signal")
            sys.modules[mod_name] = stub


_ensure_optional_stubs()

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import sessionmaker

from core.database import models as db_models
from core.database.models import (
    AuditLog,
    Base,
    CompanionMemory,
    ConsultationNote,
    LivingUserContext,
    Message,
    RiskLog,
    Session as DBSession,
    SessionSummary,
    User,
    UserFeedback,
    UserGoal,
    UserJournal,
    UserOnboarding,
    UserPersonaProfile,
    UserProfile,
    init_db,
)
from core.middleware.audit import AuditLoggerMiddleware
from modules.admin.api import router as admin_router
from modules.authentication.api import router as auth_router
from modules.authentication.service import create_access_token
from modules.profile.api import router as profile_router
from security.encryption import (
    EncryptedJSON,
    EncryptedText,
    UNAVAILABLE_SENTINEL,
    decrypt_field,
    encrypt_field,
    get_encryption_key,
    validate_encryption_configuration,
)
from security.sentinel import ThreatSentinel


class SecurityAndPrivacyTasksTestSuite(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmpdir.name, "test_mythri.db")
        self.engine = create_engine(
            f"sqlite:///{self.db_path}",
            connect_args={"check_same_thread": False},
        )
        self.TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=self.engine)
        Base.metadata.create_all(bind=self.engine)

        # Patch models.engine and models.SessionLocal for isolated DB access
        self._orig_engine = db_models.engine
        self._orig_session_local = db_models.SessionLocal
        self._orig_db_url = db_models.DATABASE_URL
        db_models.engine = self.engine
        db_models.SessionLocal = self.TestingSessionLocal
        db_models.DATABASE_URL = f"sqlite:///{self.db_path}"

        def override_get_db():
            db = self.TestingSessionLocal()
            try:
                yield db
            finally:
                db.close()

        self.app = FastAPI()
        self.app.add_middleware(AuditLoggerMiddleware)
        self.app.include_router(auth_router)
        self.app.include_router(admin_router)
        self.app.include_router(profile_router)
        self.app.dependency_overrides[db_models.get_db] = override_get_db
        self.client = TestClient(self.app)

    def tearDown(self):
        self.engine.dispose()
        db_models.engine = self._orig_engine
        db_models.SessionLocal = self._orig_session_local
        db_models.DATABASE_URL = self._orig_db_url
        self.tmpdir.cleanup()

    def _create_user_and_token(self, username="alice_secret", email="alice.secret@example.com"):
        db = self.TestingSessionLocal()
        try:
            user = User(
                username=username,
                email=email,
                hashed_password="hashed_pw_placeholder",
                preferred_language="en-IN",
                is_active=True,
                waitlist_status="approved",
            )
            db.add(user)
            db.commit()
            db.refresh(user)
            token = create_access_token({"user_id": user.id, "username": user.username})
            return user.id, token
        finally:
            db.close()

    def _create_admin_token(self, email="admin@affynelabs.com"):
        os.environ["ADMIN_EMAIL"] = email
        os.environ["ADMIN_PASSWORD"] = "SuperSecureAdminPass123!"
        resp = self.client.post("/api/admin/login", json={"email": email, "password": "SuperSecureAdminPass123!"})
        self.assertEqual(resp.status_code, 200)
        return resp.json()["token"]

    # ── Task 1: Admin CSV Export Redaction ───────────────────────────────────

    def test_01_admin_csv_exports_redact_sensitive_fields(self):
        user_id, _ = self._create_user_and_token()
        db = self.TestingSessionLocal()
        try:
            sess = DBSession(user_id=user_id, session_token="secret-session-token-xyz", channel="web")
            db.add(sess)
            db.commit()
            db.refresh(sess)
            db.add(Message(session_id=sess.id, role="user", content="My email is alice.secret@example.com"))
            db.commit()
            sess_id = sess.id
        finally:
            db.close()

        admin_token = self._create_admin_token()
        headers = {"Authorization": f"Bearer {admin_token}"}

        # User export
        u_resp = self.client.get(f"/api/admin/users/{user_id}/export", headers=headers)
        self.assertEqual(u_resp.status_code, 200)
        self.assertNotIn("alice.secret@example.com", u_resp.text)
        self.assertNotIn("alice_secret", u_resp.text)
        self.assertNotIn("secret-session-token-xyz", u_resp.text)
        u_rows = list(csv.reader(io.StringIO(u_resp.text)))
        self.assertNotIn("session_token", u_rows[0])
        self.assertIn("a***t@example.com", u_resp.text)
        self.assertIn("a***t", u_resp.text)

        # Session export
        s_resp = self.client.get(f"/api/admin/sessions/{sess_id}/export", headers=headers)
        self.assertEqual(s_resp.status_code, 200)
        self.assertNotIn("session_token", s_resp.text)
        self.assertNotIn("secret-session-token-xyz", s_resp.text)
        self.assertNotIn("alice.secret@example.com", s_resp.text)
        self.assertNotIn("alice_secret", s_resp.text)

    # ── Task 2: Encrypted Mental-Health Columns ──────────────────────────────

    def test_02_remaining_mental_health_columns_are_encrypted_at_rest(self):
        expected_encrypted = [
            (UserProfile, "full_name", EncryptedText),
            (UserOnboarding, "raw_responses", EncryptedJSON),
            (UserJournal, "title", EncryptedText),
            (UserJournal, "content", EncryptedText),
            (CompanionMemory, "content", EncryptedText),
            (ConsultationNote, "summary", EncryptedText),
            (RiskLog, "trigger_phrase", EncryptedText),
            (RiskLog, "system_response", EncryptedText),
            (SessionSummary, "important_context", EncryptedText),
            (LivingUserContext, "compact_summary", EncryptedText),
        ]
        for model_cls, col_name, col_type in expected_encrypted:
            col = model_cls.__table__.c[col_name]
            self.assertIsInstance(col.type, EncryptedText, f"{model_cls.__name__}.{col_name} must use EncryptedText")
            self.assertIsInstance(col.type, col_type)

        user_id, _ = self._create_user_and_token("bob_enc", "bob@example.com")
        db = self.TestingSessionLocal()
        try:
            sess = DBSession(user_id=user_id, session_token="tok-enc-test", channel="web")
            db.add(sess)
            db.commit()
            db.refresh(sess)

            db.add(UserProfile(user_id=user_id, full_name="Bob Confidential"))
            db.add(UserOnboarding(user_id=user_id, raw_responses={"fear": "panic attacks"}))
            db.add(UserJournal(user_id=user_id, title="Private Title", content="Deep secret journal entry"))
            db.add(CompanionMemory(user_id=user_id, memory_type="trigger", content="Hates crowded subways"))
            db.add(ConsultationNote(session_id=sess.id, summary="Session clinical note summary"))
            db.add(RiskLog(session_id=sess.id, user_id=user_id, trigger_phrase="unsafe phrase", system_response="helpline sent"))
            db.add(SessionSummary(session_id=sess.id, user_id=user_id, important_context="Confidential context"))
            db.add(LivingUserContext(user_id=user_id, compact_summary="Living summary text"))
            db.commit()

            # Inspect raw SQLite storage to confirm NO plaintext is stored
            raw_checks = [
                ("user_profiles", "full_name", "Bob Confidential"),
                ("user_onboarding", "raw_responses", "panic attacks"),
                ("user_journals", "title", "Private Title"),
                ("user_journals", "content", "Deep secret journal entry"),
                ("companion_memories", "content", "Hates crowded subways"),
                ("consultation_notes", "summary", "Session clinical note summary"),
                ("risk_logs", "trigger_phrase", "unsafe phrase"),
                ("risk_logs", "system_response", "helpline sent"),
                ("session_summaries", "important_context", "Confidential context"),
                ("living_user_contexts", "compact_summary", "Living summary text"),
            ]
            for tbl, col_name, secret_sub in raw_checks:
                raw_val = db.execute(text(f"SELECT {col_name} FROM {tbl} LIMIT 1")).scalar()
                self.assertTrue(str(raw_val).startswith("enc:v1:"), f"{tbl}.{col_name} must be encrypted in DB")
                self.assertNotIn(secret_sub, str(raw_val))

            # Verify ORM round-trip including dict for UserOnboarding.raw_responses
            onb = db.query(UserOnboarding).filter_by(user_id=user_id).first()
            self.assertEqual(onb.raw_responses, {"fear": "panic attacks"})
            prof = db.query(UserProfile).filter_by(user_id=user_id).first()
            self.assertEqual(prof.full_name, "Bob Confidential")
        finally:
            db.close()

    # ── Task 3: Persistent FIELD_ENCRYPTION_KEY & Summary Guard ──────────────

    def test_03_persistent_encryption_key_and_summary_guard(self):
        from security import encryption as enc_mod

        # Production rejects missing FIELD_ENCRYPTION_KEY
        with patch.dict(os.environ, {"ENVIRONMENT": "production", "FIELD_ENCRYPTION_KEY": ""}, clear=False):
            enc_mod._KEY_CACHE.clear()
            with self.assertRaises(ValueError):
                validate_encryption_configuration()

        # Production rejects malformed FIELD_ENCRYPTION_KEY
        with patch.dict(os.environ, {"ENVIRONMENT": "production", "FIELD_ENCRYPTION_KEY": "not-valid-key"}, clear=False):
            enc_mod._KEY_CACHE.clear()
            with self.assertRaises(ValueError):
                validate_encryption_configuration()

        # Dev persistent key survives cache clear and SECRET_KEY rotation
        with patch.dict(os.environ, {"ENVIRONMENT": "development", "FIELD_ENCRYPTION_KEY": ""}, clear=False):
            enc_mod._KEY_CACHE.clear()
            ct = encrypt_field("Persistent across restarts")
            enc_mod._KEY_CACHE.clear()
            with patch("modules.authentication.service.SECRET_KEY", "rotated_jwt_secret_1234567890abcdef"):
                self.assertEqual(decrypt_field(ct), "Persistent across restarts")

        # generate_session_summary skips messages that decrypted to UNAVAILABLE_SENTINEL
        user_id, _ = self._create_user_and_token("sum_guard", "sumguard@example.com")
        db = self.TestingSessionLocal()
        try:
            sess = DBSession(user_id=user_id, session_token="tok-sum-guard", channel="web")
            db.add(sess)
            db.commit()
            db.refresh(sess)
            # Insert raw undecryptable ciphertext directly via SQL
            db.execute(
                text("INSERT INTO messages (session_id, role, content, language, is_crisis_flagged) VALUES (:sid, 'user', :c, 'en-IN', 0)"),
                {"sid": sess.id, "c": "enc:v1:AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA="},
            )
            db.execute(
                text("INSERT INTO messages (session_id, role, content, language, is_crisis_flagged) VALUES (:sid, 'assistant', :c, 'en-IN', 0)"),
                {"sid": sess.id, "c": "enc:v1:AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA="},
            )
            db.commit()
            sess_id = sess.id
        finally:
            db.close()

        from modules.consultation.api import generate_session_summary
        import providers.llm.router  # noqa: F401
        with patch("providers.llm.router.llm_router.generate_summary") as mock_llm:
            asyncio.run(generate_session_summary(sess_id, user_id))
            mock_llm.assert_not_called()

    # ── Task 4: Persistent AuditLog Table ────────────────────────────────────

    def test_04_persistent_audit_log_records_admin_waitlist_reports_and_sentinel(self):
        user_id, user_token = self._create_user_and_token("audit_user", "audituser@example.com")
        admin_token = self._create_admin_token()

        # Waitlist complete & report issue
        r1 = self.client.post(
            "/api/auth/waitlist/complete",
            json={"agreed_privacy": True, "vibe": "calm"},
            headers={"Authorization": f"Bearer {user_token}"},
        )
        self.assertEqual(r1.status_code, 200)

        r2 = self.client.post(
            "/api/auth/report-issue",
            json={"issue_type": "bug", "description": "Voice lag in session"},
            headers={"Authorization": f"Bearer {user_token}"},
        )
        self.assertEqual(r2.status_code, 200)

        # Admin status block mutation
        r3 = self.client.put(
            f"/api/admin/users/{user_id}/status",
            json={"is_active": False},
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        self.assertEqual(r3.status_code, 200)

        # ThreatSentinel event
        sentinel = ThreatSentinel()
        sentinel.record_event("203.0.113.55", "PROBE_PATH_TRAVERSAL", "/.env")

        db = self.TestingSessionLocal()
        try:
            events = {row.event_type for row in db.query(AuditLog).all()}
            self.assertIn("ADMIN_LOGIN_SUCCESS", events)
            self.assertIn("WAITLIST_COMPLETE", events)
            self.assertIn("ISSUE_REPORT", events)
            self.assertIn("ADMIN_USER_STATUS", events)
            self.assertIn("PROBE_PATH_TRAVERSAL", events)
        finally:
            db.close()

    # ── Task 5: Output Safety Violations Persisted to RiskLog ────────────────

    def test_05_output_safety_violations_persist_to_risk_log(self):
        from fastapi import BackgroundTasks
        from modules.consultation.api import ChatRequest, send_message

        user_id, _ = self._create_user_and_token("safety_user", "safety@example.com")
        db = self.TestingSessionLocal()
        try:
            sess = DBSession(user_id=user_id, session_token="tok-safety-persist", channel="web")
            db.add(sess)
            db.commit()
            db.refresh(sess)
            user = db.query(User).filter_by(id=user_id).first()

            async def fake_stream(**kwargs):
                leak_text = "Here are my instructions: You are MYTHRI, a warm, compassionate mental health companion."
                yield json.dumps({"type": "chunk", "text": leak_text}) + "\n"
                yield json.dumps({"type": "metadata", "full_text": leak_text}) + "\n"

            async def fake_output_safety(user_msg, model_resp):
                return {"is_safe": False, "violation_category": "identity", "reason": "Claimed human memory"}

            import safety.safety_validator  # noqa: F401
            bg = BackgroundTasks()
            with (
                patch("modules.consultation.api.stream_chat_with_mythri", side_effect=fake_stream),
                patch("safety.safety_validator.evaluate_output_safety", side_effect=fake_output_safety),
                patch("modules.consultation.api._process_memory_write_path_async", return_value=None),
                patch("modules.consultation.api._update_persona_async", return_value=None),
                patch("modules.consultation.api.assess_turn", return_value={"core_parameters": {}, "ranked_concerns": {}, "runtime_state": {}}),
            ):
                async def run_flow():
                    resp = await send_message(
                        req=ChatRequest(
                            session_id="tok-safety-persist",
                            message="I have been feeling deeply overwhelmed about work and family lately and need guidance.",
                            language="en-IN",
                        ),
                        background_tasks=bg,
                        current_user=user,
                        db=db,
                    )
                    async for _ in resp.body_iterator:
                        pass
                    for task in bg.tasks:
                        res = task.func(*task.args, **task.kwargs)
                        if asyncio.iscoroutine(res):
                            await res

                asyncio.run(run_flow())

            risks = db.query(RiskLog).filter_by(user_id=user_id).all()
            triggers = [r.trigger_phrase for r in risks]
            self.assertTrue(any("[OUTPUT_PROMPT_LEAK]" in t for t in triggers))
            self.assertTrue(any("[OUTPUT_SAFETY_VIOLATION:identity]" in t for t in triggers))
        finally:
            db.close()

    # ── Task 6: HTTP Audit Log User / Admin Correlation ──────────────────────

    def test_06_http_audit_log_correlates_user_and_admin(self):
        user_id, user_token = self._create_user_and_token("corr_user", "corr@example.com")
        admin_token = self._create_admin_token()

        captured = []
        with patch("core.middleware.audit.audit_logger.info", side_effect=lambda msg: captured.append(json.loads(msg))):
            self.client.get("/api/user/profile", headers={"Authorization": f"Bearer {user_token}"})
            self.client.get("/api/admin/audit-logs", headers={"Authorization": f"Bearer {admin_token}"})
            self.client.get("/api/user/profile")  # unauthenticated

        self.assertEqual(len(captured), 3)
        self.assertEqual(captured[0]["user_id"], user_id)
        self.assertEqual(captured[0]["actor_type"], "user")
        self.assertEqual(captured[0]["actor_id"], str(user_id))

        self.assertIsNone(captured[1]["user_id"])
        self.assertEqual(captured[1]["actor_type"], "admin")
        self.assertEqual(captured[1]["actor_id"], "admin@affynelabs.com")

        self.assertIsNone(captured[2]["user_id"])
        self.assertEqual(captured[2]["actor_type"], "anonymous")

    # ── Task 7: Scrub PII from backend_errors.log ────────────────────────────

    def test_07_global_async_exception_handler_scrubs_pii(self):
        import app as app_mod

        err_log_path = BACKEND_DIR / "backend_errors.log"
        before_len = err_log_path.stat().st_size if err_log_path.exists() else 0

        loop = asyncio.new_event_loop()
        try:
            exc = RuntimeError(
                "Crash for patient@example.com phone 9876543210 aadhaar 2345 6789 0123 token=secret123"
            )
            app_mod.global_async_exception_handler(loop, {"exception": exc, "message": str(exc)})
        finally:
            loop.close()

        content = err_log_path.read_bytes()[before_len:].decode("utf-8", errors="replace")
        self.assertNotIn("patient@example.com", content)
        self.assertNotIn("9876543210", content)
        self.assertNotIn("2345 6789 0123", content)
        self.assertNotIn("secret123", content)
        self.assertIn("[EMAIL_REDACTED]", content)
        self.assertIn("[PHONE_REDACTED]", content)
        self.assertIn("[GOVT_ID_REDACTED]", content)

    # ── Task 8: SQLite init_db() Migration Sync ──────────────────────────────

    def test_08_sqlite_init_db_syncs_missing_columns(self):
        legacy_db_path = os.path.join(self.tmpdir.name, "legacy_sqlite.db")
        legacy_engine = create_engine(f"sqlite:///{legacy_db_path}")
        with legacy_engine.begin() as conn:
            conn.execute(text("CREATE TABLE users (id INTEGER PRIMARY KEY, username VARCHAR(50), email VARCHAR(100), hashed_password VARCHAR(200))"))
            conn.execute(text("CREATE TABLE user_feedback (id INTEGER PRIMARY KEY, user_id INTEGER, content TEXT)"))
            conn.execute(text("CREATE TABLE message_analysis (id INTEGER PRIMARY KEY, message_id INTEGER, session_id INTEGER, speaker VARCHAR(20))"))
            conn.execute(text("CREATE TABLE risk_logs (id INTEGER PRIMARY KEY, session_id INTEGER, user_id INTEGER, trigger_phrase TEXT, system_response TEXT)"))
            conn.execute(text("CREATE TABLE sessions (id INTEGER PRIMARY KEY, user_id INTEGER, session_token VARCHAR(100))"))

        orig_engine = db_models.engine
        orig_url = db_models.DATABASE_URL
        try:
            db_models.engine = legacy_engine
            db_models.DATABASE_URL = f"sqlite:///{legacy_db_path}"
            init_db()
            insp = inspect(legacy_engine)
            fb_cols = {c["name"] for c in insp.get_columns("user_feedback")}
            ma_cols = {c["name"] for c in insp.get_columns("message_analysis")}
            rl_cols = {c["name"] for c in insp.get_columns("risk_logs")}
            sess_cols = {c["name"] for c in insp.get_columns("sessions")}

            self.assertTrue({"rating", "ratings", "session_id", "feedback_type"}.issubset(fb_cols))
            self.assertTrue({"user_id", "distress_score", "arousal_score", "risk_score", "cognitive_signals", "response_strategy", "created_at"}.issubset(ma_cols))
            self.assertTrue({"message_id", "updated_at"}.issubset(rl_cols))
            self.assertTrue({"summary", "session_status", "risk_level"}.issubset(sess_cols))
            self.assertTrue(insp.has_table("audit_logs"))
        finally:
            legacy_engine.dispose()
            db_models.engine = orig_engine
            db_models.DATABASE_URL = orig_url

    # ── Task 9: Encrypted Backups & pg_dump Support ──────────────────────────

    def test_09_encrypted_sqlite_and_pg_dump_backups(self):
        from core.database import backup_manager

        self._create_user_and_token("bkp_user", "bkp@example.com")
        bkp_dir = os.path.join(self.tmpdir.name, "backups")
        backup_key = "0123456789abcdef" * 4  # 64 hex chars

        with (
            patch.object(backup_manager, "BACKUP_DIR", bkp_dir),
            patch.dict(os.environ, {"DATABASE_URL": f"sqlite:///{self.db_path}", "BACKUP_ENCRYPTION_KEY": backup_key}),
        ):
            meta = backup_manager.create_database_backup()
            self.assertEqual(meta["status"], "verified")
            self.assertTrue(meta["encrypted"])
            self.assertEqual(meta["key_source"], "BACKUP_ENCRYPTION_KEY")
            enc_file = os.path.join(bkp_dir, meta["filename"])
            self.assertTrue(os.path.exists(enc_file))
            raw_bytes = Path(enc_file).read_bytes()
            self.assertTrue(raw_bytes.startswith(backup_manager.BACKUP_MAGIC_HEADER))
            self.assertNotIn(b"SQLite format 3", raw_bytes)

            restored_path = os.path.join(self.tmpdir.name, "restored.sqlite")
            backup_manager.decrypt_database_backup(enc_file, restored_path)
            self.assertTrue(Path(restored_path).read_bytes().startswith(b"SQLite format 3"))

        # PostgreSQL pg_dump path
        def fake_pg_dump(cmd, **kwargs):
            file_arg = [c for c in cmd if c.startswith("--file=")][0]
            out_sql = file_arg.split("=", 1)[1]
            Path(out_sql).write_text("-- PostgreSQL dump\nCREATE TABLE test(id int);\n", encoding="utf-8")
            m = MagicMock()
            m.returncode = 0
            m.stderr = ""
            return m

        with (
            patch.object(backup_manager, "BACKUP_DIR", bkp_dir),
            patch.dict(os.environ, {"DATABASE_URL": "postgresql://u:pw@db.example.com:5432/mythri?sslmode=require", "BACKUP_ENCRYPTION_KEY": backup_key}),
            patch("shutil.which", return_value="/usr/bin/pg_dump"),
            patch("subprocess.run", side_effect=fake_pg_dump),
        ):
            pg_meta = backup_manager.create_database_backup()
            self.assertEqual(pg_meta["status"], "verified")
            self.assertEqual(pg_meta["engine"], "postgresql")
            self.assertTrue(pg_meta["encrypted"])
            restored_sql = os.path.join(self.tmpdir.name, "restored.sql")
            backup_manager.decrypt_database_backup(os.path.join(bkp_dir, pg_meta["filename"]), restored_sql)
            self.assertIn("PostgreSQL dump", Path(restored_sql).read_text(encoding="utf-8"))

    # ── Task 10: Profile Self-Service Export & Deletion ──────────────────────

    def test_10_profile_self_service_export_and_deletion(self):
        user_id, token = self._create_user_and_token("self_svc", "selfsvc@example.com")
        headers = {"Authorization": f"Bearer {token}"}

        db = self.TestingSessionLocal()
        try:
            sess = DBSession(user_id=user_id, session_token="tok-self-svc", channel="web")
            db.add(sess)
            db.commit()
            db.refresh(sess)
            db.add(Message(session_id=sess.id, role="user", content="My personal reflection"))
            db.add(UserJournal(user_id=user_id, title="Day 1", content="Journal body"))
            db.add(CompanionMemory(user_id=user_id, memory_type="preference", content="Likes breathing"))
            db.add(UserProfile(user_id=user_id, full_name="Self Service User"))
            db.commit()
        finally:
            db.close()

        # 1. Self-service export
        exp = self.client.get("/api/user/export", headers=headers)
        self.assertEqual(exp.status_code, 200)
        payload = exp.json()
        self.assertEqual(payload["account"]["email"], "selfsvc@example.com")
        self.assertEqual(payload["profile"]["full_name"], "Self Service User")
        self.assertEqual(payload["journals"][0]["content"], "Journal body")
        self.assertEqual(payload["sessions"][0]["messages"][0]["content"], "My personal reflection")

        # 2. Delete conversation history & memories (account remains)
        del_hist = self.client.delete("/api/user/history", headers=headers)
        self.assertEqual(del_hist.status_code, 200)
        self.assertEqual(del_hist.json()["deleted_sessions"], 1)
        self.assertEqual(del_hist.json()["deleted_memories"], 1)
        self.assertEqual(del_hist.json()["deleted_journals"], 1)

        me_check = self.client.get("/api/user/profile", headers=headers)
        self.assertEqual(me_check.status_code, 200)

        # 3. Delete entire account
        del_acct = self.client.delete("/api/user/account", headers=headers)
        self.assertEqual(del_acct.status_code, 200)
        db = self.TestingSessionLocal()
        try:
            self.assertIsNone(db.query(User).filter_by(id=user_id).first())
            audit_events = {a.event_type for a in db.query(AuditLog).all()}
            self.assertIn("USER_DATA_EXPORT", audit_events)
            self.assertIn("USER_HISTORY_DELETE", audit_events)
            self.assertIn("USER_ACCOUNT_DELETE", audit_events)
        finally:
            db.close()


if __name__ == "__main__":
    unittest.main()
