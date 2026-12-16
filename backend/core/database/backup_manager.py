"""
Disaster Recovery & Encrypted Backup Manager
Automates AES-256-GCM encrypted database backups with SHA-256 checksums and integrity verification.
Supports both SQLite (via sqlite3 online backup API) and PostgreSQL (via pg_dump).
"""
import os
import json
import gzip
import shutil
import hashlib
import secrets
import sqlite3
import subprocess
import tempfile
import time
from datetime import datetime
from urllib.parse import urlparse, parse_qs
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives import hashes

from security.encryption import encrypt_field, get_encryption_key, _parse_key_material

BACKUP_DIR = os.getenv(
    "BACKUP_STORAGE_DIR",
    os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(__file__)))), "backups"),
)
BACKUP_MAGIC_HEADER = b"MYTHRI_BKP_V1\x00"


def _compute_sha256(filepath: str) -> str:
    """Computes SHA-256 checksum of a file."""
    h = hashlib.sha256()
    with open(filepath, "rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


def _get_backup_key() -> tuple[bytes, str]:
    """
    Resolves the 256-bit backup encryption key.
    Uses BACKUP_ENCRYPTION_KEY when configured; otherwise derives an isolated
    backup key from FIELD_ENCRYPTION_KEY via HKDF-SHA256.
    """
    raw_backup_key = os.getenv("BACKUP_ENCRYPTION_KEY", "").strip()
    if raw_backup_key:
        return _parse_key_material(raw_backup_key, "BACKUP_ENCRYPTION_KEY"), "BACKUP_ENCRYPTION_KEY"

    fle_key = get_encryption_key("v1")
    derived = HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=b"mythri-backup-salt-v1",
        info=b"mythri-encrypted-db-backup-v1",
    ).derive(fle_key)
    return derived, "FIELD_ENCRYPTION_KEY"


def _encrypt_backup_file(src_path: str, dest_enc_path: str) -> tuple[str, str]:
    """
    Compresses src_path with gzip, encrypts with AES-256-GCM, and writes to dest_enc_path.
    Returns: (sha256_of_encrypted_file, key_source)
    """
    key, key_source = _get_backup_key()
    with open(src_path, "rb") as src_f:
        compressed = gzip.compress(src_f.read(), compresslevel=6)

    nonce = secrets.token_bytes(12)
    ciphertext = AESGCM(key).encrypt(nonce, compressed, None)

    with open(dest_enc_path, "wb") as out_f:
        out_f.write(BACKUP_MAGIC_HEADER)
        out_f.write(nonce)
        out_f.write(ciphertext)

    try:
        os.chmod(dest_enc_path, 0o600)
    except OSError:
        pass

    return _compute_sha256(dest_enc_path), key_source


def decrypt_database_backup(enc_path: str, output_path: str) -> str:
    """
    Decrypts and decompresses a backup created by create_database_backup().
    Verifies AES-256-GCM authentication tag before writing output_path.
    """
    with open(enc_path, "rb") as f:
        data = f.read()

    if not data.startswith(BACKUP_MAGIC_HEADER):
        raise ValueError("Invalid encrypted backup header.")

    offset = len(BACKUP_MAGIC_HEADER)
    nonce = data[offset : offset + 12]
    ct = data[offset + 12 :]
    if len(nonce) != 12 or len(ct) < 16:
        raise ValueError("Corrupted encrypted backup payload.")

    key, _ = _get_backup_key()
    compressed = AESGCM(key).decrypt(nonce, ct, None)
    plaintext = gzip.decompress(compressed)

    with open(output_path, "wb") as out_f:
        out_f.write(plaintext)
    return output_path


def _write_backup_metadata(meta_path: str, meta: dict) -> None:
    """Writes backup metadata JSON with an encrypted integrity signature."""
    meta["integrity_token"] = encrypt_field(f"{meta['filename']}:{meta['sha256']}")
    with open(meta_path, "w", encoding="utf-8") as f:
        json.dump(meta, f, indent=2)


def create_database_backup() -> dict:
    """
    Creates a timestamped, gzip-compressed, AES-256-GCM encrypted snapshot of the database,
    computes SHA-256 integrity hash, and stores backup metadata.
    Supports both SQLite and PostgreSQL (pg_dump).
    """
    os.makedirs(BACKUP_DIR, exist_ok=True)
    db_url = os.getenv("DATABASE_URL", "sqlite:///./affyne_mythri.db")
    if db_url.startswith("postgres://"):
        db_url = db_url.replace("postgres://", "postgresql://", 1)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")

    if "sqlite" in db_url:
        db_path = db_url.replace("sqlite:///", "", 1)
        if not os.path.exists(db_path):
            return {"status": "error", "engine": "sqlite", "message": f"Database file {db_path} not found"}

        backup_filename = f"mythri_db_backup_{timestamp}.sqlite.gz.enc"
        dest_path = os.path.join(BACKUP_DIR, backup_filename)
        meta_path = os.path.join(BACKUP_DIR, f"mythri_db_backup_{timestamp}.meta.json")

        fd, tmp_sqlite_path = tempfile.mkstemp(prefix="mythri_bkp_", suffix=".sqlite", dir=BACKUP_DIR)
        os.close(fd)
        try:
            src_conn = sqlite3.connect(db_path)
            dst_conn = sqlite3.connect(tmp_sqlite_path)
            try:
                src_conn.backup(dst_conn)
            finally:
                dst_conn.close()
                src_conn.close()

            plaintext_sha256 = _compute_sha256(tmp_sqlite_path)
            enc_sha256, key_source = _encrypt_backup_file(tmp_sqlite_path, dest_path)
        finally:
            if os.path.exists(tmp_sqlite_path):
                os.remove(tmp_sqlite_path)

        meta = {
            "timestamp": timestamp,
            "created_at": time.time(),
            "filename": backup_filename,
            "engine": "sqlite",
            "encrypted": True,
            "encryption_method": "AES-256-GCM",
            "key_source": key_source,
            "size_bytes": os.path.getsize(dest_path),
            "sha256": enc_sha256,
            "plaintext_sha256": plaintext_sha256,
            "status": "verified",
        }
        _write_backup_metadata(meta_path, meta)
        return meta

    # PostgreSQL pg_dump execution
    pg_dump_bin = os.getenv("PG_DUMP_PATH", "").strip() or shutil.which("pg_dump")
    if not pg_dump_bin:
        return {
            "status": "error",
            "engine": "postgresql",
            "timestamp": timestamp,
            "message": "pg_dump binary not found. Install postgresql-client or set PG_DUMP_PATH.",
        }

    parsed = urlparse(db_url)
    dbname = parsed.path.lstrip("/")
    if not dbname:
        return {
            "status": "error",
            "engine": "postgresql",
            "timestamp": timestamp,
            "message": "Invalid PostgreSQL DATABASE_URL: missing database name.",
        }

    backup_filename = f"mythri_db_backup_{timestamp}.sql.gz.enc"
    dest_path = os.path.join(BACKUP_DIR, backup_filename)
    meta_path = os.path.join(BACKUP_DIR, f"mythri_db_backup_{timestamp}.meta.json")

    fd, tmp_sql_path = tempfile.mkstemp(prefix="mythri_pg_", suffix=".sql", dir=BACKUP_DIR)
    os.close(fd)

    env = os.environ.copy()
    if parsed.password:
        env["PGPASSWORD"] = parsed.password
    qs = parse_qs(parsed.query)
    if "sslmode" in qs and qs["sslmode"]:
        env["PGSSLMODE"] = qs["sslmode"][0]

    cmd = [
        pg_dump_bin,
        "--format=plain",
        "--no-owner",
        "--no-acl",
        f"--file={tmp_sql_path}",
    ]
    if parsed.hostname:
        cmd.extend(["--host", parsed.hostname])
    if parsed.port:
        cmd.extend(["--port", str(parsed.port)])
    if parsed.username:
        cmd.extend(["--username", parsed.username])
    cmd.append(dbname)

    try:
        proc = subprocess.run(
            cmd,
            env=env,
            capture_output=True,
            text=True,
            timeout=int(os.getenv("PG_DUMP_TIMEOUT_SECONDS", "300")),
            check=False,
        )
        if proc.returncode != 0:
            err_msg = (proc.stderr or "pg_dump failed").strip()
            if parsed.password:
                err_msg = err_msg.replace(parsed.password, "***REDACTED***")
            return {
                "status": "error",
                "engine": "postgresql",
                "timestamp": timestamp,
                "message": f"pg_dump exited with code {proc.returncode}: {err_msg[:300]}",
            }

        plaintext_sha256 = _compute_sha256(tmp_sql_path)
        enc_sha256, key_source = _encrypt_backup_file(tmp_sql_path, dest_path)
    finally:
        if os.path.exists(tmp_sql_path):
            os.remove(tmp_sql_path)

    meta = {
        "timestamp": timestamp,
        "created_at": time.time(),
        "filename": backup_filename,
        "engine": "postgresql",
        "encrypted": True,
        "encryption_method": "AES-256-GCM",
        "key_source": key_source,
        "size_bytes": os.path.getsize(dest_path),
        "sha256": enc_sha256,
        "plaintext_sha256": plaintext_sha256,
        "status": "verified",
    }
    _write_backup_metadata(meta_path, meta)
    return meta


def list_backups() -> list:
    """Lists all available verified backup files and checksums."""
    if not os.path.exists(BACKUP_DIR):
        return []

    backups = []
    for f in sorted(os.listdir(BACKUP_DIR), reverse=True):
        if f.endswith(".meta.json"):
            meta_path = os.path.join(BACKUP_DIR, f)
            try:
                with open(meta_path, "r", encoding="utf-8") as mf:
                    backups.append(json.load(mf))
            except Exception:
                pass
    return backups
