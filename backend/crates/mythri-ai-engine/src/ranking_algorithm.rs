use serde::{Deserialize, Serialize};

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct Concern {
    pub topic: String,
    pub intensity: f64,
    pub distress: f64,
    pub persistence: f64,
    pub recency: f64,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct RankedConcern {
    pub topic: String,
    pub priority_score: f64,
    pub role: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, Default)]
pub struct RankedConcernsOutput {
    pub primary_concern: Option<RankedConcern>,
    pub secondary_contributors: Vec<RankedConcern>,
    pub associated_effects: Vec<RankedConcern>,
}

pub struct RankingAlgorithm;

impl RankingAlgorithm {
    pub fn calculate_priority(c: &Concern) -> f64 {
        0.35 * c.distress + 0.25 * c.intensity + 0.20 * c.persistence + 0.20 * c.recency
    }

    pub fn rank_concerns(concerns: Vec<Concern>) -> RankedConcernsOutput {
        if concerns.is_empty() {
            return RankedConcernsOutput::default();
        }

        let mut scored: Vec<(f64, Concern)> = concerns
            .into_iter()
            .map(|c| (Self::calculate_priority(&c), c))
            .collect();
        scored.sort_by(|a, b| b.0.partial_cmp(&a.0).unwrap_or(std::cmp::Ordering::Equal));

        let mut out = RankedConcernsOutput::default();
        for (idx, (score, c)) in scored.into_iter().enumerate() {
            let role = if idx == 0 {
                "primary_concern"
            } else if idx <= 2 {
                "secondary_contributor"
            } else {
                "associated_effect"
            };
            let item = RankedConcern {
                topic: c.topic,
                priority_score: (score * 1000.0).round() / 1000.0,
                role: role.to_string(),
            };
            match idx {
                0 => out.primary_concern = Some(item),
                1 | 2 => out.secondary_contributors.push(item),
                _ => out.associated_effects.push(item),
            }
        }
        out
    }
}
