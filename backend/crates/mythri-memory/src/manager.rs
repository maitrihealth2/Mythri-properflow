use crate::attention::AttentionEngine;
use crate::domain::{MemoryCategory, MemoryEntity, MemoryKind, MemoryStatus};
use crate::extractor::MemoryExtractor;
use crate::ranking::MemoryRankingEngine;
use crate::short_term::{ShortTermMemoryEngine, ShortTermMemoryItem, WorkingMemoryKind};
use chrono::Utc;
use sqlx::{AnyPool, Row};

pub struct MemoryManager {
    pub short_term: ShortTermMemoryEngine,
}

impl MemoryManager {
    pub fn new() -> Self {
        Self {
            short_term: ShortTermMemoryEngine::new(32),
        }
    }

    pub async fn process_turn(
        &self,
        pool: &AnyPool,
        user_id: i64,
        session_id: &str,
        user_text: &str,
        emotion: &str,
    ) {
        // 1. Add to short-term working memory
        self.short_term.add_item(
            session_id,
            ShortTermMemoryItem {
                kind: WorkingMemoryKind::TurnFact,
                content: user_text.chars().take(240).collect(),
                importance: 0.5,
                created_at: Utc::now(),
            },
        );
        if !emotion.is_empty() && emotion != "neutral" {
            self.short_term.add_item(
                session_id,
                ShortTermMemoryItem {
                    kind: WorkingMemoryKind::EmotionalState,
                    content: format!("User expressed {emotion}"),
                    importance: 0.65,
                    created_at: Utc::now(),
                },
            );
        }

        // 2. Extract candidate long-term memories & persist to companion_memories
        let candidates = MemoryExtractor::extract(user_text);
        for cand in candidates {
            let cat_str = serde_json::to_string(&cand.category)
                .unwrap_or_else(|_| "\"personal_facts\"".into())
                .trim_matches('"')
                .to_string();
            let _ = sqlx::query(
                "INSERT INTO companion_memories (user_id, category, content, importance, confidence, status, created_at, updated_at)
                 VALUES ($1, $2, $3, $4, $5, 'active', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)",
            )
            .bind(user_id)
            .bind(cat_str)
            .bind(&cand.content)
            .bind(cand.importance)
            .bind(cand.confidence)
            .execute(pool)
            .await;
        }
    }

    pub async fn get_prompt_context(
        &self,
        pool: &AnyPool,
        user_id: i64,
        query: &str,
        current_emotion: &str,
    ) -> String {
        let rows = sqlx::query(
            "SELECT id, category, content, importance, confidence FROM companion_memories WHERE user_id = $1 AND (status IS NULL OR status = 'active') ORDER BY id DESC LIMIT 50",
        )
        .bind(user_id)
        .fetch_all(pool)
        .await
        .unwrap_or_default();

        let now = Utc::now();
        let entities: Vec<MemoryEntity> = rows
            .into_iter()
            .filter_map(|r| {
                let id: i64 = r.try_get("id").ok()?;
                let cat_raw: String = r.try_get("category").unwrap_or_else(|_| "personal_facts".into());
                let content: String = r.try_get("content").ok()?;
                let importance: f64 = r.try_get("importance").unwrap_or(0.5);
                let confidence: f64 = r.try_get("confidence").unwrap_or(0.7);
                let category = match cat_raw.as_str() {
                    "active_goals" => MemoryCategory::ActiveGoals,
                    "preferences" => MemoryCategory::Preferences,
                    "relationships" => MemoryCategory::Relationships,
                    "emotional_context" => MemoryCategory::EmotionalContext,
                    _ => MemoryCategory::PersonalFacts,
                };
                Some(MemoryEntity {
                    id: Some(id),
                    user_id,
                    kind: MemoryKind::Fact,
                    category,
                    content,
                    importance,
                    confidence,
                    status: MemoryStatus::Active,
                    topics: Vec::new(),
                    emotion_tags: Vec::new(),
                    access_count: 0,
                    created_at: now,
                    updated_at: now,
                })
            })
            .collect();

        let ranked = MemoryRankingEngine::rank(entities, &query.to_lowercase(), current_emotion);
        AttentionEngine::build_prompt_context(&ranked, 2200)
    }
}

impl Default for MemoryManager {
    fn default() -> Self {
        Self::new()
    }
}
