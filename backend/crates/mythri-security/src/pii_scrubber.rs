use regex::Regex;
use std::collections::HashMap;
use std::sync::LazyLock;

static EMAIL_REGEX: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,7}\b").unwrap()
});

static PHONE_REGEX: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(r"(?:\+91[\-\s]?)?[6-9]\d{4}[\-\s]?\d{5}\b|\b(?:\+1[\-\s]?)?\(?\d{3}\)?[\-\s]?\d{3}[\-\s]?\d{4}\b").unwrap()
});

static AADHAAR_REGEX: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"\b[2-9]\d{3}[\s\-]\d{4}[\s\-]\d{4}\b").unwrap());

static PAN_REGEX: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"\b[A-Z]{5}[0-9]{4}[A-Z]\b").unwrap());

static CARD_REGEX: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"\b(?:\d{4}[\s\-]?){3}\d{1,4}\b").unwrap());

static IP_REGEX: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(r"\b(?:(?:25[0-5]|2[0-4][0-9]|[01]?[0-9][0-9]?)\.){3}(?:25[0-5]|2[0-4][0-9]|[01]?[0-9][0-9]?)\b").unwrap()
});

/// Scans and redacts PII entities from text.
/// Returns `(scrubbed_text, stats_map)`.
pub fn scrub_pii(text: &str) -> (String, HashMap<&'static str, usize>) {
    if text.is_empty() {
        return (String::new(), HashMap::new());
    }

    let mut stats = HashMap::new();
    let mut scrubbed = text.to_string();

    let email_count = EMAIL_REGEX.find_iter(&scrubbed).count();
    if email_count > 0 {
        stats.insert("email", email_count);
        scrubbed = EMAIL_REGEX
            .replace_all(&scrubbed, "[EMAIL_REDACTED]")
            .into_owned();
    }

    let aadhaar_count = AADHAAR_REGEX.find_iter(&scrubbed).count();
    if aadhaar_count > 0 {
        stats.insert("aadhaar", aadhaar_count);
        scrubbed = AADHAAR_REGEX
            .replace_all(&scrubbed, "[GOVT_ID_REDACTED]")
            .into_owned();
    }

    let pan_count = PAN_REGEX.find_iter(&scrubbed).count();
    if pan_count > 0 {
        stats.insert("pan", pan_count);
        scrubbed = PAN_REGEX
            .replace_all(&scrubbed, "[TAX_ID_REDACTED]")
            .into_owned();
    }

    let phone_count = PHONE_REGEX.find_iter(&scrubbed).count();
    if phone_count > 0 {
        stats.insert("phone", phone_count);
        scrubbed = PHONE_REGEX
            .replace_all(&scrubbed, "[PHONE_REDACTED]")
            .into_owned();
    }

    let card_matches: Vec<String> = CARD_REGEX
        .find_iter(&scrubbed)
        .map(|m| m.as_str().to_string())
        .filter(|c| c.replace([' ', '-'], "").len() >= 13)
        .collect();
    if !card_matches.is_empty() {
        stats.insert("card", card_matches.len());
        for card in card_matches {
            scrubbed = scrubbed.replace(&card, "[CARD_REDACTED]");
        }
    }

    let ip_matches: Vec<String> = IP_REGEX
        .find_iter(&scrubbed)
        .map(|m| m.as_str().to_string())
        .filter(|ip| !ip.starts_with("127.") && !ip.starts_with("0.0.0.0"))
        .collect();
    if !ip_matches.is_empty() {
        stats.insert("ip", ip_matches.len());
        for ip in ip_matches {
            scrubbed = scrubbed.replace(&ip, "[IP_REDACTED]");
        }
    }

    (scrubbed, stats)
}

/// Returns true if the text contains any detectable high-sensitivity PII.
pub fn contains_sensitive_pii(text: &str) -> bool {
    if text.is_empty() {
        return false;
    }
    EMAIL_REGEX.is_match(text)
        || PHONE_REGEX.is_match(text)
        || AADHAAR_REGEX.is_match(text)
        || PAN_REGEX.is_match(text)
        || CARD_REGEX.is_match(text)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn scrubs_indian_and_general_pii() {
        let input = "Email me at test@example.com or call +91 9876543210, Aadhaar 2345 6789 0123, PAN ABCDE1234F, IP 192.168.1.50 and 127.0.0.1";
        let (out, stats) = scrub_pii(input);
        assert!(out.contains("[EMAIL_REDACTED]"));
        assert!(out.contains("[PHONE_REDACTED]"));
        assert!(out.contains("[GOVT_ID_REDACTED]"));
        assert!(out.contains("[TAX_ID_REDACTED]"));
        assert!(out.contains("[IP_REDACTED]"));
        assert!(out.contains("127.0.0.1"));
        assert_eq!(stats.get("email"), Some(&1));
        assert!(contains_sensitive_pii(input));
    }
}
