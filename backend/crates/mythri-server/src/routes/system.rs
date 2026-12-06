use crate::routes::auth::{create_jwt, AuthUser};
use crate::state::AppState;
use axum::{
    extract::{Path, State},
    response::sse::{Event, KeepAlive, Sse},
    response::IntoResponse,
    routing::{get, post, put},
    Json, Router,
};
use futures::Stream;
use mythri_core::error::AppError;
use mythri_security::pii_scrubber::scrub_pii;
use mythri_security::sentinel::SENTINEL;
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
        .route("/api/admin/users", get(admin_list_users))
        .route("/api/admin/security/threats", get(admin_threats))
        .route("/api/admin/security/unban/{ip}", post(admin_unban))
        .route("/api/admin/maintenance/disable", post(admin_disable_maintenance))
        .route("/api/telemetry/stream", get(telemetry_stream))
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
    let row = sqlx::query("SELECT preferred_name, preferred_language, profession FROM user_profiles WHERE user_id = $1")
        .bind(user.user_id)
        .fetch_optional(&state.db)
        .await?;

    if let Some(r) = row {
        return Ok(Json(json!({
            "user_id": user.user_id,
            "email": user.email,
            "preferred_name": r.try_get::<String, _>("preferred_name").unwrap_or_default(),
            "preferred_language": r.try_get::<String, _>("preferred_language").unwrap_or_else(|_| "en-IN".into()),
            "profession": r.try_get::<String, _>("profession").unwrap_or_default()
        })));
    }
    Ok(Json(json!({ "user_id": user.user_id, "email": user.email, "preferred_language": "en-IN" })))
}

async fn update_profile(
    State(state): State<AppState>,
    user: AuthUser,
    Json(payload): Json<Value>,
) -> Result<impl IntoResponse, AppError> {
    let preferred_name = payload["preferred_name"].as_str().unwrap_or("");
    let preferred_language = payload["preferred_language"].as_str().unwrap_or("en-IN");
    let _ = sqlx::query(
        "UPDATE user_profiles SET preferred_name = $1 WHERE user_id = $2",
    )
    .bind(preferred_name)
    .bind(user.user_id)
    .execute(&state.db)
    .await?;
    let _ = sqlx::query(
        "UPDATE users SET preferred_language = $1 WHERE id = $2",
    )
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
    let _ = sqlx::query(
        "INSERT INTO user_onboarding (user_id, preferred_name, language, is_completed, completed_at) VALUES ($1, $2, $3, true, CURRENT_TIMESTAMP)",
    )
    .bind(user.user_id)
    .bind(preferred_name)
    .bind(preferred_language)
    .execute(&state.db)
    .await;
    let _ = sqlx::query(
        "UPDATE user_profiles SET preferred_name = $1 WHERE user_id = $2",
    )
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
    let completed = row.and_then(|r| r.try_get::<bool, _>("is_completed").ok()).unwrap_or(false);
    Json(json!({ "completed": completed }))
}

#[derive(Deserialize)]
struct AdminLoginPayload {
    email: String,
    password: String,
}

async fn admin_login(State(state): State<AppState>, Json(payload): Json<AdminLoginPayload>) -> Result<impl IntoResponse, AppError> {
    if state.config.admin_email.is_empty()
        || payload.email != state.config.admin_email
        || payload.password != state.config.admin_password
    {
        return Err(AppError::Unauthorized("Invalid admin credentials".into()));
    }
    let (token, _) = create_jwt(0, &payload.email, "admin", &state.config.secret_key, 120)?;
    Ok(Json(json!({ "access_token": token, "token_type": "bearer" })))
}

async fn admin_list_users(State(state): State<AppState>, user: AuthUser) -> Result<impl IntoResponse, AppError> {
    if user.role != "admin" {
        return Err(AppError::forbidden("Admin privileges required"));
    }
    let rows = sqlx::query("SELECT id, email, is_active, waitlist_status FROM users ORDER BY id DESC LIMIT 200")
        .fetch_all(&state.db)
        .await?;
    let users: Vec<Value> = rows
        .into_iter()
        .map(|r| {
            let email: String = r.try_get("email").unwrap_or_default();
            let (scrubbed_email, _) = scrub_pii(&email);
            json!({
                "id": r.try_get::<i64, _>("id").unwrap_or(0),
                "email": scrubbed_email,
                "is_active": r.try_get::<bool, _>("is_active").unwrap_or(true),
                "waitlist_status": r.try_get::<String, _>("waitlist_status").unwrap_or_default()
            })
        })
        .collect();
    Ok(Json(json!({ "users": users })))
}

async fn admin_threats(user: AuthUser) -> Result<impl IntoResponse, AppError> {
    if user.role != "admin" {
        return Err(AppError::forbidden("Admin privileges required"));
    }
    Ok(Json(json!(SENTINEL.get_threat_summary())))
}

async fn admin_unban(user: AuthUser, Path(ip): Path<String>) -> Result<impl IntoResponse, AppError> {
    if user.role != "admin" {
        return Err(AppError::forbidden("Admin privileges required"));
    }
    Ok(Json(json!({ "unbanned": SENTINEL.manual_unban(&ip) })))
}

async fn admin_disable_maintenance(State(state): State<AppState>, user: AuthUser) -> Result<impl IntoResponse, AppError> {
    if user.role != "admin" {
        return Err(AppError::forbidden("Admin privileges required"));
    }
    let _ = sqlx::query("UPDATE system_maintenance SET is_enabled = false")
        .execute(&state.db)
        .await;
    Ok(Json(json!({ "maintenance_mode": false })))
}

async fn telemetry_stream(
    State(state): State<AppState>,
) -> Sse<impl Stream<Item = Result<Event, Infallible>>> {
    let mut rx = state.telemetry_tx.subscribe();
    let stream = async_stream_telemetry(rx);
    Sse::new(stream).keep_alive(KeepAlive::default())
}

fn async_stream_telemetry(
    mut rx: tokio::sync::broadcast::Receiver<Value>,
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
