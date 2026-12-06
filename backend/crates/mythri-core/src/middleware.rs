use axum::{
    body::Body,
    extract::Request,
    http::{header, HeaderValue, StatusCode},
    middleware::Next,
    response::{IntoResponse, Response},
    Json,
};
use dashmap::DashMap;
use mythri_security::sentinel::SENTINEL;
use serde_json::json;
use sha2::{Digest, Sha256};
use std::sync::LazyLock;
use std::time::{SystemTime, UNIX_EPOCH};
use uuid::Uuid;

static RATE_LIMIT_STORE: LazyLock<DashMap<String, Vec<f64>>> = LazyLock::new(DashMap::new);

pub fn get_real_ip(req: &Request) -> String {
    if let Some(xff) = req.headers().get("x-forwarded-for").and_then(|v| v.to_str().ok()) {
        if let Some(first) = xff.split(',').next() {
            let trimmed = first.trim();
            if !trimmed.is_empty() {
                return trimmed.to_string();
            }
        }
    }
    if let Some(xri) = req.headers().get("x-real-ip").and_then(|v| v.to_str().ok()) {
        let trimmed = xri.trim();
        if !trimmed.is_empty() {
            return trimmed.to_string();
        }
    }
    "127.0.0.1".to_string()
}

fn pseudonymize_ip(ip: &str) -> String {
    let salt = std::env::var("SECRET_KEY").unwrap_or_else(|_| "mythri-audit-salt".to_string());
    let mut hasher = Sha256::new();
    hasher.update(format!("{salt}:{ip}").as_bytes());
    let res = hasher.finalize();
    hex::encode(&res[..8])
}

pub async fn security_middleware(req: Request, next: Next) -> Response {
    let ip = get_real_ip(&req);
    let path = req.uri().path().to_string();

    // 1. Sentinel quarantine check
    let (quarantined, remaining) = SENTINEL.is_quarantined(&ip);
    if quarantined {
        return (
            StatusCode::FORBIDDEN,
            Json(json!({
                "detail": "Access temporarily restricted due to suspicious activity.",
                "retry_after": remaining
            })),
        )
            .into_response();
    }

    // 2. Path traversal probe check
    if path.contains("..") || path.contains("etc/passwd") || path.contains("\\..") {
        SENTINEL.record_event(&ip, "PROBE_PATH_TRAVERSAL", &path);
        return (
            StatusCode::BAD_REQUEST,
            Json(json!({ "detail": "Invalid request path" })),
        )
            .into_response();
    }

    // 3. Payload size limit (10 MB)
    if let Some(len) = req
        .headers()
        .get(header::CONTENT_LENGTH)
        .and_then(|v| v.to_str().ok())
        .and_then(|s| s.parse::<usize>().ok())
    {
        if len > 10 * 1024 * 1024 {
            return (
                StatusCode::PAYLOAD_TOO_LARGE,
                Json(json!({ "detail": "Payload exceeds 10MB limit" })),
            )
                .into_response();
        }
    }

    // 4. Sliding-window rate limit (120 req/min per IP bucket)
    let now = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap_or_default()
        .as_secs_f64();
    {
        let mut entry = RATE_LIMIT_STORE.entry(ip.clone()).or_default();
        let timestamps = entry.value_mut();
        timestamps.retain(|&t| now - t < 60.0);
        if timestamps.len() >= 120 {
            SENTINEL.record_event(&ip, "RATE_LIMIT_EXCEEDED", &path);
            return (
                StatusCode::TOO_MANY_REQUESTS,
                Json(json!({ "detail": "Rate limit exceeded. Please slow down." })),
            )
                .into_response();
        }
        timestamps.push(now);
    }

    let mut res = next.run(req).await;
    let headers = res.headers_mut();
    headers.insert(
        header::STRICT_TRANSPORT_SECURITY,
        HeaderValue::from_static("max-age=63072000; includeSubDomains"),
    );
    headers.insert(
        header::X_CONTENT_TYPE_OPTIONS,
        HeaderValue::from_static("nosniff"),
    );
    headers.insert(header::X_FRAME_OPTIONS, HeaderValue::from_static("DENY"));
    headers.insert(
        header::REFERRER_POLICY,
        HeaderValue::from_static("strict-origin-when-cross-origin"),
    );
    res
}

pub async fn audit_middleware(req: Request<Body>, next: Next) -> Response {
    let trace_id = Uuid::new_v4().to_string();
    let method = req.method().to_string();
    let path = req.uri().path().to_string();
    let ip_hash = pseudonymize_ip(&get_real_ip(&req));
    let start = std::time::Instant::now();

    let mut res = next.run(req).await;
    let elapsed_ms = start.elapsed().as_millis();
    let status = res.status().as_u16();

    tracing::info!(
        trace_id = %trace_id,
        method = %method,
        path = %path,
        ip_hash = %ip_hash,
        status = status,
        elapsed_ms = elapsed_ms,
        "audit_request"
    );

    if let Ok(val) = HeaderValue::from_str(&trace_id) {
        res.headers_mut().insert("X-Trace-Id", val);
    }
    res
}
