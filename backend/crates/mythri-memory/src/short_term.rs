use chrono::{DateTime, Utc};
use dashmap::DashMap;
use serde::{Deserialize, Serialize};
use std::collections::VecDeque;

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum WorkingMemoryKind {
    TurnFact,
    EmotionalState,
    ActiveTopic,
    SessionGoal,
    UserCorrection,
    TemporaryPreference,
    UnresolvedQuestion,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ShortTermMemoryItem {
    pub kind: WorkingMemoryKind,
    pub content: String,
    pub importance: f64,
    pub created_at: DateTime<Utc>,
}

#[derive(Debug, Clone, Default)]
pub struct ShortTermMemorySession {
    pub items: VecDeque<ShortTermMemoryItem>,
}

pub struct ShortTermMemoryEngine {
    sessions: DashMap<String, ShortTermMemorySession>,
    max_items_per_session: usize,
}

impl ShortTermMemoryEngine {
    pub fn new(max_items_per_session: usize) -> Self {
        Self {
            sessions: DashMap::new(),
            max_items_per_session,
        }
    }

    pub fn add_item(&self, session_id: &str, item: ShortTermMemoryItem) {
        let mut entry = self.sessions.entry(session_id.to_string()).or_default();
        let session = entry.value_mut();
        if session.items.len() >= self.max_items_per_session {
            session.items.pop_front();
        }
        session.items.push_back(item);
    }

    pub fn get_items(&self, session_id: &str) -> Vec<ShortTermMemoryItem> {
        self.sessions
            .get(session_id)
            .map(|s| s.items.iter().cloned().collect())
            .unwrap_or_default()
    }

    pub fn clear_session(&self, session_id: &str) {
        self.sessions.remove(session_id);
    }
}
