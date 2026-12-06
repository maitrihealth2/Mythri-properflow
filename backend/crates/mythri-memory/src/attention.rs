use crate::domain::MemoryCategory;
use crate::ranking::RankedCandidate;
use std::collections::HashSet;

pub struct AttentionEngine;

impl AttentionEngine {
    /// Deduplicates ranked memories, prioritizes by category, and formats a token-capped markdown block.
    pub fn build_prompt_context(ranked: &[RankedCandidate], max_chars: usize) -> String {
        if ranked.is_empty() {
            return String::new();
        }

        let mut seen = HashSet::new();
        let mut sections: Vec<(&'static str, Vec<String>)> = vec![
            ("Active Goals", Vec::new()),
            ("Personal Facts", Vec::new()),
            ("Emotional Context", Vec::new()),
            ("Relationships", Vec::new()),
            ("Preferences", Vec::new()),
            ("Background Context", Vec::new()),
        ];

        let mut total_chars = 0;
        for cand in ranked {
            let norm = cand.entity.content.trim().to_lowercase();
            if !seen.insert(norm) {
                continue;
            }
            let line = format!("- {}", cand.entity.content.trim());
            if total_chars + line.len() > max_chars {
                break;
            }
            total_chars += line.len() + 1;

            let idx = match cand.entity.category {
                MemoryCategory::ActiveGoals => 0,
                MemoryCategory::PersonalFacts => 1,
                MemoryCategory::EmotionalContext => 2,
                MemoryCategory::Relationships => 3,
                MemoryCategory::Preferences => 4,
                _ => 5,
            };
            sections[idx].1.push(line);
        }

        let mut out = String::new();
        for (title, items) in sections {
            if !items.is_empty() {
                out.push_str(&format!("### {title}\n"));
                for item in items {
                    out.push_str(&item);
                    out.push('\n');
                }
                out.push('\n');
            }
        }
        out.trim().to_string()
    }
}
