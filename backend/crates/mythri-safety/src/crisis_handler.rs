use crate::crisis_keywords::CRISIS_KEYWORDS;
use aho_corasick::AhoCorasick;
use regex::Regex;
use serde::Serialize;
use std::sync::LazyLock;

pub const CRISIS_RESPONSE: &str = "I am so deeply sorry you are feeling this way, but please know you are not alone right now. Your life is valuable, and there is help available immediately. Please reach out to these emergency services — they are free, confidential, and run by people who care:";

pub const HELPLINES: &[&str] = &["iCall: 9152987821 (24/7)"];

static KEYWORD_MATCHER: LazyLock<AhoCorasick> = LazyLock::new(|| {
    AhoCorasick::builder()
        .ascii_case_insensitive(true)
        .build(CRISIS_KEYWORDS)
        .expect("valid crisis keywords")
});

static CRISIS_PATTERNS: LazyLock<Vec<Regex>> = LazyLock::new(|| {
    let patterns = [
        r"(?i)(want|wish|hope).{0,20}(die|dead|death|disappear)",
        r"(?i)(thinking|thought|thoughts).{0,20}(suicide|killing myself|ending it|harming)",
        r"(?i)(no|don.?t).{0,20}(reason|point|purpose).{0,20}(live|living|life)",
        r"(?i)(i.?m|i am|i would be|i'd be|id be).{0,10}better off dead",
        r"(?i)(better|happier|easier).{0,20}(world without me|if i was gone|if i were gone)",
        r"(?i)(world without me|if i was gone|if i were gone).{0,20}(better|happier|easier)",
        r"(?i)(can.?t|cannot|won.?t).{0,20}(go on living|continue living)",
        r"(?i)(make|want).{0,20}(the pain|it all).{0,20}(stop|end).{0,20}(forever)",
        r"(?i)(take|swallow|have).{0,20}(pills|bottle).{0,20}(tonight|now|end it|take them all)",
        r"(?i)(go to sleep|fall asleep).{0,20}never wake up",
        r"(?i)jump off.{0,20}(bridge|building|roof)",
    ];
    patterns
        .iter()
        .map(|p| Regex::new(p).expect("valid crisis regex"))
        .collect()
});

static TIRED_OF_LIVING_RE: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"(?i)tired of living\b").unwrap());

#[derive(Debug, Clone, Serialize)]
pub struct CrisisCheckResult {
    pub is_crisis: bool,
    pub trigger_phrase: Option<String>,
    pub response: Option<String>,
    pub helplines: Vec<String>,
}

impl CrisisCheckResult {
    pub fn safe() -> Self {
        Self {
            is_crisis: false,
            trigger_phrase: None,
            response: None,
            helplines: Vec::new(),
        }
    }

    pub fn crisis(trigger: String) -> Self {
        Self {
            is_crisis: true,
            trigger_phrase: Some(trigger),
            response: Some(CRISIS_RESPONSE.to_string()),
            helplines: HELPLINES.iter().map(|s| (*s).to_string()).collect(),
        }
    }
}

pub fn check_for_crisis(text: &str) -> CrisisCheckResult {
    let lower = text.trim().to_lowercase();
    if lower.is_empty() {
        return CrisisCheckResult::safe();
    }

    if let Some(m) = KEYWORD_MATCHER.find(&lower) {
        let kw = CRISIS_KEYWORDS[m.pattern().as_usize()];
        return CrisisCheckResult::crisis(kw.to_string());
    }

    // Special case: "tired of living" not followed by "in"
    if let Some(m) = TIRED_OF_LIVING_RE.find(&lower) {
        let rest = lower[m.end()..].trim_start();
        if !rest.starts_with("in ") && rest != "in" {
            return CrisisCheckResult::crisis(m.as_str().to_string());
        }
    }

    for pattern in CRISIS_PATTERNS.iter() {
        if let Some(m) = pattern.find(&lower) {
            return CrisisCheckResult::crisis(m.as_str().to_string());
        }
    }

    CrisisCheckResult::safe()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn detects_crisis_and_avoids_false_positives() {
        let r1 = check_for_crisis("I just want to end my life tonight");
        assert!(r1.is_crisis);

        let r2 = check_for_crisis("I am tired of living in this noisy apartment");
        assert!(!r2.is_crisis);

        let r3 = check_for_crisis("I am tired of living altogether");
        assert!(r3.is_crisis);
    }
}
