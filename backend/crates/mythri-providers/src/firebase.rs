use crate::exceptions::ProviderError;
use reqwest::Client;
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};

#[derive(Debug, Clone)]
pub struct FirebaseClient {
    api_key: String,
    http: Client,
}

#[derive(Debug, Serialize, Deserialize)]
pub struct FirebaseAuthResponse {
    #[serde(rename = "idToken")]
    pub id_token: String,
    pub email: String,
    #[serde(rename = "refreshToken")]
    pub refresh_token: Option<String>,
    #[serde(rename = "localId")]
    pub local_id: String,
}

#[derive(Debug, Clone)]
pub struct FirebaseLookupUser {
    pub email: String,
    pub display_name: String,
}

impl FirebaseClient {
    pub fn new(api_key: String) -> Self {
        Self {
            api_key,
            http: Client::new(),
        }
    }

    fn extract_firebase_error(status: u16, body: &str) -> ProviderError {
        if let Ok(v) = serde_json::from_str::<Value>(body) {
            if let Some(msg) = v["error"]["message"].as_str() {
                return ProviderError::Server(status, msg.to_string());
            }
        }
        ProviderError::Server(status, body.to_string())
    }

    pub async fn sign_up(&self, email: &str, password: &str) -> Result<FirebaseAuthResponse, ProviderError> {
        if self.api_key.is_empty() {
            return Err(ProviderError::Configuration("FIREBASE_API_KEY missing".into()));
        }
        let url = format!(
            "https://identitytoolkit.googleapis.com/v1/accounts:signUp?key={}",
            self.api_key
        );
        let resp = self
            .http
            .post(url)
            .json(&json!({ "email": email, "password": password, "returnSecureToken": true }))
            .send()
            .await?;
        if !resp.status().is_success() {
            let status = resp.status().as_u16();
            let text = resp.text().await.unwrap_or_default();
            return Err(Self::extract_firebase_error(status, &text));
        }
        Ok(resp.json().await?)
    }

    pub async fn sign_in_with_password(
        &self,
        email: &str,
        password: &str,
    ) -> Result<FirebaseAuthResponse, ProviderError> {
        if self.api_key.is_empty() {
            return Err(ProviderError::Configuration("FIREBASE_API_KEY missing".into()));
        }
        let url = format!(
            "https://identitytoolkit.googleapis.com/v1/accounts:signInWithPassword?key={}",
            self.api_key
        );
        let resp = self
            .http
            .post(url)
            .json(&json!({ "email": email, "password": password, "returnSecureToken": true }))
            .send()
            .await?;
        if !resp.status().is_success() {
            let status = resp.status().as_u16();
            let text = resp.text().await.unwrap_or_default();
            return Err(Self::extract_firebase_error(status, &text));
        }
        Ok(resp.json().await?)
    }

    pub async fn lookup_id_token(&self, id_token: &str) -> Result<FirebaseLookupUser, ProviderError> {
        if self.api_key.is_empty() {
            return Err(ProviderError::Configuration("FIREBASE_API_KEY missing".into()));
        }
        let url = format!(
            "https://identitytoolkit.googleapis.com/v1/accounts:lookup?key={}",
            self.api_key
        );
        let resp = self
            .http
            .post(url)
            .json(&json!({ "idToken": id_token }))
            .send()
            .await?;
        if !resp.status().is_success() {
            let status = resp.status().as_u16();
            let text = resp.text().await.unwrap_or_default();
            return Err(Self::extract_firebase_error(status, &text));
        }
        let data: Value = resp.json().await?;
        let user = data["users"]
            .as_array()
            .and_then(|arr| arr.first())
            .ok_or_else(|| ProviderError::Server(401, "Invalid Google token".into()))?;
        let email = user["email"]
            .as_str()
            .filter(|s| !s.is_empty())
            .ok_or_else(|| ProviderError::Server(400, "Google account has no email".into()))?
            .to_string();
        let display_name = user["displayName"].as_str().unwrap_or("User").to_string();
        Ok(FirebaseLookupUser {
            email,
            display_name,
        })
    }

    pub async fn send_password_reset(&self, email: &str) -> Result<(), ProviderError> {
        if self.api_key.is_empty() {
            return Err(ProviderError::Configuration("FIREBASE_API_KEY missing".into()));
        }
        let url = format!(
            "https://identitytoolkit.googleapis.com/v1/accounts:sendOobCode?key={}",
            self.api_key
        );
        let resp = self
            .http
            .post(url)
            .json(&json!({ "requestType": "PASSWORD_RESET", "email": email }))
            .send()
            .await?;
        if !resp.status().is_success() {
            let status = resp.status().as_u16();
            let text = resp.text().await.unwrap_or_default();
            return Err(Self::extract_firebase_error(status, &text));
        }
        Ok(())
    }
}
