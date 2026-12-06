use serde::{Deserialize, Serialize};

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ActiveTheme {
    pub topic: String,
    pub occurrences: u32,
    pub last_distress: f64,
    pub trend: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ConcernStatusResult {
    pub trend: String, // NEW | CONTINUING | WORSENING | IMPROVING | NONE
    pub active_themes: Vec<ActiveTheme>,
}

pub struct ConcernTracker;

impl ConcernTracker {
    pub fn evaluate_concern_status(
        current_concern: &str,
        current_distress: f64,
        mut active_themes: Vec<ActiveTheme>,
    ) -> ConcernStatusResult {
        let clean = current_concern.trim();
        if clean.is_empty() {
            return ConcernStatusResult {
                trend: "NONE".to_string(),
                active_themes,
            };
        }

        let lower = clean.to_lowercase();
        let mut trend = "NEW".to_string();

        if let Some(pos) = active_themes
            .iter()
            .position(|t| t.topic.to_lowercase() == lower)
        {
            let theme = &mut active_themes[pos];
            theme.occurrences += 1;
            let delta = current_distress - theme.last_distress;
            trend = if delta > 0.15 {
                "WORSENING".to_string()
            } else if delta < -0.15 {
                "IMPROVING".to_string()
            } else {
                "CONTINUING".to_string()
            };
            theme.last_distress = current_distress;
            theme.trend = trend.clone();

            // Move to end (most recent)
            let updated = active_themes.remove(pos);
            active_themes.push(updated);
        } else {
            active_themes.push(ActiveTheme {
                topic: clean.to_string(),
                occurrences: 1,
                last_distress: current_distress,
                trend: trend.clone(),
            });
        }

        if active_themes.len() > 5 {
            let drain_count = active_themes.len() - 5;
            active_themes.drain(0..drain_count);
        }

        ConcernStatusResult {
            trend,
            active_themes,
        }
    }
}
