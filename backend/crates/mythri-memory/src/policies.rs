use crate::domain::MemoryStatus;

const TRIVIAL_FILLERS: &[&str] = &[
    "ok", "okay", "hi", "hello", "hey", "thanks", "thank you", "lol", "haha", "yes", "no", "yeah", "nope", "hmm",
];

pub struct MemoryQualityPolicy;

impl MemoryQualityPolicy {
    pub fn should_extract(text: &str) -> bool {
        let clean = text.trim().to_lowercase();
        if clean.len() < 8 {
            return false;
        }
        !TRIVIAL_FILLERS.contains(&clean.as_str())
    }

    pub fn is_valid_candidate(content: &str, confidence: f64) -> bool {
        let clean = content.trim();
        clean.len() >= 4 && clean.len() <= 500 && confidence >= 0.45
    }
}

pub struct MemoryLifecyclePolicy;

impl MemoryLifecyclePolicy {
    pub fn can_transition(from: MemoryStatus, to: MemoryStatus) -> bool {
        match (from, to) {
            (MemoryStatus::Active, _) => true,
            (MemoryStatus::Superseded, MemoryStatus::Archived) => true,
            (MemoryStatus::Completed, MemoryStatus::Archived) => true,
            (a, b) if a == b => true,
            _ => false,
        }
    }
}
