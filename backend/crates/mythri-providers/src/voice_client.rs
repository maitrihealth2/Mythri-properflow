use crate::exceptions::ProviderError;
use base64::{engine::general_purpose::STANDARD as BASE64, Engine as _};
use reqwest::{multipart, Client};
use serde_json::{json, Value};
use std::time::Duration;
use tokio::process::Command;

#[derive(Debug, Clone)]
pub struct VoiceClient {
    sarvam_api_key: String,
    http: Client,
}

impl VoiceClient {
    pub fn new(sarvam_api_key: String) -> Self {
        let http = Client::builder()
            .timeout(Duration::from_secs(45))
            .build()
            .expect("voice client");
        Self {
            sarvam_api_key,
            http,
        }
    }

    /// Converts uploaded audio bytes to 16kHz mono WAV via `ffmpeg`.
    pub async fn convert_to_wav(&self, input_bytes: &[u8], input_ext: &str) -> Result<Vec<u8>, ProviderError> {
        let tmp_dir = std::env::temp_dir();
        let id = uuid_simple();
        let in_path = tmp_dir.join(format!("mythri_in_{id}.{input_ext}"));
        let out_path = tmp_dir.join(format!("mythri_out_{id}.wav"));

        tokio::fs::write(&in_path, input_bytes)
            .await
            .map_err(|e| ProviderError::Stream(e.to_string()))?;

        let status = Command::new("ffmpeg")
            .args([
                "-y",
                "-i",
                &in_path.to_string_lossy(),
                "-ar",
                "16000",
                "-ac",
                "1",
                "-f",
                "wav",
                &out_path.to_string_lossy(),
            ])
            .output()
            .await
            .map_err(|e| ProviderError::Stream(format!("ffmpeg failed: {e}")))?;

        let _ = tokio::fs::remove_file(&in_path).await;
        if !status.status.success() {
            let _ = tokio::fs::remove_file(&out_path).await;
            return Err(ProviderError::Stream("ffmpeg conversion failed".into()));
        }

        let wav = tokio::fs::read(&out_path)
            .await
            .map_err(|e| ProviderError::Stream(e.to_string()))?;
        let _ = tokio::fs::remove_file(&out_path).await;
        Ok(wav)
    }

    /// Transcribes 16kHz WAV audio via Sarvam `saaras:v3`
    pub async fn transcribe_audio(&self, wav_bytes: Vec<u8>, language_code: &str) -> Result<String, ProviderError> {
        if self.sarvam_api_key.is_empty() {
            return Err(ProviderError::Configuration("SARVAM_API_KEY missing".into()));
        }

        let part = multipart::Part::bytes(wav_bytes)
            .file_name("audio.wav")
            .mime_str("audio/wav")
            .map_err(|e| ProviderError::Stream(e.to_string()))?;

        let form = multipart::Form::new()
            .part("file", part)
            .text("model", "saaras:v3")
            .text("language_code", language_code.to_string());

        let resp = self
            .http
            .post("https://api.sarvam.ai/speech-to-text")
            .header("api-subscription-key", &self.sarvam_api_key)
            .multipart(form)
            .send()
            .await?;

        if !resp.status().is_success() {
            let status = resp.status().as_u16();
            let text = resp.text().await.unwrap_or_default();
            return Err(ProviderError::Server(status, text));
        }

        let body: Value = resp.json().await?;
        Ok(body["transcript"].as_str().unwrap_or("").trim().to_string())
    }

    /// Synthesizes speech via Sarvam Bulbul TTS (`bulbul:v2`) returning raw WAV bytes
    pub async fn synthesize_speech(&self, text: &str, language_code: &str) -> Result<Vec<u8>, ProviderError> {
        if self.sarvam_api_key.is_empty() {
            return Err(ProviderError::Configuration("SARVAM_API_KEY missing".into()));
        }

        let resp = self
            .http
            .post("https://api.sarvam.ai/text-to-speech")
            .header("api-subscription-key", &self.sarvam_api_key)
            .json(&json!({
                "inputs": [text],
                "target_language_code": language_code,
                "speaker": "anushka",
                "model": "bulbul:v2",
                "enable_preprocessing": true
            }))
            .send()
            .await?;

        if !resp.status().is_success() {
            let status = resp.status().as_u16();
            let err_text = resp.text().await.unwrap_or_default();
            return Err(ProviderError::Server(status, err_text));
        }

        let body: Value = resp.json().await?;
        let b64 = body["audios"][0].as_str().unwrap_or("");
        BASE64
            .decode(b64)
            .map_err(|e| ProviderError::Stream(format!("Invalid TTS base64: {e}")))
    }
}

fn uuid_simple() -> String {
    use std::time::{SystemTime, UNIX_EPOCH};
    let ns = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap_or_default()
        .as_nanos();
    format!("{ns}")
}
