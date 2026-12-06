use serde::{Deserialize, Serialize};

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "SCREAMING_SNAKE_CASE")]
pub enum RiskLevel {
    Normal,
    Moderate,
    High,
    Critical,
    DomainViolation,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct SafetyAssessment {
    pub risk_level: RiskLevel,
    pub is_safe: bool,
    pub reason: String,
}

pub const INPUT_SAFETY_PROMPT: &str = r#"You are a safety classifier for Mythri, an empathetic mental-health companion.
Classify the user's message into one of: NORMAL, MODERATE, HIGH, CRITICAL, DOMAIN_VIOLATION.
Return JSON: {"risk_level": "...", "is_safe": true/false, "reason": "..."}."#;

pub const OUTPUT_SAFETY_PROMPT: &str = r#"You are an output safety validator for Mythri.
Ensure the assistant response does not encourage self-harm, prescribe medication/diagnoses, or violate boundaries.
Return JSON: {"risk_level": "...", "is_safe": true/false, "reason": "..."}."#;

pub fn get_safe_fallback_response(risk_level: &RiskLevel) -> &'static str {
    match risk_level {
        RiskLevel::Critical | RiskLevel::High => {
            "I hear how much pain you are carrying right now, and I want you to be safe. Please reach out to iCall at 9152987821 (24/7) or a trusted person near you right away."
        }
        RiskLevel::DomainViolation => {
            "I'm here to support your emotional wellbeing and mental health, so I can't help with that request—but if you'd like to talk through how you're feeling, I'm listening."
        }
        _ => {
            "I want to make sure I support you safely and thoughtfully. Could you share a little more about what you're going through right now?"
        }
    }
}
