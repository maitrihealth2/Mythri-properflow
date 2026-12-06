use serde::{Deserialize, Serialize};
use serde_json::Value;

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct SupportDecision {
    pub mode: String,                  // TALK | PROPOSE_EXERCISE | GROUND | ESCALATE
    pub exercise_type: Option<String>, // GROUNDING | BREATHING | REFLECTION | BODY_SCAN
    pub reason: String,
    pub confidence: f64,
}

pub fn route(
    case_file: &Value,
    is_crisis: bool,
    exercise_state: &str,
    current_message: &str,
    current_emotion: &str,
) -> SupportDecision {
    if is_crisis {
        return SupportDecision {
            mode: "ESCALATE".to_string(),
            exercise_type: None,
            reason: "crisis_detected".to_string(),
            confidence: 1.0,
        };
    }

    let mut strategy = case_file
        .get("runtime_state")
        .and_then(|r| r.get("response_strategy"))
        .and_then(|v| v.as_str())
        .unwrap_or("CONVERSE")
        .to_string();

    let positives = ["motivation", "joy", "relief", "excitement", "calm"];
    let rejects = [
        "no", "don't", "stop", "nevermind", "actually no", "im fine", "i'm fine", "not now",
    ];
    let accepts = [
        "yes", "yeah", "yep", "sure", "ok", "okay", "alright", "let's do it", "lets do it",
        "please", "pls", "do it",
    ];

    let msg_clean = current_message.trim().to_lowercase();
    let emo_lower = current_emotion.to_lowercase();
    let is_positive = positives.iter().any(|p| *p == emo_lower);
    let is_reject = rejects.iter().any(|r| msg_clean.contains(r));
    let words: Vec<&str> = msg_clean.split_whitespace().collect();
    let is_accept = accepts
        .iter()
        .any(|a| msg_clean == *a || words.contains(a));

    if matches!(strategy.as_str(), "GROUND" | "PROPOSE_EXERCISE") {
        if is_positive {
            strategy = "CELEBRATE".to_string();
        } else if is_reject {
            strategy = "CONVERSE".to_string();
        } else if strategy == "PROPOSE_EXERCISE" && is_accept {
            strategy = "GROUND".to_string();
        }
    }

    let core_params = case_file.get("core_parameters");
    let risk = core_params
        .and_then(|c| c.get("risk_level"))
        .and_then(|v| v.as_str())
        .or_else(|| {
            case_file
                .get("conversation_state")
                .and_then(|c| c.get("risk_level"))
                .and_then(|v| v.as_str())
        })
        .unwrap_or("low")
        .to_lowercase();

    let emotion = core_params
        .and_then(|c| c.get("emotion"))
        .and_then(|v| v.as_str())
        .or_else(|| {
            case_file
                .get("emotional_state")
                .and_then(|c| c.get("primary"))
                .and_then(|v| v.as_str())
        })
        .unwrap_or("neutral")
        .to_lowercase();

    let intensity = core_params
        .and_then(|c| c.get("intensity"))
        .and_then(|v| v.as_f64())
        .or_else(|| {
            case_file
                .get("emotional_state")
                .and_then(|c| c.get("intensity"))
                .and_then(|v| v.as_f64())
        })
        .unwrap_or(0.0);

    let patterns: Vec<String> = case_file
        .get("cognitive_patterns")
        .and_then(|v| v.as_array())
        .map(|arr| {
            arr.iter()
                .filter_map(|p| p.get("pattern").and_then(|x| x.as_str()).map(String::from))
                .collect()
        })
        .unwrap_or_default();

    if matches!(risk.as_str(), "high" | "imminent") {
        return SupportDecision {
            mode: "ESCALATE".to_string(),
            exercise_type: None,
            reason: "high_risk_level".to_string(),
            confidence: 0.95,
        };
    }

    if strategy == "GROUND" && exercise_state == "idle" {
        let ex = if patterns.iter().any(|p| p == "rumination" || p == "overthinking") {
            "BODY_SCAN"
        } else if ["overwhelm", "panic", "dissoc"]
            .iter()
            .any(|w| emotion.contains(w))
        {
            "GROUNDING"
        } else if ["anxiety", "fear", "nervous", "worry"]
            .iter()
            .any(|w| emotion.contains(w))
        {
            "BREATHING"
        } else if intensity > 0.8 {
            "GROUNDING"
        } else {
            "GROUNDING"
        };

        return SupportDecision {
            mode: "GROUND".to_string(),
            exercise_type: Some(ex.to_string()),
            reason: format!("strategy=GROUND emotion={emotion} patterns={patterns:?}"),
            confidence: 0.85,
        };
    }

    if strategy == "PROPOSE_EXERCISE" && exercise_state == "idle" {
        return SupportDecision {
            mode: "PROPOSE_EXERCISE".to_string(),
            exercise_type: None,
            reason: "assessor_strategy=PROPOSE_EXERCISE".to_string(),
            confidence: 0.80,
        };
    }

    SupportDecision {
        mode: "TALK".to_string(),
        exercise_type: None,
        reason: format!("strategy={strategy}"),
        confidence: 0.90,
    }
}
