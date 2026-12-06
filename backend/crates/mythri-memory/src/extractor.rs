use crate::domain::{MemoryCategory, MemoryKind};
use crate::policies::MemoryQualityPolicy;
use regex::Regex;
use std::sync::LazyLock;

#[derive(Debug, Clone)]
pub struct ExtractionCandidate {
    pub kind: MemoryKind,
    pub category: MemoryCategory,
    pub content: String,
    pub confidence: f64,
    pub importance: f64,
}

static NAME_OR_ROLE_RE: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"(?i)\b(?:i am|i'm|my name is|i work as)\s+([^.,!?\n]{2,60})").unwrap());
static GOAL_RE: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"(?i)\b(?:i want to|my goal is to|i'm trying to|i hope to)\s+([^.,!?\n]{4,100})").unwrap());
static PREF_RE: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"(?i)\b(?:i prefer|i really like|i love|i hate|i dislike)\s+([^.,!?\n]{3,80})").unwrap());
static REL_RE: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"(?i)\b(?:my (?:mom|mother|dad|father|sister|brother|partner|wife|husband|friend|boss))\b[^.!?\n]{0,80}").unwrap());

pub struct MemoryExtractor;

impl MemoryExtractor {
    pub fn extract(text: &str) -> Vec<ExtractionCandidate> {
        if !MemoryQualityPolicy::should_extract(text) {
            return Vec::new();
        }

        let mut out = Vec::new();

        if let Some(m) = NAME_OR_ROLE_RE.find(text) {
            let content = m.as_str().trim().to_string();
            if MemoryQualityPolicy::is_valid_candidate(&content, 0.75) {
                out.push(ExtractionCandidate {
                    kind: MemoryKind::Fact,
                    category: MemoryCategory::PersonalFacts,
                    content,
                    confidence: 0.75,
                    importance: 0.7,
                });
            }
        }

        if let Some(m) = GOAL_RE.find(text) {
            let content = m.as_str().trim().to_string();
            if MemoryQualityPolicy::is_valid_candidate(&content, 0.8) {
                out.push(ExtractionCandidate {
                    kind: MemoryKind::Goal,
                    category: MemoryCategory::ActiveGoals,
                    content,
                    confidence: 0.8,
                    importance: 0.85,
                });
            }
        }

        if let Some(m) = PREF_RE.find(text) {
            let content = m.as_str().trim().to_string();
            if MemoryQualityPolicy::is_valid_candidate(&content, 0.7) {
                out.push(ExtractionCandidate {
                    kind: MemoryKind::Preference,
                    category: MemoryCategory::Preferences,
                    content,
                    confidence: 0.7,
                    importance: 0.65,
                });
            }
        }

        if let Some(m) = REL_RE.find(text) {
            let content = m.as_str().trim().to_string();
            if MemoryQualityPolicy::is_valid_candidate(&content, 0.75) {
                out.push(ExtractionCandidate {
                    kind: MemoryKind::Relationship,
                    category: MemoryCategory::Relationships,
                    content,
                    confidence: 0.75,
                    importance: 0.75,
                });
            }
        }

        out
    }
}
