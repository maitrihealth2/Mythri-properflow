use aes_gcm::{
    aead::{Aead, KeyInit},
    Aes256Gcm, Nonce,
};
use base64::{engine::general_purpose::STANDARD as BASE64, Engine as _};
use dashmap::DashMap;
use hkdf::Hkdf;
use rand::RngCore;
use sha2::Sha256;
use std::sync::LazyLock;

static KEY_CACHE: LazyLock<DashMap<String, [u8; 32]>> = LazyLock::new(DashMap::new);

fn derive_key(secret_str: &str, salt: &[u8], info: &[u8]) -> [u8; 32] {
    let hk = Hkdf::<Sha256>::new(Some(salt), secret_str.as_bytes());
    let mut okm = [0u8; 32];
    hk.expand(info, &mut okm)
        .expect("HKDF expand with 32 bytes should never fail");
    okm
}

/// Retrieves or derives the 256-bit encryption key for a given envelope version.
/// Matches Python's `get_encryption_key(version)` byte-for-byte.
pub fn get_encryption_key(version: &str, secret_key_fallback: &str) -> [u8; 32] {
    if let Some(cached) = KEY_CACHE.get(version) {
        return *cached;
    }

    let env_var_name = if version == "v1" {
        "FIELD_ENCRYPTION_KEY".to_string()
    } else {
        format!("FIELD_ENCRYPTION_KEY_{}", version.to_uppercase())
    };

    if let Ok(raw_env_key) = std::env::var(&env_var_name) {
        if raw_env_key.len() == 64 {
            if let Ok(bytes) = hex::decode(&raw_env_key) {
                if bytes.len() == 32 {
                    let mut arr = [0u8; 32];
                    arr.copy_from_slice(&bytes);
                    KEY_CACHE.insert(version.to_string(), arr);
                    return arr;
                }
            }
        }
        if let Ok(decoded) = BASE64.decode(&raw_env_key) {
            if decoded.len() == 32 {
                let mut arr = [0u8; 32];
                arr.copy_from_slice(&decoded);
                KEY_CACHE.insert(version.to_string(), arr);
                return arr;
            }
        }
    }

    let salt = format!("mythri-fle-salt-{version}");
    let info = format!("mythri-field-level-encryption-{version}");
    let key = derive_key(secret_key_fallback, salt.as_bytes(), info.as_bytes());
    KEY_CACHE.insert(version.to_string(), key);
    key
}

/// Encrypts a plaintext string using AES-256-GCM.
/// Returns `enc:<version>:<base64(nonce_12b + ciphertext_tag)>`.
pub fn encrypt_field(plaintext: &str, version: &str, secret_key_fallback: &str) -> String {
    if plaintext.is_empty() {
        return String::new();
    }
    let prefix = format!("enc:{version}:");
    if plaintext.starts_with(&prefix) {
        return plaintext.to_string();
    }

    let key = get_encryption_key(version, secret_key_fallback);
    let cipher = Aes256Gcm::new_from_slice(&key).expect("256-bit key");
    let mut nonce_bytes = [0u8; 12];
    rand::thread_rng().fill_bytes(&mut nonce_bytes);
    let nonce = Nonce::from_slice(&nonce_bytes);

    let ciphertext = cipher
        .encrypt(nonce, plaintext.as_bytes())
        .expect("AES-GCM encryption");

    let mut packed = Vec::with_capacity(12 + ciphertext.len());
    packed.extend_from_slice(&nonce_bytes);
    packed.extend_from_slice(&ciphertext);

    format!("enc:{version}:{}", BASE64.encode(&packed))
}

/// Decrypts an AES-256-GCM envelope string supporting multiple key versions.
/// Gracefully handles unencrypted legacy records by returning them as-is.
pub fn decrypt_field(ciphertext: &str, secret_key_fallback: &str) -> String {
    if ciphertext.is_empty() || !ciphertext.starts_with("enc:") {
        return ciphertext.to_string();
    }

    let parts: Vec<&str> = ciphertext.splitn(3, ':').collect();
    if parts.len() != 3 {
        return ciphertext.to_string();
    }

    let version = parts[1];
    let encoded = parts[2];

    let Ok(packed) = BASE64.decode(encoded) else {
        return "[ENCRYPTED_DATA_UNAVAILABLE]".to_string();
    };
    if packed.len() < 28 {
        return ciphertext.to_string();
    }

    let (nonce_bytes, ct) = packed.split_at(12);
    let key = get_encryption_key(version, secret_key_fallback);
    let cipher = Aes256Gcm::new_from_slice(&key).expect("256-bit key");
    let nonce = Nonce::from_slice(nonce_bytes);

    match cipher.decrypt(nonce, ct) {
        Ok(plaintext) => String::from_utf8(plaintext)
            .unwrap_or_else(|_| "[ENCRYPTED_DATA_UNAVAILABLE]".to_string()),
        Err(e) => {
            tracing::error!("[FLE_DECRYPT_ERROR] Could not decrypt field: {e}");
            "[ENCRYPTED_DATA_UNAVAILABLE]".to_string()
        }
    }
}

/// Re-encrypts a ciphertext from its current key version to `target_version`.
pub fn reencrypt_field(
    ciphertext: &str,
    target_version: &str,
    secret_key_fallback: &str,
) -> String {
    if ciphertext.is_empty() || !ciphertext.starts_with("enc:") {
        return ciphertext.to_string();
    }
    let plaintext = decrypt_field(ciphertext, secret_key_fallback);
    if !plaintext.is_empty() && plaintext != "[ENCRYPTED_DATA_UNAVAILABLE]" {
        return encrypt_field(&plaintext, target_version, secret_key_fallback);
    }
    ciphertext.to_string()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn roundtrip_and_legacy_passthrough() {
        let secret = "test-secret-key-for-mythri";
        let plain = "Sensitive user journal entry";
        let enc = encrypt_field(plain, "v1", secret);
        assert!(enc.starts_with("enc:v1:"));
        assert_eq!(decrypt_field(&enc, secret), plain);

        // Legacy plaintext passthrough
        assert_eq!(decrypt_field("legacy plain", secret), "legacy plain");

        // Key rotation
        let rotated = reencrypt_field(&enc, "v2", secret);
        assert!(rotated.starts_with("enc:v2:"));
        assert_eq!(decrypt_field(&rotated, secret), plain);
    }
}
