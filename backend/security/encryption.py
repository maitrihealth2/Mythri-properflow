"""
Field-Level Encryption (FLE) for Sensitive Data (CRIT/HIGH Finding Remediation)
Uses AES-256-GCM authenticated encryption with unique nonces, versioned envelopes,
and automated dual-version key rotation support.
"""
import os
import json
import pathlib
import warnings
import base64
import secrets
from typing import Optional, Dict, List
from dotenv import load_dotenv
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives import hashes
from sqlalchemy.types import TypeDecorator, Text, String

_BACKEND_DIR = pathlib.Path(__file__).resolve().parent.parent
load_dotenv(_BACKEND_DIR / ".env")
load_dotenv(_BACKEND_DIR / ".env.local", override=True)

UNAVAILABLE_SENTINEL = "[ENCRYPTED_DATA_UNAVAILABLE]"
_DEV_KEY_FILE = _BACKEND_DIR / ".field_encryption_key.dev"
_KEY_CACHE: Dict[str, bytes] = {}


def _is_production() -> bool:
    return os.getenv("ENVIRONMENT", "").strip().lower() in ("production", "prod")


def _derive_key(secret_bytes: bytes, salt: bytes, info: bytes) -> bytes:
    hkdf = HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=salt,
        info=info,
    )
    return hkdf.derive(secret_bytes)


def _parse_key_material(raw_key: str, env_var_name: str) -> bytes:
    cleaned = raw_key.strip()
    if len(cleaned) == 64:
        try:
            return bytes.fromhex(cleaned)
        except ValueError as exc:
            raise ValueError(f"{env_var_name} looks like 64-char hex but is invalid.") from exc
    try:
        decoded = base64.b64decode(cleaned, validate=True)
        if len(decoded) == 32:
            return decoded
    except Exception:
        pass
    raise ValueError(
        f"CRITICAL SECURITY ERROR: {env_var_name} must be a 64-character hex string "
        "or a base64-encoded 32-byte key."
    )


def _load_or_create_dev_primary_key() -> bytes:
    """
    Loads or persists a local development key so SQLite/dev records remain
    decryptable across process restarts even when FIELD_ENCRYPTION_KEY is unset.
    """
    if _DEV_KEY_FILE.exists():
        raw = _DEV_KEY_FILE.read_text(encoding="utf-8").strip()
        if raw:
            return _parse_key_material(raw, str(_DEV_KEY_FILE.name))

    generated_hex = secrets.token_hex(32)
    _DEV_KEY_FILE.write_text(generated_hex + "\n", encoding="utf-8")
    try:
        os.chmod(_DEV_KEY_FILE, 0o600)
    except OSError:
        pass
    warnings.warn(
        "[SECURITY WARNING] FIELD_ENCRYPTION_KEY is not set. Generated persistent local dev key at "
        f"{_DEV_KEY_FILE.name}. Configure FIELD_ENCRYPTION_KEY explicitly in production!"
    )
    return bytes.fromhex(generated_hex)


def validate_encryption_configuration() -> None:
    """
    Enforces that FIELD_ENCRYPTION_KEY is configured and valid at startup.
    Fails fast in production if missing or malformed.
    """
    _KEY_CACHE.clear()
    get_encryption_key("v1")


def get_encryption_key(version: str = "v1") -> bytes:
    """
    Retrieves or derives the 256-bit encryption key for a given envelope version.
    Enforces a persistent FIELD_ENCRYPTION_KEY (never derived from ephemeral/JWT SECRET_KEY).
    Supports versioned key rotation (v1, v2, etc.).
    """
    global _KEY_CACHE
    if version in _KEY_CACHE:
        return _KEY_CACHE[version]

    # Check for version-specific key in environment (e.g. FIELD_ENCRYPTION_KEY_V2)
    env_var_name = f"FIELD_ENCRYPTION_KEY_{version.upper()}" if version != "v1" else "FIELD_ENCRYPTION_KEY"
    raw_env_key = os.getenv(env_var_name)

    if raw_env_key and raw_env_key.strip():
        _KEY_CACHE[version] = _parse_key_material(raw_env_key, env_var_name)
        return _KEY_CACHE[version]

    if version != "v1":
        # Derive versioned key deterministically from the persistent v1 primary key
        # (decoupled from SECRET_KEY so JWT rotations never break encrypted DB columns)
        primary_key = get_encryption_key("v1")
        salt = f"mythri-fle-salt-{version}".encode("utf-8")
        info = f"mythri-field-level-encryption-{version}".encode("utf-8")
        _KEY_CACHE[version] = _derive_key(primary_key, salt, info)
        return _KEY_CACHE[version]

    if _is_production():
        raise ValueError(
            "CRITICAL SECURITY ERROR: FIELD_ENCRYPTION_KEY must be explicitly configured in production! "
            "Set a persistent 64-char hex or 32-byte base64 FIELD_ENCRYPTION_KEY environment variable."
        )

    _KEY_CACHE["v1"] = _load_or_create_dev_primary_key()
    return _KEY_CACHE["v1"]


def _get_fallback_decryption_keys(version: str) -> List[bytes]:
    """
    Optional explicit previous-key support for zero-downtime key rotation
    (FIELD_ENCRYPTION_KEY_PREVIOUS or FIELD_ENCRYPTION_KEY_<VERSION>_PREVIOUS).
    """
    candidates: List[bytes] = []
    for env_name in (
        f"FIELD_ENCRYPTION_KEY_{version.upper()}_PREVIOUS",
        "FIELD_ENCRYPTION_KEY_PREVIOUS",
    ):
        raw = os.getenv(env_name)
        if raw and raw.strip():
            try:
                key = _parse_key_material(raw, env_name)
                if version != "v1" and env_name == "FIELD_ENCRYPTION_KEY_PREVIOUS":
                    key = _derive_key(
                        key,
                        f"mythri-fle-salt-{version}".encode("utf-8"),
                        f"mythri-field-level-encryption-{version}".encode("utf-8"),
                    )
                candidates.append(key)
            except ValueError:
                pass
    return candidates


def encrypt_field(plaintext: Optional[str], version: str = "v1") -> Optional[str]:
    """
    Encrypts a plaintext string using AES-256-GCM.
    Returns: 'enc:<version>:<base64(nonce_12b + ciphertext_tag)>'
    """
    if plaintext is None or plaintext == "":
        return plaintext

    # If already encrypted with the requested version, don't double-encrypt
    if isinstance(plaintext, str) and plaintext.startswith(f"enc:{version}:"):
        return plaintext

    key = get_encryption_key(version)
    aesgcm = AESGCM(key)
    nonce = secrets.token_bytes(12)  # Standard 96-bit nonce for AES-GCM
    data = plaintext.encode("utf-8")
    ciphertext = aesgcm.encrypt(nonce, data, None)

    packed = nonce + ciphertext
    encoded = base64.b64encode(packed).decode("ascii")
    return f"enc:{version}:{encoded}"


def decrypt_field(ciphertext: Optional[str]) -> Optional[str]:
    """
    Decrypts an AES-256-GCM envelope string supporting multiple key versions
    and optional previous rotation keys.
    Gracefully handles unencrypted legacy records by returning them as-is.
    """
    if ciphertext is None or ciphertext == "":
        return ciphertext

    if not isinstance(ciphertext, str) or not ciphertext.startswith("enc:"):
        # Legacy or plaintext record — return as is
        return ciphertext

    try:
        parts = ciphertext.split(":", 2)
        if len(parts) != 3:
            return ciphertext

        version = parts[1]
        encoded = parts[2]
        packed = base64.b64decode(encoded)
        if len(packed) < 28:  # 12b nonce + 16b tag min
            return ciphertext

        nonce = packed[:12]
        ct = packed[12:]
        keys_to_try = [get_encryption_key(version)] + _get_fallback_decryption_keys(version)
        last_err: Optional[Exception] = None
        for key in keys_to_try:
            try:
                decrypted = AESGCM(key).decrypt(nonce, ct, None)
                return decrypted.decode("utf-8")
            except Exception as exc:
                last_err = exc
        raise last_err or ValueError("Decryption failed")
    except Exception as e:
        print(f"[FLE_DECRYPT_ERROR] Could not decrypt field: {e}")
        return UNAVAILABLE_SENTINEL


def is_encrypted_data_unavailable(value: Optional[str]) -> bool:
    """Returns True if value is or contains the FLE decryption-failure sentinel."""
    return isinstance(value, str) and UNAVAILABLE_SENTINEL in value


def reencrypt_field(ciphertext: Optional[str], target_version: str = "v2") -> Optional[str]:
    """
    Re-encrypts a ciphertext from its current key version to target_version.
    Used for automated key rotation batches.
    """
    if not ciphertext or not isinstance(ciphertext, str) or not ciphertext.startswith("enc:"):
        return ciphertext
    plaintext = decrypt_field(ciphertext)
    if plaintext and plaintext != UNAVAILABLE_SENTINEL:
        return encrypt_field(plaintext, version=target_version)
    return ciphertext


class EncryptedText(TypeDecorator):
    """
    SQLAlchemy column type for transparent Field-Level Encryption on Text fields.
    Encrypts on write (bind param) and decrypts on read (result value).
    """
    impl = Text
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is not None:
            return encrypt_field(str(value))
        return value

    def process_result_value(self, value, dialect):
        if value is not None:
            return decrypt_field(value)
        return value


class EncryptedJSON(EncryptedText):
    """
    SQLAlchemy column type for transparent Field-Level Encryption on JSON-structured values.
    Subclasses EncryptedText (stored as encrypted Text) while preserving dict/list round-trips.
    """
    impl = Text
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        if isinstance(value, str):
            return encrypt_field(value)
        return encrypt_field(json.dumps(value, ensure_ascii=False, default=str))

    def process_result_value(self, value, dialect):
        if value is None:
            return None
        decrypted = decrypt_field(value)
        if decrypted is None or decrypted == "" or decrypted == UNAVAILABLE_SENTINEL:
            return None if decrypted == UNAVAILABLE_SENTINEL else decrypted
        try:
            return json.loads(decrypted)
        except Exception:
            return decrypted


class EncryptedString(TypeDecorator):
    """
    SQLAlchemy column type for transparent Field-Level Encryption on String fields.
    """
    impl = String
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is not None:
            return encrypt_field(str(value))
        return value

    def process_result_value(self, value, dialect):
        if value is not None:
            return decrypt_field(value)
        return value

