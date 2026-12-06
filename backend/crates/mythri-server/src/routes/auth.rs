use crate::state::AppState;
use axum::{
    extract::{FromRequestParts, State},
    http::{header, request::Parts, HeaderMap, HeaderValue, StatusCode},
    response::IntoResponse,
    routing::{get, post},
    Json, Router,
};
use chrono::{Duration, Utc};
use jsonwebtoken::{decode, encode, Algorithm, DecodingKey, EncodingKey, Header, Validation};
use mythri_core::error::AppError;
use mythri_security::sentinel::SENTINEL;
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use sqlx::{AnyPool, Row};
use std::time::Instant;
use uuid::Uuid;

pub fn router() -> Router<AppState> {
    Router::new()
        .route("/register", post(register))
        .route("/login", post(login))
        .route("/google", post(google_login))
        .route("/refresh", post(refresh_token))
        .route("/logout", post(logout))
        .route("/ws-ticket", post(issue_ws_ticket))
        .route("/me", get(get_me))
        .route("/forgot-password", post(forgot_password))
        .route("/waitlist/complete", post(complete_waitlist))
        .route("/report-issue", post(report_issue))
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct Claims {
    pub sub: String,
    pub email: Option<String>,
    pub username: Option<String>,
    pub role: Option<String>,
    pub jti: String,
    pub family: Option<String>,
    pub iss: String,
    pub aud: String,
    pub exp: i64,
}

pub struct AuthUser {
    pub user_id: i64,
    pub email: String,
    pub username: String,
    pub role: String,
}

impl FromRequestParts<AppState> for AuthUser {
    type Rejection = AppError;

    async fn from_request_parts(parts: &mut Parts, state: &AppState) -> Result<Self, Self::Rejection> {
        let auth_header = parts
            .headers
            .get("authorization")
            .and_then(|v| v.to_str().ok())
            .ok_or_else(|| AppError::Unauthorized("Missing Authorization header".into()))?;

        let token = auth_header
            .strip_prefix("Bearer ")
            .ok_or_else(|| AppError::Unauthorized("Invalid Bearer token".into()))?;

        let mut validation = Validation::new(Algorithm::HS256);
        validation.set_issuer(&["mythri-backend"]);
        validation.set_audience(&["mythri-client"]);

        let data = decode::<Claims>(
            token,
            &DecodingKey::from_secret(state.config.secret_key.as_bytes()),
            &validation,
        )
        .map_err(|_| AppError::Unauthorized("Invalid or expired token".into()))?;

        if state.revoked_jtis.contains_key(&data.claims.jti) {
            return Err(AppError::Unauthorized("Token has been revoked".into()));
        }

        let user_id: i64 = data
            .claims
            .sub
            .parse()
            .map_err(|_| AppError::Unauthorized("Invalid subject".into()))?;

        Ok(AuthUser {
            user_id,
            email: data.claims.email.unwrap_or_default(),
            username: data.claims.username.unwrap_or_default(),
            role: data.claims.role.unwrap_or_else(|| "user".into()),
        })
    }
}

pub fn create_jwt(
    user_id: i64,
    email: &str,
    username: &str,
    role: &str,
    family: Option<String>,
    secret: &str,
    ttl_mins: i64,
) -> Result<(String, String), AppError> {
    let jti = Uuid::new_v4().to_string();
    let exp = (Utc::now() + Duration::minutes(ttl_mins)).timestamp();
    let claims = Claims {
        sub: user_id.to_string(),
        email: Some(email.to_string()),
        username: Some(username.to_string()),
        role: Some(role.to_string()),
        jti: jti.clone(),
        family,
        iss: "mythri-backend".to_string(),
        aud: "mythri-client".to_string(),
        exp,
    };
    let token = encode(
        &Header::default(),
        &claims,
        &EncodingKey::from_secret(secret.as_bytes()),
    )
    .map_err(|e| AppError::Internal(e.to_string()))?;
    Ok((token, jti))
}

fn extract_cookie(headers: &HeaderMap, name: &str) -> Option<String> {
    let cookie_header = headers.get(header::COOKIE)?.to_str().ok()?;
    for part in cookie_header.split(';') {
        let mut kv = part.trim().splitn(2, '=');
        if let (Some(k), Some(v)) = (kv.next(), kv.next()) {
            if k.trim() == name && !v.trim().is_empty() {
                return Some(v.trim().to_string());
            }
        }
    }
    None
}

fn build_refresh_cookie(token: &str, is_prod: bool, max_age_secs: i64) -> String {
    if is_prod {
        format!(
            "refresh_token={token}; HttpOnly; Secure; SameSite=None; Max-Age={max_age_secs}; Path=/"
        )
    } else {
        format!(
            "refresh_token={token}; HttpOnly; SameSite=Lax; Max-Age={max_age_secs}; Path=/"
        )
    }
}

async fn store_refresh_token(
    pool: &AnyPool,
    user_id: i64,
    jti: &str,
    family: &str,
) -> Result<(), AppError> {
    let expires_at = (Utc::now() + Duration::days(7)).to_rfc3339();
    sqlx::query(
        "INSERT INTO refresh_tokens (jti, family, user_id, issued_at, expires_at, revoked)
         VALUES ($1, $2, $3, CURRENT_TIMESTAMP, $4, false)",
    )
    .bind(jti)
    .bind(family)
    .bind(user_id)
    .bind(expires_at)
    .execute(pool)
    .await?;
    Ok(())
}

async fn check_needs_onboarding(pool: &AnyPool, user_id: i64) -> bool {
    let row = sqlx::query("SELECT is_completed FROM user_onboarding WHERE user_id = $1")
        .bind(user_id)
        .fetch_optional(pool)
        .await
        .ok()
        .flatten();
    match row {
        Some(r) => !r.try_get::<bool, _>("is_completed").unwrap_or(false),
        None => true,
    }
}

fn client_ip_from_headers(headers: &HeaderMap) -> String {
    if let Some(xff) = headers.get("x-forwarded-for").and_then(|v| v.to_str().ok()) {
        if let Some(first) = xff.split(',').next() {
            let trimmed = first.trim();
            if !trimmed.is_empty() {
                return trimmed.to_string();
            }
        }
    }
    "127.0.0.1".to_string()
}

#[derive(Deserialize)]
struct RegisterPayload {
    username: String,
    email: String,
    password: String,
    #[serde(default = "default_lang")]
    preferred_language: String,
}

fn default_lang() -> String {
    "en-IN".to_string()
}

async fn register(
    State(state): State<AppState>,
    Json(payload): Json<RegisterPayload>,
) -> Result<impl IntoResponse, AppError> {
    if sqlx::query("SELECT id FROM users WHERE email = $1")
        .bind(&payload.email)
        .fetch_optional(&state.db)
        .await?
        .is_some()
    {
        return Err(AppError::bad_request("Email already registered"));
    }

    if sqlx::query("SELECT id FROM users WHERE username = $1")
        .bind(&payload.username)
        .fetch_optional(&state.db)
        .await?
        .is_some()
    {
        return Err(AppError::bad_request("Username already taken"));
    }

    // Must succeed in Firebase first
    state
        .firebase
        .sign_up(&payload.email, &payload.password)
        .await
        .map_err(|e| AppError::bad_request(e.to_string()))?;

    let max_row = sqlx::query("SELECT COALESCE(MAX(waitlist_number), 0) AS max_num FROM users")
        .fetch_one(&state.db)
        .await?;
    let next_waitlist_number: i64 = max_row.try_get::<i64, _>("max_num").unwrap_or(0) + 1;

    sqlx::query(
        "INSERT INTO users (username, email, hashed_password, preferred_language, is_active, waitlist_status, waitlist_number, created_at, updated_at)
         VALUES ($1, $2, 'firebase_managed', $3, true, 'waitlisted', $4, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)",
    )
    .bind(&payload.username)
    .bind(&payload.email)
    .bind(&payload.preferred_language)
    .bind(next_waitlist_number)
    .execute(&state.db)
    .await?;

    let row = sqlx::query("SELECT id FROM users WHERE email = $1")
        .bind(&payload.email)
        .fetch_one(&state.db)
        .await?;
    let user_id: i64 = row.try_get("id")?;

    let _ = sqlx::query(
        "INSERT INTO user_profiles (user_id, preferred_name, full_name, created_at, updated_at)
         VALUES ($1, $2, $2, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)",
    )
    .bind(user_id)
    .bind(&payload.username)
    .execute(&state.db)
    .await;

    let _ = sqlx::query(
        "INSERT INTO user_onboarding (user_id, preferred_name, language, is_completed, conversation_style, completed_at)
         VALUES ($1, $2, $3, true, 'auto_adaptive', CURRENT_TIMESTAMP)",
    )
    .bind(user_id)
    .bind(&payload.username)
    .bind(&payload.preferred_language)
    .execute(&state.db)
    .await;

    let family = Uuid::new_v4().to_string();
    let (access_token, _) = create_jwt(
        user_id,
        &payload.email,
        &payload.username,
        "user",
        None,
        &state.config.secret_key,
        30,
    )?;
    let (refresh_str, refresh_jti) = create_jwt(
        user_id,
        &payload.email,
        &payload.username,
        "user",
        Some(family.clone()),
        &state.config.secret_key,
        60 * 24 * 7,
    )?;
    store_refresh_token(&state.db, user_id, &refresh_jti, &family).await?;

    let cookie = build_refresh_cookie(&refresh_str, state.config.is_production(), 7 * 24 * 3600);
    let mut headers = HeaderMap::new();
    headers.insert(
        header::SET_COOKIE,
        HeaderValue::from_str(&cookie).map_err(|e| AppError::Internal(e.to_string()))?,
    );

    Ok((
        StatusCode::OK,
        headers,
        Json(json!({
            "access_token": access_token,
            "token_type": "bearer",
            "username": payload.username,
            "needs_onboarding": false,
            "waitlist_status": "waitlisted",
            "waitlist_number": next_waitlist_number
        })),
    ))
}

#[derive(Deserialize)]
struct LoginPayload {
    email: String,
    password: String,
}

async fn login(
    State(state): State<AppState>,
    req_headers: HeaderMap,
    Json(payload): Json<LoginPayload>,
) -> Result<impl IntoResponse, AppError> {
    let ip = client_ip_from_headers(&req_headers);

    if let Err(e) = state
        .firebase
        .sign_in_with_password(&payload.email, &payload.password)
        .await
    {
        SENTINEL.record_event(&ip, "LOGIN_FAILED", &payload.email);
        return Err(AppError::Unauthorized(e.to_string()));
    }

    let row = sqlx::query(
        "SELECT id, username, is_active, waitlist_status, waitlist_number FROM users WHERE email = $1",
    )
    .bind(&payload.email)
    .fetch_optional(&state.db)
    .await?
    .ok_or_else(|| {
        SENTINEL.record_event(&ip, "LOGIN_FAILED", &payload.email);
        AppError::Unauthorized("Invalid email or password".into())
    })?;

    let user_id: i64 = row.try_get("id")?;
    let username: String = row.try_get("username").unwrap_or_default();
    let is_active: bool = row.try_get("is_active").unwrap_or(true);
    let waitlist_status: String = row
        .try_get("waitlist_status")
        .unwrap_or_else(|_| "approved".into());
    let waitlist_number: Option<i64> = row.try_get("waitlist_number").ok();

    if !is_active {
        return Err(AppError::forbidden("You are not allowed to access right now"));
    }

    let needs_onboarding = check_needs_onboarding(&state.db, user_id).await;
    let family = Uuid::new_v4().to_string();
    let (access_token, _) = create_jwt(
        user_id,
        &payload.email,
        &username,
        "user",
        None,
        &state.config.secret_key,
        30,
    )?;
    let (refresh_str, refresh_jti) = create_jwt(
        user_id,
        &payload.email,
        &username,
        "user",
        Some(family.clone()),
        &state.config.secret_key,
        60 * 24 * 7,
    )?;
    store_refresh_token(&state.db, user_id, &refresh_jti, &family).await?;

    let cookie = build_refresh_cookie(&refresh_str, state.config.is_production(), 7 * 24 * 3600);
    let mut headers = HeaderMap::new();
    headers.insert(
        header::SET_COOKIE,
        HeaderValue::from_str(&cookie).map_err(|e| AppError::Internal(e.to_string()))?,
    );

    Ok((
        StatusCode::OK,
        headers,
        Json(json!({
            "access_token": access_token,
            "token_type": "bearer",
            "username": username,
            "needs_onboarding": needs_onboarding,
            "waitlist_status": waitlist_status,
            "waitlist_number": waitlist_number
        })),
    ))
}

#[derive(Deserialize)]
struct GooglePayload {
    #[serde(rename = "idToken")]
    id_token: String,
}

async fn google_login(
    State(state): State<AppState>,
    Json(payload): Json<GooglePayload>,
) -> Result<impl IntoResponse, AppError> {
    let verified = state
        .firebase
        .lookup_id_token(&payload.id_token)
        .await
        .map_err(|_| AppError::Unauthorized("Invalid Google token".into()))?;

    let existing = sqlx::query(
        "SELECT id, username, is_active, waitlist_status, waitlist_number FROM users WHERE email = $1",
    )
    .bind(&verified.email)
    .fetch_optional(&state.db)
    .await?;

    let (user_id, username, waitlist_status, waitlist_number) = if let Some(row) = existing {
        let is_active: bool = row.try_get("is_active").unwrap_or(true);
        if !is_active {
            return Err(AppError::forbidden("You are not allowed to access right now"));
        }
        (
            row.try_get::<i64, _>("id")?,
            row.try_get::<String, _>("username").unwrap_or_default(),
            row.try_get::<String, _>("waitlist_status")
                .unwrap_or_else(|_| "approved".into()),
            row.try_get::<i64, _>("waitlist_number").ok(),
        )
    } else {
        let base: String = verified
            .display_name
            .replace(' ', "")
            .to_lowercase()
            .chars()
            .take(40)
            .collect();
        let base_username = if base.is_empty() {
            verified
                .email
                .split('@')
                .next()
                .unwrap_or("user")
                .to_string()
        } else {
            base
        };

        let mut candidate = base_username.clone();
        let mut counter = 1;
        while sqlx::query("SELECT id FROM users WHERE username = $1")
            .bind(&candidate)
            .fetch_optional(&state.db)
            .await?
            .is_some()
        {
            candidate = format!("{base_username}{counter}");
            counter += 1;
        }

        let max_row = sqlx::query("SELECT COALESCE(MAX(waitlist_number), 0) AS max_num FROM users")
            .fetch_one(&state.db)
            .await?;
        let next_waitlist_number: i64 = max_row.try_get::<i64, _>("max_num").unwrap_or(0) + 1;

        sqlx::query(
            "INSERT INTO users (username, email, hashed_password, preferred_language, is_active, waitlist_status, waitlist_number, created_at, updated_at)
             VALUES ($1, $2, 'firebase_google_managed', 'en-IN', true, 'waitlisted', $3, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)",
        )
        .bind(&candidate)
        .bind(&verified.email)
        .bind(next_waitlist_number)
        .execute(&state.db)
        .await?;

        let row = sqlx::query("SELECT id FROM users WHERE email = $1")
            .bind(&verified.email)
            .fetch_one(&state.db)
            .await?;
        (
            row.try_get::<i64, _>("id")?,
            candidate,
            "waitlisted".to_string(),
            Some(next_waitlist_number),
        )
    };

    let needs_onboarding = check_needs_onboarding(&state.db, user_id).await;
    let family = Uuid::new_v4().to_string();
    let (access_token, _) = create_jwt(
        user_id,
        &verified.email,
        &username,
        "user",
        None,
        &state.config.secret_key,
        30,
    )?;
    let (refresh_str, refresh_jti) = create_jwt(
        user_id,
        &verified.email,
        &username,
        "user",
        Some(family.clone()),
        &state.config.secret_key,
        60 * 24 * 7,
    )?;
    store_refresh_token(&state.db, user_id, &refresh_jti, &family).await?;

    let cookie = build_refresh_cookie(&refresh_str, state.config.is_production(), 7 * 24 * 3600);
    let mut headers = HeaderMap::new();
    headers.insert(
        header::SET_COOKIE,
        HeaderValue::from_str(&cookie).map_err(|e| AppError::Internal(e.to_string()))?,
    );

    Ok((
        StatusCode::OK,
        headers,
        Json(json!({
            "access_token": access_token,
            "token_type": "bearer",
            "username": username,
            "needs_onboarding": needs_onboarding,
            "waitlist_status": waitlist_status,
            "waitlist_number": waitlist_number
        })),
    ))
}

async fn refresh_token(
    State(state): State<AppState>,
    req_headers: HeaderMap,
) -> Result<impl IntoResponse, AppError> {
    let ip = client_ip_from_headers(&req_headers);
    let raw_token = extract_cookie(&req_headers, "refresh_token")
        .ok_or_else(|| AppError::Unauthorized("Refresh token missing".into()))?;

    let mut validation = Validation::new(Algorithm::HS256);
    validation.set_issuer(&["mythri-backend"]);
    validation.set_audience(&["mythri-client"]);

    let data = decode::<Claims>(
        &raw_token,
        &DecodingKey::from_secret(state.config.secret_key.as_bytes()),
        &validation,
    )
    .map_err(|_| {
        SENTINEL.record_event(&ip, "TOKEN_REUSE_DETECTED", "Invalid refresh JWT");
        AppError::Unauthorized("Invalid or expired refresh token. Please log in again.".into())
    })?;

    let jti = &data.claims.jti;
    let family = data
        .claims
        .family
        .clone()
        .unwrap_or_else(|| Uuid::new_v4().to_string());

    let db_row = sqlx::query("SELECT user_id, revoked FROM refresh_tokens WHERE jti = $1")
        .bind(jti)
        .fetch_optional(&state.db)
        .await?;

    match db_row {
        Some(r) => {
            let revoked: bool = r.try_get("revoked").unwrap_or(true);
            if revoked {
                let _ = sqlx::query(
                    "UPDATE refresh_tokens SET revoked = true, revoked_at = CURRENT_TIMESTAMP, revoke_reason = 'reuse_detected' WHERE family = $1",
                )
                .bind(&family)
                .execute(&state.db)
                .await;
                SENTINEL.record_event(&ip, "TOKEN_REUSE_DETECTED", "Refresh token replayed");
                return Err(AppError::Unauthorized(
                    "Invalid or expired refresh token. Please log in again.".into(),
                ));
            }
            let _ = sqlx::query(
                "UPDATE refresh_tokens SET revoked = true, revoked_at = CURRENT_TIMESTAMP, revoke_reason = 'rotated' WHERE jti = $1",
            )
            .bind(jti)
            .execute(&state.db)
            .await;
        }
        None => {
            SENTINEL.record_event(&ip, "TOKEN_REUSE_DETECTED", "Unknown refresh JTI");
            return Err(AppError::Unauthorized(
                "Invalid or expired refresh token. Please log in again.".into(),
            ));
        }
    }

    let user_id: i64 = data.claims.sub.parse().unwrap_or(0);
    let user_row = sqlx::query(
        "SELECT username, email, is_active, waitlist_status, waitlist_number FROM users WHERE id = $1",
    )
    .bind(user_id)
    .fetch_optional(&state.db)
    .await?
    .ok_or_else(|| AppError::Unauthorized("Session invalid. Please log in again.".into()))?;

    if !user_row.try_get::<bool, _>("is_active").unwrap_or(false) {
        return Err(AppError::Unauthorized("Session invalid. Please log in again.".into()));
    }

    let username: String = user_row.try_get("username").unwrap_or_default();
    let email: String = user_row.try_get("email").unwrap_or_default();
    let waitlist_status: String = user_row
        .try_get("waitlist_status")
        .unwrap_or_else(|_| "approved".into());
    let waitlist_number: Option<i64> = user_row.try_get("waitlist_number").ok();

    let (new_access, _) = create_jwt(
        user_id,
        &email,
        &username,
        "user",
        None,
        &state.config.secret_key,
        30,
    )?;
    let (new_refresh, new_jti) = create_jwt(
        user_id,
        &email,
        &username,
        "user",
        Some(family.clone()),
        &state.config.secret_key,
        60 * 24 * 7,
    )?;
    store_refresh_token(&state.db, user_id, &new_jti, &family).await?;

    let cookie = build_refresh_cookie(&new_refresh, state.config.is_production(), 7 * 24 * 3600);
    let mut headers = HeaderMap::new();
    headers.insert(
        header::SET_COOKIE,
        HeaderValue::from_str(&cookie).map_err(|e| AppError::Internal(e.to_string()))?,
    );

    Ok((
        StatusCode::OK,
        headers,
        Json(json!({
            "access_token": new_access,
            "token_type": "bearer",
            "username": username,
            "waitlist_status": waitlist_status,
            "waitlist_number": waitlist_number
        })),
    ))
}

async fn logout(State(state): State<AppState>, req_headers: HeaderMap) -> impl IntoResponse {
    if let Some(raw_token) = extract_cookie(&req_headers, "refresh_token") {
        let mut validation = Validation::new(Algorithm::HS256);
        validation.set_issuer(&["mythri-backend"]);
        validation.set_audience(&["mythri-client"]);
        if let Ok(data) = decode::<Claims>(
            &raw_token,
            &DecodingKey::from_secret(state.config.secret_key.as_bytes()),
            &validation,
        ) {
            let _ = sqlx::query(
                "UPDATE refresh_tokens SET revoked = true, revoked_at = CURRENT_TIMESTAMP, revoke_reason = 'logout' WHERE jti = $1",
            )
            .bind(&data.claims.jti)
            .execute(&state.db)
            .await;
            state.revoked_jtis.insert(data.claims.jti, data.claims.exp);
        }
    }

    let clear_cookie = build_refresh_cookie("", state.config.is_production(), 0);
    let mut headers = HeaderMap::new();
    if let Ok(val) = HeaderValue::from_str(&clear_cookie) {
        headers.insert(header::SET_COOKIE, val);
    }
    (headers, Json(json!({ "status": "logged_out" })))
}

async fn issue_ws_ticket(State(state): State<AppState>, user: AuthUser) -> impl IntoResponse {
    let ticket = Uuid::new_v4().to_string();
    state
        .ws_tickets
        .insert(ticket.clone(), (user.user_id, Instant::now()));
    Json(json!({ "ticket": ticket }))
}

async fn get_me(State(state): State<AppState>, user: AuthUser) -> Result<impl IntoResponse, AppError> {
    let row = sqlx::query(
        "SELECT id, username, email, preferred_language, is_active, waitlist_status, waitlist_number FROM users WHERE id = $1",
    )
    .bind(user.user_id)
    .fetch_optional(&state.db)
    .await?
    .ok_or_else(|| AppError::NotFound("User".into()))?;

    let needs_onboarding = check_needs_onboarding(&state.db, user.user_id).await;
    Ok(Json(json!({
        "id": row.try_get::<i64, _>("id")?,
        "username": row.try_get::<String, _>("username").unwrap_or_default(),
        "email": row.try_get::<String, _>("email").unwrap_or_default(),
        "preferred_language": row.try_get::<String, _>("preferred_language").unwrap_or_else(|_| "en-IN".into()),
        "is_active": row.try_get::<bool, _>("is_active").unwrap_or(true),
        "waitlist_status": row.try_get::<String, _>("waitlist_status").unwrap_or_else(|_| "approved".into()),
        "waitlist_number": row.try_get::<i64, _>("waitlist_number").ok(),
        "needs_onboarding": needs_onboarding
    })))
}

#[derive(Deserialize)]
struct ForgotPayload {
    email: String,
}

async fn forgot_password(
    State(state): State<AppState>,
    Json(payload): Json<ForgotPayload>,
) -> impl IntoResponse {
    let _ = state.firebase.send_password_reset(&payload.email).await;
    Json(json!({ "message": "If the account exists, a reset email has been sent." }))
}

async fn complete_waitlist(
    State(state): State<AppState>,
    user: AuthUser,
    Json(payload): Json<Value>,
) -> Result<impl IntoResponse, AppError> {
    let profession = payload["profession"].as_str().unwrap_or("");
    let therapy_focus = payload["therapy_focus"].as_str().unwrap_or("");
    let _ = sqlx::query(
        "UPDATE user_profiles SET profession = $1, therapy_focus = $2, updated_at = CURRENT_TIMESTAMP WHERE user_id = $3",
    )
    .bind(profession)
    .bind(therapy_focus)
    .bind(user.user_id)
    .execute(&state.db)
    .await;

    Ok(Json(json!({ "status": "completed" })))
}

async fn report_issue(user: AuthUser, Json(payload): Json<Value>) -> impl IntoResponse {
    tracing::warn!(user_id = user.user_id, issue = %payload, "User issue reported");
    Json(json!({ "status": "received" }))
}
