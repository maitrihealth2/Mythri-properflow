use serde::{Deserialize, Serialize};

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct UserState {
    #[serde(default = "default_neutral")]
    pub emotion: String,
    #[serde(default)]
    pub intensity: f64,
    #[serde(default)]
    pub distress: f64,
    #[serde(default = "default_intent")]
    pub intent: String,
    #[serde(default)]
    pub arousal: f64,
    #[serde(default)]
    pub sensitivity: f64,
    #[serde(default = "default_engagement")]
    pub engagement: f64,
    #[serde(default)]
    pub concern: String,
    #[serde(default = "default_low")]
    pub risk_level: String,
    #[serde(default)]
    pub risk_score: f64,
}

fn default_neutral() -> String {
    "neutral".to_string()
}
fn default_intent() -> String {
    "sharing".to_string()
}
fn default_engagement() -> f64 {
    0.5
}
fn default_low() -> String {
    "low".to_string()
}

impl Default for UserState {
    fn default() -> Self {
        Self {
            emotion: default_neutral(),
            intensity: 0.0,
            distress: 0.0,
            intent: default_intent(),
            arousal: 0.0,
            sensitivity: 0.0,
            engagement: default_engagement(),
            concern: String::new(),
            risk_level: default_low(),
            risk_score: 0.0,
        }
    }
}

pub struct StateExtractor;

impl StateExtractor {
    pub fn extract_state(raw_json: &serde_json::Value) -> UserState {
        serde_json::from_value(raw_json.clone()).unwrap_or_default()
    }
}
