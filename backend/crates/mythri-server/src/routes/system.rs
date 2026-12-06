use crate::routes::auth::{create_jwt, AuthUser, Claims};
use crate::state::AppState;
use axum::{
    extract::{Path, Query, State},
    http::{header, HeaderMap},
    response::sse::{Event, KeepAlive, Sse},
    response::IntoResponse,
    routing::{get, post, put},
    Json, Router,
};
use jsonwebtoken::{decode, Algorithm, DecodingKey, Validation};
use futures::Stream;
use mythri_core::error::AppError;
use mythri_security::{encryption::decrypt_field, pii_scrubber::scrub_pii, sentinel::SENTINEL};
use serde::Deserialize;
use serde_json::{json, Value};
use sqlx::Row;
use std::convert::Infallible;

pub fn router() -> Router<AppState> {
    Router::new()
        .route("/api/config/feedback_mode", get(get_feedback_mode))
        .route("/api/features/my-flags", get(get_my_flags))
        .route("/api/feedback/submit", post(submit_feedback))
        .route("/api/system/maintenance", get(get_maintenance))
        .route("/api/user/profile", get(get_profile).put(update_profile))
        .route("/api/user/onboarding", post(submit_onboarding))
        .route("/api/user/onboarding/status", get(onboarding_status))
        .route("/api/admin/login", post(admin_login))
        .route("/api/admin/feedback/mode", get(admin_get_feedback_mode).post(admin_set_feedback_mode))
        .route("/api/admin/consents", get(admin_consents))
        .route("/api/admin/feedback", get(admin_feedback))
        .route("/api/admin/users", get(admin_list_users))
        .route("/api/admin/users/{id}", get(admin_get_user))
        .route("/api/admin/users/{id}/sessions", get(admin_user_sessions))
        .route("/api/admin/users/{id}/export", get(admin_export_user))
        .route("/api/admin/users/{id}/status", put(admin_set_user_status))
        .route("/api/admin/users/{id}/waitlist", put(admin_set_user_waitlist))
        .route("/api/admin/users/bulk-delete", post(admin_bulk_delete))
        .route("/api/admin/users/bulk-status", post(admin_bulk_status))
        .route("/api/admin/users/all-status", post(admin_all_status))
        .route("/api/admin/users/bulk-waitlist", post(admin_bulk_waitlist))
        .route("/api/admin/sessions/{id}", get(admin_get_session))
        .route("/api/admin/sessions/{id}/export", get(admin_export_session))
        .route("/api/admin/security/threats", get(admin_threats))
        .route("/api/admin/security/unban/{ip}", post(admin_unban))
        .route("/api/admin/maintenance", get(admin_get_maintenance))
        .route("/api/admin/maintenance/set", post(admin_set_maintenance))
        .route("/api/admin/maintenance/disable", post(admin_disable_maintenance))
        .route("/api/telemetry/stream", get(telemetry_stream))
}

fn require_admin(user: &AuthUser) -> Result<(), AppError> {
    if user.role != "admin" {
        return Err(AppError::forbidden("Admin privileges required"));
    }
    Ok(())
}

async fn get_feedback_mode(State(state): State<AppState>) -> impl IntoResponse {
    let row = sqlx::query(
        "SELECT config_value FROM app_configuration WHERE config_key = 'feedback_flow_version'",
    )
    .fetch_optional(&state.db)
    .await
    .ok()
    .flatten();
    let mode = row
        .and_then(|r| r.try_get::<String, _>("config_value").ok())
        .unwrap_or_else(|| "new".to_string());
    Json(json!({ "feedback_flow_version": mode }))
}

async fn get_my_flags(State(state): State<AppState>, user: AuthUser) -> impl IntoResponse {
    let global_rows =
        sqlx::query("SELECT feature_name FROM feature_flags WHERE is_active_for_all = true")
            .fetch_all(&state.db)
            .await
            .unwrap_or_default();
    let mut flags: Vec<String> = global_rows
        .into_iter()
        .filter_map(|r| r.try_get::<String, _>("feature_name").ok())
        .collect();

    let user_rows = sqlx::query("SELECT feature_name FROM user_feature_access WHERE user_id = $1")
        .bind(user.user_id)
        .fetch_all(&state.db)
        .await
        .unwrap_or_default();
    for r in user_rows {
        if let Ok(name) = r.try_get::<String, _>("feature_name") {
            if !flags.contains(&name) {
                flags.push(name);
            }
        }
    }
    Json(json!({ "features": flags }))
}

async fn submit_feedback(
    State(state): State<AppState>,
    user: AuthUser,
    Json(payload): Json<Value>,
) -> Result<impl IntoResponse, AppError> {
    let content = payload["feedback_text"]
        .as_str()
        .or_else(|| payload["content"].as_str())
        .unwrap_or("");
    let rating = payload["overall_rating"]
        .as_i64()
        .or_else(|| payload["rating"].as_i64())
        .unwrap_or(5);
    let _ = sqlx::query(
        "INSERT INTO user_feedback (user_id, content, rating, created_at) VALUES ($1, $2, $3, CURRENT_TIMESTAMP)",
    )
    .bind(user.user_id)
    .bind(content)
    .bind(rating)
    .execute(&state.db)
    .await?;

    Ok(Json(json!({ "status": "submitted" })))
}

async fn get_maintenance(State(state): State<AppState>) -> impl IntoResponse {
    let row = sqlx::query("SELECT is_enabled, message, ends_at FROM system_maintenance ORDER BY id DESC LIMIT 1")
        .fetch_optional(&state.db)
        .await
        .ok()
        .flatten();
    if let Some(r) = row {
        let is_enabled: bool = r.try_get("is_enabled").unwrap_or(false);
        let message: String = r.try_get("message").unwrap_or_default();
        return Json(json!({ "maintenance_mode": is_enabled, "message": message }));
    }
    Json(json!({ "maintenance_mode": false, "message": "" }))
}

async fn get_profile(State(state): State<AppState>, user: AuthUser) -> Result<impl IntoResponse, AppError> {
    let row = sqlx::query("SELECT preferred_name, profession, therapy_focus FROM user_profiles WHERE user_id = $1")
        .bind(user.user_id)
        .fetch_optional(&state.db)
        .await?;

    let lang_row = sqlx::query("SELECT preferred_language FROM users WHERE id = $1")
        .bind(user.user_id)
        .fetch_optional(&state.db)
        .await?;
    let preferred_language = lang_row
        .and_then(|r| r.try_get::<String, _>("preferred_language").ok())
        .unwrap_or_else(|| "en-IN".into());

    if let Some(r) = row {
        return Ok(Json(json!({
            "user_id": user.user_id,
            "email": user.email,
            "preferred_name": r.try_get::<String, _>("preferred_name").unwrap_or_default(),
            "preferred_language": preferred_language,
            "profession": r.try_get::<String, _>("profession").unwrap_or_default(),
            "therapy_focus": r.try_get::<String, _>("therapy_focus").unwrap_or_default()
        })));
    }
    Ok(Json(json!({ "user_id": user.user_id, "email": user.email, "preferred_language": preferred_language })))
}

async fn update_profile(
    State(state): State<AppState>,
    user: AuthUser,
    Json(payload): Json<Value>,
) -> Result<impl IntoResponse, AppError> {
    let preferred_name = payload["preferred_name"].as_str().unwrap_or("");
    let preferred_language = payload["preferred_language"].as_str().unwrap_or("en-IN");
    sqlx::query("UPDATE user_profiles SET preferred_name = $1 WHERE user_id = $2")
        .bind(preferred_name)
        .bind(user.user_id)
        .execute(&state.db)
        .await?;
    sqlx::query("UPDATE users SET preferred_language = $1 WHERE id = $2")
        .bind(preferred_language)
        .bind(user.user_id)
        .execute(&state.db)
        .await?;
    Ok(Json(json!({ "status": "updated" })))
}

async fn submit_onboarding(
    State(state): State<AppState>,
    user: AuthUser,
    Json(payload): Json<Value>,
) -> Result<impl IntoResponse, AppError> {
    let preferred_name = payload["preferred_name"].as_str().unwrap_or("");
    let preferred_language = payload["preferred_language"].as_str().unwrap_or("en-IN");

    let existing = sqlx::query("SELECT id FROM user_onboarding WHERE user_id = $1")
        .bind(user.user_id)
        .fetch_optional(&state.db)
        .await?;

    if existing.is_some() {
        sqlx::query(
            "UPDATE user_onboarding SET preferred_name = $1, language = $2, is_completed = true, completed_at = CURRENT_TIMESTAMP WHERE user_id = $3",
        )
        .bind(preferred_name)
        .bind(preferred_language)
        .bind(user.user_id)
        .execute(&state.db)
        .await?;
    } else {
        sqlx::query(
            "INSERT INTO user_onboarding (user_id, preferred_name, language, is_completed, completed_at) VALUES ($1, $2, $3, true, CURRENT_TIMESTAMP)",
        )
        .bind(user.user_id)
        .bind(preferred_name)
        .bind(preferred_language)
        .execute(&state.db)
        .await?;
    }

    let _ = sqlx::query("UPDATE user_profiles SET preferred_name = $1 WHERE user_id = $2")
        .bind(preferred_name)
        .bind(user.user_id)
        .execute(&state.db)
        .await;
    Ok(Json(json!({ "status": "completed" })))
}

async fn onboarding_status(State(state): State<AppState>, user: AuthUser) -> impl IntoResponse {
    let row = sqlx::query("SELECT is_completed FROM user_onboarding WHERE user_id = $1")
        .bind(user.user_id)
        .fetch_optional(&state.db)
        .await
        .ok()
        .flatten();
    let completed = row
        .and_then(|r| r.try_get::<bool, _>("is_completed").ok())
        .unwrap_or(false);
    Json(json!({ "completed": completed }))
}

#[derive(Deserialize)]
struct AdminLoginPayload {
    email: String,
    password: String,
}

async fn admin_login(
    State(state): State<AppState>,
    Json(payload): Json<AdminLoginPayload>,
) -> Result<impl IntoResponse, AppError> {
    if state.config.admin_email.is_empty()
        || payload.email != state.config.admin_email
        || payload.password != state.config.admin_password
    {
        return Err(AppError::Unauthorized("Invalid admin credentials".into()));
    }
    let (token, _) = create_jwt(0, &payload.email, "admin", "admin", None, &state.config.secret_key, 120)?;
    Ok(Json(json!({ "token": token, "access_token": token, "token_type": "bearer" })))
}

async fn admin_get_feedback_mode(
    State(state): State<AppState>,
    user: AuthUser,
) -> Result<impl IntoResponse, AppError> {
    require_admin(&user)?;
    Ok(get_feedback_mode(State(state)).await)
}

async fn admin_set_feedback_mode(
    State(state): State<AppState>,
    user: AuthUser,
    Json(payload): Json<Value>,
) -> Result<impl IntoResponse, AppError> {
    require_admin(&user)?;
    let mode = payload["mode"].as_str().unwrap_or("new");
    let exists = sqlx::query("SELECT id FROM app_configuration WHERE config_key = 'feedback_flow_version'")
        .fetch_optional(&state.db)
        .await?;
    if exists.is_some() {
        sqlx::query("UPDATE app_configuration SET config_value = $1, updated_at = CURRENT_TIMESTAMP WHERE config_key = 'feedback_flow_version'")
            .bind(mode)
            .execute(&state.db)
            .await?;
    } else {
        sqlx::query("INSERT INTO app_configuration (config_key, config_value, updated_at) VALUES ('feedback_flow_version', $1, CURRENT_TIMESTAMP)")
            .bind(mode)
            .execute(&state.db)
            .await?;
    }
    Ok(Json(json!({ "feedback_flow_version": mode })))
}

async fn admin_consents(
    State(state): State<AppState>,
    user: AuthUser,
) -> Result<impl IntoResponse, AppError> {
    require_admin(&user)?;
    let rows = sqlx::query(
        "SELECT u.id, u.username, o.is_completed, o.completed_at FROM users u LEFT JOIN user_onboarding o ON u.id = o.user_id ORDER BY u.id DESC LIMIT 200",
    )
    .fetch_all(&state.db)
    .await?;
    let consents: Vec<Value> = rows
        .into_iter()
        .map(|r| {
            json!({
                "user_id": r.try_get::<i64, _>("id").unwrap_or(0),
                "username": r.try_get::<String, _>("username").unwrap_or_default(),
                "is_completed": r.try_get::<bool, _>("is_completed").unwrap_or(false)
            })
        })
        .collect();
    Ok(Json(json!({ "consents": consents })))
}

async fn admin_feedback(
    State(state): State<AppState>,
    user: AuthUser,
) -> Result<impl IntoResponse, AppError> {
    require_admin(&user)?;
    let rows = sqlx::query("SELECT id, user_id, content, rating, feedback_type FROM user_feedback ORDER BY id DESC LIMIT 200")
        .fetch_all(&state.db)
        .await?;
    let items: Vec<Value> = rows
        .into_iter()
        .map(|r| {
            let content: String = r.try_get("content").unwrap_or_default();
            let (scrubbed, _) = scrub_pii(&content);
            json!({
                "id": r.try_get::<i64, _>("id").unwrap_or(0),
                "user_id": r.try_get::<i64, _>("user_id").unwrap_or(0),
                "content": scrubbed,
                "rating": r.try_get::<i64, _>("rating").unwrap_or(5),
                "feedback_type": r.try_get::<String, _>("feedback_type").unwrap_or_default()
            })
        })
        .collect();
    Ok(Json(json!({ "feedback": items })))
}

async fn admin_list_users(State(state): State<AppState>, user: AuthUser) -> Result<impl IntoResponse, AppError> {
    require_admin(&user)?;
    let rows = sqlx::query(
        "SELECT id, username, email, is_active, waitlist_status, waitlist_number FROM users ORDER BY id DESC LIMIT 200",
    )
    .fetch_all(&state.db)
    .await?;
    let users: Vec<Value> = rows
        .into_iter()
        .map(|r| {
            let email: String = r.try_get("email").unwrap_or_default();
            let (scrubbed_email, _) = scrub_pii(&email);
            json!({
                "id": r.try_get::<i64, _>("id").unwrap_or(0),
                "username": r.try_get::<String, _>("username").unwrap_or_default(),
                "email": scrubbed_email,
                "is_active": r.try_get::<bool, _>("is_active").unwrap_or(true),
                "waitlist_status": r.try_get::<String, _>("waitlist_status").unwrap_or_default(),
                "waitlist_number": r.try_get::<i64, _>("waitlist_number").ok()
            })
        })
        .collect();
    Ok(Json(json!({ "users": users })))
}

async fn admin_get_user(
    State(state): State<AppState>,
    user: AuthUser,
    Path(id): Path<i64>,
) -> Result<impl IntoResponse, AppError> {
    require_admin(&user)?;
    let r = sqlx::query("SELECT id, username, email, is_active, waitlist_status, waitlist_number FROM users WHERE id = $1")
        .bind(id)
        .fetch_optional(&state.db)
        .await?
        .ok_or_else(|| AppError::NotFound("User".into()))?;
    let (scrubbed_email, _) = scrub_pii(&r.try_get::<String, _>("email").unwrap_or_default());
    Ok(Json(json!({
        "id": r.try_get::<i64, _>("id").unwrap_or(0),
        "username": r.try_get::<String, _>("username").unwrap_or_default(),
        "email": scrubbed_email,
        "is_active": r.try_get::<bool, _>("is_active").unwrap_or(true),
        "waitlist_status": r.try_get::<String, _>("waitlist_status").unwrap_or_default(),
        "waitlist_number": r.try_get::<i64, _>("waitlist_number").ok()
    })))
}

async fn admin_user_sessions(
    State(state): State<AppState>,
    user: AuthUser,
    Path(id): Path<i64>,
) -> Result<impl IntoResponse, AppError> {
    require_admin(&user)?;
    let rows = sqlx::query("SELECT id, session_status, dominant_emotion, risk_level FROM sessions WHERE user_id = $1 ORDER BY id DESC")
        .bind(id)
        .fetch_all(&state.db)
        .await?;
    let sessions: Vec<Value> = rows
        .into_iter()
        .map(|r| {
            json!({
                "id": r.try_get::<i64, _>("id").unwrap_or(0),
                "session_status": r.try_get::<String, _>("session_status").unwrap_or_default(),
                "dominant_emotion": r.try_get::<String, _>("dominant_emotion").unwrap_or_default(),
                "risk_level": r.try_get::<String, _>("risk_level").unwrap_or_default()
            })
        })
        .collect();
    Ok(Json(json!({ "sessions": sessions })))
}

async fn admin_get_session(
    State(state): State<AppState>,
    user: AuthUser,
    Path(id): Path<i64>,
) -> Result<impl IntoResponse, AppError> {
    require_admin(&user)?;
    let rows = sqlx::query("SELECT id, role, content FROM messages WHERE session_id = $1 ORDER BY id ASC")
        .bind(id)
        .fetch_all(&state.db)
        .await?;
    let messages: Vec<Value> = rows
        .into_iter()
        .map(|m| {
            let raw: String = m.try_get("content").unwrap_or_default();
            let dec = decrypt_field(&raw, &state.config.secret_key);
            let (scrubbed, _) = scrub_pii(&dec);
            json!({
                "id": m.try_get::<i64, _>("id").unwrap_or(0),
                "role": m.try_get::<String, _>("role").unwrap_or_default(),
                "content": scrubbed
            })
        })
        .collect();
    Ok(Json(json!({ "session_id": id, "messages": messages })))
}

fn sanitize_csv_cell(val: &str) -> String {
    if val.starts_with(['=', '+', '-', '@', '\t', '\r', '|', '%']) {
        format!("'{val}")
    } else {
        val.to_string()
    }
}

async fn admin_export_user(
    State(state): State<AppState>,
    user: AuthUser,
    Path(id): Path<i64>,
) -> Result<impl IntoResponse, AppError> {
    require_admin(&user)?;
    let rows = sqlx::query("SELECT m.session_id, m.role, m.content FROM messages m JOIN sessions s ON m.session_id = s.id WHERE s.user_id = $1 ORDER BY m.id ASC")
        .bind(id)
        .fetch_all(&state.db)
        .await?;
    let mut csv = String::from("session_id,role,content\n");
    for r in rows {
        let sid: i64 = r.try_get("session_id").unwrap_or(0);
        let role: String = r.try_get("role").unwrap_or_default();
        let raw: String = r.try_get("content").unwrap_or_default();
        let dec = sanitize_csv_cell(&decrypt_field(&raw, &state.config.secret_key)).replace('"', "\"\"");
        csv.push_str(&format!("{sid},\"{role}\",\"{dec}\"\n"));
    }
    Ok(([(header::CONTENT_TYPE, "text/csv")], csv))
}

async fn admin_export_session(
    State(state): State<AppState>,
    user: AuthUser,
    Path(id): Path<i64>,
) -> Result<impl IntoResponse, AppError> {
    require_admin(&user)?;
    let rows = sqlx::query("SELECT role, content FROM messages WHERE session_id = $1 ORDER BY id ASC")
        .bind(id)
        .fetch_all(&state.db)
        .await?;
    let mut csv = String::from("role,content\n");
    for r in rows {
        let role: String = r.try_get("role").unwrap_or_default();
        let raw: String = r.try_get("content").unwrap_or_default();
        let dec = sanitize_csv_cell(&decrypt_field(&raw, &state.config.secret_key)).replace('"', "\"\"");
        csv.push_str(&format!("\"{role}\",\"{dec}\"\n"));
    }
    Ok(([(header::CONTENT_TYPE, "text/csv")], csv))
}

#[derive(Deserialize)]
struct StatusPayload {
    is_active: bool,
}

async fn admin_set_user_status(
    State(state): State<AppState>,
    user: AuthUser,
    Path(id): Path<i64>,
    Json(payload): Json<StatusPayload>,
) -> Result<impl IntoResponse, AppError> {
    require_admin(&user)?;
    sqlx::query("UPDATE users SET is_active = $1 WHERE id = $2")
        .bind(payload.is_active)
        .bind(id)
        .execute(&state.db)
        .await?;
    Ok(Json(json!({ "user_id": id, "is_active": payload.is_active })))
}

#[derive(Deserialize)]
struct WaitlistPayload {
    status: String,
}

async fn admin_set_user_waitlist(
    State(state): State<AppState>,
    user: AuthUser,
    Path(id): Path<i64>,
    Json(payload): Json<WaitlistPayload>,
) -> Result<impl IntoResponse, AppError> {
    require_admin(&user)?;
    sqlx::query("UPDATE users SET waitlist_status = $1 WHERE id = $2")
        .bind(&payload.status)
        .bind(id)
        .execute(&state.db)
        .await?;
    Ok(Json(json!({ "user_id": id, "waitlist_status": payload.status })))
}

#[derive(Deserialize)]
struct BulkIds {
    user_ids: Vec<i64>,
}

async fn admin_bulk_delete(
    State(state): State<AppState>,
    user: AuthUser,
    Json(payload): Json<BulkIds>,
) -> Result<impl IntoResponse, AppError> {
    require_admin(&user)?;
    for id in &payload.user_ids {
        let _ = sqlx::query("DELETE FROM users WHERE id = $1")
            .bind(id)
            .execute(&state.db)
            .await;
    }
    Ok(Json(json!({ "deleted": payload.user_ids.len() })))
}

#[derive(Deserialize)]
struct BulkStatus {
    user_ids: Vec<i64>,
    is_active: bool,
}

async fn admin_bulk_status(
    State(state): State<AppState>,
    user: AuthUser,
    Json(payload): Json<BulkStatus>,
) -> Result<impl IntoResponse, AppError> {
    require_admin(&user)?;
    for id in &payload.user_ids {
        let _ = sqlx::query("UPDATE users SET is_active = $1 WHERE id = $2")
            .bind(payload.is_active)
            .bind(id)
            .execute(&state.db)
            .await;
    }
    Ok(Json(json!({ "updated": payload.user_ids.len() })))
}

async fn admin_all_status(
    State(state): State<AppState>,
    user: AuthUser,
    Json(payload): Json<StatusPayload>,
) -> Result<impl IntoResponse, AppError> {
    require_admin(&user)?;
    sqlx::query("UPDATE users SET is_active = $1")
        .bind(payload.is_active)
        .execute(&state.db)
        .await?;
    Ok(Json(json!({ "is_active": payload.is_active })))
}

#[derive(Deserialize)]
struct BulkWaitlist {
    user_ids: Vec<i64>,
    status: String,
}

async fn admin_bulk_waitlist(
    State(state): State<AppState>,
    user: AuthUser,
    Json(payload): Json<BulkWaitlist>,
) -> Result<impl IntoResponse, AppError> {
    require_admin(&user)?;
    for id in &payload.user_ids {
        let _ = sqlx::query("UPDATE users SET waitlist_status = $1 WHERE id = $2")
            .bind(&payload.status)
            .bind(id)
            .execute(&state.db)
            .await;
    }
    Ok(Json(json!({ "updated": payload.user_ids.len() })))
}

async fn admin_threats(user: AuthUser) -> Result<impl IntoResponse, AppError> {
    require_admin(&user)?;
    Ok(Json(json!(SENTINEL.get_threat_summary())))
}

async fn admin_unban(user: AuthUser, Path(ip): Path<String>) -> Result<impl IntoResponse, AppError> {
    require_admin(&user)?;
    Ok(Json(json!({ "unbanned": SENTINEL.manual_unban(&ip) })))
}

async fn admin_get_maintenance(
    State(state): State<AppState>,
    user: AuthUser,
) -> Result<impl IntoResponse, AppError> {
    require_admin(&user)?;
    Ok(get_maintenance(State(state)).await)
}

async fn admin_set_maintenance(
    State(state): State<AppState>,
    user: AuthUser,
    Json(payload): Json<Value>,
) -> Result<impl IntoResponse, AppError> {
    require_admin(&user)?;
    let enabled = payload["is_enabled"].as_bool().unwrap_or(true);
    let message = payload["message"]
        .as_str()
        .unwrap_or("We are performing scheduled maintenance. Mythri will be back shortly.");
    let _ = sqlx::query(
        "INSERT INTO system_maintenance (is_enabled, message, started_at, updated_at, updated_by) VALUES ($1, $2, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP, 'admin')",
    )
    .bind(enabled)
    .bind(message)
    .execute(&state.db)
    .await?;
    Ok(Json(json!({ "maintenance_mode": enabled, "message": message })))
}

async fn admin_disable_maintenance(
    State(state): State<AppState>,
    user: AuthUser,
) -> Result<impl IntoResponse, AppError> {
    require_admin(&user)?;
    let _ = sqlx::query("UPDATE system_maintenance SET is_enabled = false")
        .execute(&state.db)
        .await;
    Ok(Json(json!({ "maintenance_mode": false })))
}

#[derive(Deserialize)]
struct TelemetryQuery {
    token: Option<String>,
}

async fn telemetry_stream(
    State(state): State<AppState>,
    headers: HeaderMap,
    Query(q): Query<TelemetryQuery>,
) -> Result<Sse<impl Stream<Item = Result<Event, Infallible>>>, AppError> {
    let raw_token = q
        .token
        .or_else(|| {
            headers
                .get(header::AUTHORIZATION)
                .and_then(|v| v.to_str().ok())
                .and_then(|s| s.strip_prefix("Bearer "))
                .map(String::from)
        })
        .ok_or_else(|| AppError::Unauthorized("Admin token required for telemetry stream".into()))?;

    let mut validation = Validation::new(Algorithm::HS256);
    validation.set_issuer(&["mythri-backend"]);
    validation.set_audience(&["mythri-client"]);
    let data = decode::<Claims>(
        &raw_token,
        &DecodingKey::from_secret(state.config.secret_key.as_bytes()),
        &validation,
    )
    .map_err(|_| AppError::Unauthorized("Invalid admin token".into()))?;

    if data.claims.role.as_deref() != Some("admin") {
        return Err(AppError::forbidden("Admin privileges required"));
    }

    let rx = state.telemetry_tx.subscribe();
    let stream = async_stream_telemetry(rx);
    Ok(Sse::new(stream).keep_alive(KeepAlive::default()))
}

fn async_stream_telemetry(
    rx: tokio::sync::broadcast::Receiver<Value>,
) -> impl Stream<Item = Result<Event, Infallible>> {
    futures::stream::unfold(rx, |mut rx| async move {
        match rx.recv().await {
            Ok(val) => {
                let data = val.to_string();
                Some((Ok(Event::default().data(data)), rx))
            }
            Err(_) => None,
        }
    })
}
