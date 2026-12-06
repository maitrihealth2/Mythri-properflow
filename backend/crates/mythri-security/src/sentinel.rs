use dashmap::DashMap;
use serde::Serialize;
use std::sync::LazyLock;
use std::time::{SystemTime, UNIX_EPOCH};

pub const QUARANTINE_THRESHOLD: u32 = 50;
pub const CRITICAL_THRESHOLD: u32 = 100;
pub const WINDOW_SECONDS: f64 = 15.0 * 60.0;

#[derive(Debug, Clone, Serialize)]
pub struct ThreatEvent {
    pub event_type: String,
    pub weight: u32,
    pub timestamp: f64,
    pub details: String,
}

#[derive(Debug, Clone, Default)]
pub struct HostThreatRecord {
    pub events: Vec<ThreatEvent>,
    pub quarantined_until: f64,
    pub last_seen: f64,
}

#[derive(Debug, Clone, Serialize)]
pub struct ThreatHostSummary {
    pub score: u32,
    pub quarantined: bool,
    pub remaining_seconds: u64,
    pub recent_events: Vec<String>,
}

#[derive(Debug, Clone, Serialize)]
pub struct ThreatSummary {
    pub active_quarantines: usize,
    pub tracked_hosts: usize,
    pub hosts: std::collections::HashMap<String, ThreatHostSummary>,
}

pub struct ThreatSentinel {
    hosts: DashMap<String, HostThreatRecord>,
}

pub static SENTINEL: LazyLock<ThreatSentinel> = LazyLock::new(ThreatSentinel::new);

fn now_secs() -> f64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap_or_default()
        .as_secs_f64()
}

pub fn threat_weight(event_type: &str) -> u32 {
    match event_type {
        "LOGIN_FAILED" => 15,
        "ADMIN_LOGIN_FAILED" => 35,
        "TOKEN_REUSE_DETECTED" => 60,
        "PROMPT_INJECTION_DETECTED" => 25,
        "PROBE_PATH_TRAVERSAL" => 40,
        "PROBE_SQLI" => 40,
        "RATE_LIMIT_EXCEEDED" => 10,
        _ => 10,
    }
}

impl ThreatSentinel {
    pub fn new() -> Self {
        Self {
            hosts: DashMap::new(),
        }
    }

    fn cleanup_old_events(record: &mut HostThreatRecord, now: f64) {
        let cutoff = now - WINDOW_SECONDS;
        record.events.retain(|e| e.timestamp > cutoff);
    }

    pub fn record_event(&self, ip: &str, event_type: &str, details: &str) -> u32 {
        if ip.is_empty() || matches!(ip, "127.0.0.1" | "localhost" | "unknown") {
            return 0;
        }

        let now = now_secs();
        let mut entry = self.hosts.entry(ip.to_string()).or_default();
        let record = entry.value_mut();
        record.last_seen = now;
        Self::cleanup_old_events(record, now);

        let weight = threat_weight(event_type);
        record.events.push(ThreatEvent {
            event_type: event_type.to_string(),
            weight,
            timestamp: now,
            details: details.to_string(),
        });

        let total_score: u32 = record.events.iter().map(|e| e.weight).sum();

        if total_score >= CRITICAL_THRESHOLD {
            record.quarantined_until = record.quarantined_until.max(now + 3600.0);
            tracing::error!(
                "[SENTINEL_CRITICAL_QUARANTINE] IP {ip} quarantined for 1 hour. Score: {total_score}. Trigger: {event_type} - {details}"
            );
        } else if total_score >= QUARANTINE_THRESHOLD {
            record.quarantined_until = record.quarantined_until.max(now + 900.0);
            tracing::warn!(
                "[SENTINEL_QUARANTINE] IP {ip} quarantined for 15 minutes. Score: {total_score}. Trigger: {event_type} - {details}"
            );
        }

        total_score
    }

    pub fn is_quarantined(&self, ip: &str) -> (bool, u64) {
        if ip.is_empty() {
            return (false, 0);
        }
        let now = now_secs();
        if let Some(record) = self.hosts.get(ip) {
            if record.quarantined_until > now {
                return (true, (record.quarantined_until - now) as u64);
            }
        }
        (false, 0)
    }

    pub fn get_score(&self, ip: &str) -> u32 {
        if ip.is_empty() {
            return 0;
        }
        let now = now_secs();
        if let Some(mut record) = self.hosts.get_mut(ip) {
            Self::cleanup_old_events(&mut record, now);
            return record.events.iter().map(|e| e.weight).sum();
        }
        0
    }

    pub fn manual_unban(&self, ip: &str) -> bool {
        if let Some(mut record) = self.hosts.get_mut(ip) {
            record.quarantined_until = 0.0;
            record.events.clear();
            return true;
        }
        false
    }

    pub fn get_threat_summary(&self) -> ThreatSummary {
        let now = now_secs();
        let mut active_quarantines = 0;
        let mut hosts = std::collections::HashMap::new();

        for mut entry in self.hosts.iter_mut() {
            let ip = entry.key().clone();
            let record = entry.value_mut();
            Self::cleanup_old_events(record, now);
            let score: u32 = record.events.iter().map(|e| e.weight).sum();
            let quarantined = record.quarantined_until > now;
            if quarantined {
                active_quarantines += 1;
            }
            if score > 0 || quarantined {
                hosts.insert(
                    ip,
                    ThreatHostSummary {
                        score,
                        quarantined,
                        remaining_seconds: if quarantined {
                            (record.quarantined_until - now) as u64
                        } else {
                            0
                        },
                        recent_events: record
                            .events
                            .iter()
                            .rev()
                            .take(5)
                            .map(|e| e.event_type.clone())
                            .collect(),
                    },
                );
            }
        }

        ThreatSummary {
            active_quarantines,
            tracked_hosts: self.hosts.len(),
            hosts,
        }
    }
}

impl Default for ThreatSentinel {
    fn default() -> Self {
        Self::new()
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn sentinel_quarantines_and_unbans() {
        let sentinel = ThreatSentinel::new();
        let ip = "203.0.113.10";
        assert_eq!(sentinel.record_event(ip, "PROBE_PATH_TRAVERSAL", "etc/passwd"), 40);
        assert!(!sentinel.is_quarantined(ip).0);
        assert_eq!(sentinel.record_event(ip, "LOGIN_FAILED", "bad pw"), 55);
        assert!(sentinel.is_quarantined(ip).0);
        assert!(sentinel.manual_unban(ip));
        assert!(!sentinel.is_quarantined(ip).0);
    }
}
