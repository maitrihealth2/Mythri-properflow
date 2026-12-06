use crate::domain::MemoryEntity;
use chrono::Utc;

#[derive(Debug, Clone)]
pub struct RankedCandidate {
    pub entity: MemoryEntity,
    pub score: f64,
}

pub struct MemoryRankingEngine;

impl MemoryRankingEngine {
    pub fn rank(entities: Vec<MemoryEntity>, query_lower: &str, current_emotion: &str) -> Vec<RankedCandidate> {
        let now = Utc::now();
        let query_terms: Vec<&str> = query_lower
            .split_whitespace()
            .filter(|w| w.len() > 2)
            .collect();

        let mut ranked: Vec<RankedCandidate> = entities
            .into_iter()
            .map(|e| {
                let age_days = (now - e.updated_at).num_hours().max(0) as f64 / 24.0;
                let recency_score = (-0.05 * age_days).exp();
                let content_lower = e.content.to_lowercase();
                let topic_overlap = if query_terms.is_empty() {
                    0.0
                } else {
                    let hits = query_terms
                        .iter()
                        .filter(|t| content_lower.contains(**t))
                        .count();
                    hits as f64 / query_terms.len() as f64
                };
                let emotion_match = if !current_emotion.is_empty()
                    && e.emotion_tags
                        .iter()
                        .any(|tag| tag.eq_ignore_ascii_case(current_emotion))
                {
                    1.0
                } else {
                    0.0
                };

                let score = 0.25 * recency_score
                    + 0.25 * e.importance
                    + 0.15 * e.confidence
                    + 0.25 * topic_overlap
                    + 0.10 * emotion_match;

                RankedCandidate { entity: e, score }
            })
            .filter(|r| r.score >= 0.20)
            .collect();

        ranked.sort_by(|a, b| {
            b.score
                .partial_cmp(&a.score)
                .unwrap_or(std::cmp::Ordering::Equal)
        });
        ranked
    }
}
