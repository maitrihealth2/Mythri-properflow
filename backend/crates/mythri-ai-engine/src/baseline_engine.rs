use crate::state_extractor::UserState;

pub struct BaselineEngine;

impl BaselineEngine {
    pub fn calculate_deviation(current: f64, baseline: f64) -> f64 {
        (current - baseline).abs()
    }

    pub fn evaluate_state_deviation(state: &UserState, baseline_distress: f64, baseline_arousal: f64, baseline_engagement: f64) -> f64 {
        let d_distress = Self::calculate_deviation(state.distress, baseline_distress);
        let d_arousal = Self::calculate_deviation(state.arousal, baseline_arousal);
        let d_engagement = Self::calculate_deviation(state.engagement, baseline_engagement);
        0.5 * d_distress + 0.3 * d_arousal + 0.2 * d_engagement
    }

    pub fn update_baseline(current_baseline: f64, new_value: f64, alpha: f64) -> f64 {
        alpha * new_value + (1.0 - alpha) * current_baseline
    }
}
