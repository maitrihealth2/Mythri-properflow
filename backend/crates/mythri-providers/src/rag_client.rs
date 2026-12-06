use crate::exceptions::ProviderError;
use reqwest::Client;
use serde::{Deserialize, Serialize};
use serde_json::Value;
use std::time::Duration;

#[derive(Debug, Clone)]
pub struct RagSidecarClient {
    base_url: String,
    http: Client,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct EmotionResult {
    pub primary_emotion: String,
    pub confidence: f64,
    pub all_emotions: Value,
    pub is_heuristic: bool,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct PatternAnalysisResult {
    pub prompt_block: String,
    pub absolutism_score: f64,
}

impl RagSidecarClient {
    pub fn new(base_url: String) -> Self {
        let http = Client::builder()
            .timeout(Duration::from_secs(20))
            .build()
            .expect("rag client");
        Self { base_url, http }
    }

    pub async fn health(&self) -> bool {
        let url = format!("{}/health", self.base_url);
        matches!(self.http.get(url).send().await, Ok(r) if r.status().is_success())
    }

    pub async fn retrieve_context(&self, query: &str, n_results: usize) -> Result<String, ProviderError> {
        let url = format!("{}/internal/rag/retrieve", self.base_url);
        let resp = self
            .http
            .post(url)
            .json(&serde_json::json!({ "query": query, "n_results": n_results }))
            .send()
            .await?;
        let v: Value = resp.json().await?;
        Ok(v["context"].as_str().unwrap_or("").to_string())
    }

    pub async fn detect_emotion(&self, text: &str) -> Result<EmotionResult, ProviderError> {
        let url = format!("{}/internal/brain/emotion", self.base_url);
        let resp = self
            .http
            .post(url)
            .json(&serde_json::json!({ "text": text }))
            .send()
            .await?;
        Ok(resp.json().await?)
    }

    pub async fn analyze_patterns(&self, text: &str, history: &[String]) -> Result<PatternAnalysisResult, ProviderError> {
        let url = format!("{}/internal/brain/patterns", self.base_url);
        let resp = self
            .http
            .post(url)
            .json(&serde_json::json!({ "text": text, "history": history }))
            .send()
            .await?;
        Ok(resp.json().await?)
    }

    pub async fn assess_turn(&self, payload: Value) -> Result<Value, ProviderError> {
        let url = format!("{}/internal/brain/assess", self.base_url);
        let resp = self.http.post(url).json(&payload).send().await?;
        Ok(resp.json().await?)
    }
}
