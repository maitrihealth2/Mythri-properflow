use crate::exceptions::ProviderError;
use futures::Stream;
use reqwest::Client;
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::pin::Pin;
use std::time::Duration;

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ChatMessage {
    pub role: String,
    pub content: String,
}

#[derive(Debug, Clone)]
pub struct LlmRouter {
    sarvam_api_key: String,
    nvidia_api_key: String,
    http: Client,
}

impl LlmRouter {
    pub fn new(sarvam_api_key: String, nvidia_api_key: String) -> Self {
        let http = Client::builder()
            .timeout(Duration::from_secs(60))
            .pool_max_idle_per_host(16)
            .build()
            .expect("reqwest client");
        Self {
            sarvam_api_key,
            nvidia_api_key,
            http,
        }
    }

    pub fn strip_think_tags(text: &str) -> String {
        let mut out = text.to_string();
        while let Some(start) = out.find("<think>") {
            if let Some(end) = out[start..].find("</think>") {
                out.replace_range(start..start + end + "</think>".len(), "");
            } else {
                out.truncate(start);
                break;
            }
        }
        out.trim().to_string()
    }

    /// Foreground chat completion via Sarvam `sarvam-105b-conversations`
    pub async fn generate_sarvam(
        &self,
        messages: &[ChatMessage],
        temperature: f32,
        max_tokens: u32,
    ) -> Result<String, ProviderError> {
        if self.sarvam_api_key.is_empty() {
            return Err(ProviderError::Configuration("SARVAM_API_KEY missing".into()));
        }

        let resp = self
            .http
            .post("https://api.sarvam.ai/v1/chat/completions")
            .header("Authorization", format!("Bearer {}", self.sarvam_api_key))
            .json(&json!({
                "model": "sarvam-105b-conversations",
                "messages": messages,
                "temperature": temperature,
                "max_tokens": max_tokens,
                "stream": false
            }))
            .send()
            .await?;

        if !resp.status().is_success() {
            let status = resp.status().as_u16();
            let text = resp.text().await.unwrap_or_default();
            return Err(ProviderError::Server(status, text));
        }

        let body: Value = resp.json().await?;
        let content = body["choices"][0]["message"]["content"]
            .as_str()
            .unwrap_or("")
            .to_string();
        let cleaned = Self::strip_think_tags(&content);
        if cleaned.is_empty() {
            return Err(ProviderError::EmptyResponse);
        }
        Ok(cleaned)
    }

    /// Streaming Sarvam SSE tokens with `<think>...</think>` filtering
    pub async fn stream_sarvam(
        &self,
        messages: &[ChatMessage],
        temperature: f32,
        max_tokens: u32,
    ) -> Result<Pin<Box<dyn Stream<Item = Result<String, ProviderError>> + Send>>, ProviderError>
    {
        if self.sarvam_api_key.is_empty() {
            return Err(ProviderError::Configuration("SARVAM_API_KEY missing".into()));
        }

        let resp = self
            .http
            .post("https://api.sarvam.ai/v1/chat/completions")
            .header("Authorization", format!("Bearer {}", self.sarvam_api_key))
            .json(&json!({
                "model": "sarvam-105b-conversations",
                "messages": messages,
                "temperature": temperature,
                "max_tokens": max_tokens,
                "stream": true
            }))
            .send()
            .await?;

        if !resp.status().is_success() {
            let status = resp.status().as_u16();
            let text = resp.text().await.unwrap_or_default();
            return Err(ProviderError::Server(status, text));
        }

        let stream = async_stream_sse(resp);
        Ok(Box::pin(stream))
    }

    /// Background summary/synthesis via NVIDIA NIM with automatic Sarvam fallback
    pub async fn generate_summary(
        &self,
        messages: &[ChatMessage],
        max_tokens: u32,
    ) -> Result<String, ProviderError> {
        if !self.nvidia_api_key.is_empty() {
            let nim_res = self
                .http
                .post("https://integrate.api.nvidia.com/v1/chat/completions")
                .header("Authorization", format!("Bearer {}", self.nvidia_api_key))
                .json(&json!({
                    "model": "google/diffusiongemma-26b-a4b-it",
                    "messages": messages,
                    "temperature": 0.2,
                    "max_tokens": max_tokens,
                    "stream": false
                }))
                .send()
                .await;

            if let Ok(resp) = nim_res {
                if resp.status().is_success() {
                    if let Ok(body) = resp.json::<Value>().await {
                        if let Some(content) = body["choices"][0]["message"]["content"].as_str() {
                            let cleaned = Self::strip_think_tags(content);
                            if !cleaned.is_empty() {
                                return Ok(cleaned);
                            }
                        }
                    }
                }
            }
            tracing::warn!("NVIDIA NIM summary failed or unavailable, falling back to Sarvam");
        }

        self.generate_sarvam(messages, 0.2, max_tokens).await
    }
}

fn async_stream_sse(
    resp: reqwest::Response,
) -> impl Stream<Item = Result<String, ProviderError>> + Send {
    use futures::StreamExt;

    let byte_stream = resp.bytes_stream();
    futures::stream::unfold(
        (byte_stream, String::new(), false),
        |(mut stream, mut line_buf, mut in_think)| async move {
            loop {
                if let Some(nl_pos) = line_buf.find('\n') {
                    let line = line_buf[..nl_pos].trim().to_string();
                    line_buf.drain(..=nl_pos);

                    if let Some(data) = line.strip_prefix("data: ") {
                        if data == "[DONE]" {
                            return None;
                        }
                        if let Ok(v) = serde_json::from_str::<Value>(data) {
                            if let Some(delta) = v["choices"][0]["delta"]["content"].as_str() {
                                let mut chunk = delta.to_string();
                                if chunk.contains("<think>") {
                                    in_think = true;
                                }
                                if in_think {
                                    if let Some(end_idx) = chunk.find("</think>") {
                                        in_think = false;
                                        chunk = chunk[end_idx + "</think>".len()..].to_string();
                                    } else {
                                        continue;
                                    }
                                }
                                if !chunk.is_empty() {
                                    return Some((Ok(chunk), (stream, line_buf, in_think)));
                                }
                            }
                        }
                    }
                    continue;
                }

                match stream.next().await {
                    Some(Ok(bytes)) => {
                        line_buf.push_str(&String::from_utf8_lossy(&bytes));
                    }
                    Some(Err(e)) => {
                        return Some((Err(ProviderError::Network(e)), (stream, line_buf, in_think)));
                    }
                    None => return None,
                }
            }
        },
    )
}
