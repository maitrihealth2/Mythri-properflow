use chrono::{DateTime, Utc};
use serde::{Deserialize, Serialize};

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum MemoryKind {
    Fact,
    Goal,
    Preference,
    Relationship,
    Habit,
    Trigger,
    Episode,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum MemoryCategory {
    PersonalFacts,
    ActiveGoals,
    Preferences,
    Relationships,
    EmotionalContext,
    CurrentSession,
    RelevantEpisodes,
    ImportantLongTermFacts,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum MemoryStatus {
    Active,
    Superseded,
    Completed,
    Archived,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct MemoryEntity {
    pub id: Option<i64>,
    pub user_id: i64,
    pub kind: MemoryKind,
    pub category: MemoryCategory,
    pub content: String,
    pub importance: f64,
    pub confidence: f64,
    pub status: MemoryStatus,
    pub topics: Vec<String>,
    pub emotion_tags: Vec<String>,
    pub access_count: u32,
    pub created_at: DateTime<Utc>,
    pub updated_at: DateTime<Utc>,
}
