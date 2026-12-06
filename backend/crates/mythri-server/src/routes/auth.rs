use crate::state::AppState;
use argon2::{
    password_hash::{rand_core::OsRng, PasswordHash, PasswordHasher, PasswordVerifier, SaltString},
    Argon2,
};
use axum::{
    extract::{FromRequestParts, State},
    http::{request::Parts, HeaderMap, StatusCode},
    response::IntoResponse,
    routing::{get, post},
    Json, Router,
};
use chrono::{Duration, Utc};
use jsonwebtoken::{decode, encode, Algorithm, DecodingKey, EncodingKey, Header, Validation};
use mythri_core::error::AppError;
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use sqlx::Row;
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
        .route("/report-issue", post(report_issue))
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct Claims {
    pub sub: String,
    pub email: Option<String>,
    pub role: Option<String>,
    pub jti: String,
    pub iss: String,
    pub aud: String,
    pub exp: i64,
}

pub struct AuthUser {
    pub user_id: i64,
    pub email: String,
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
            role: data.claims.role.unwrap_or_else(|| "user".into()),
        })
    }
}

pub fn create_jwt(user_id: i64, email: &str, role: &str, secret: &str, ttl_mins: i64) -> Result<(String, String), AppError> {
    let jti = Uuid::new_v4().to_string();
    let exp = (Utc::now() + Duration::minutes(ttl_mins)).timestamp();
    let claims = Claims {
        sub: user_id.to_string(),
        email: Some(email.to_string()),
        role: Some(role.to_string()),
        jti: jti.clone(),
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

#[derive(Deserialize)]
struct AuthPayload {
    email: String,
    password: String,
    full_name: Option<String>,
}

async fn register(State(state): State<AppState>, Json(payload): Json<AuthPayload>) -> Result<impl IntoResponse, AppError> {
    let salt = SaltString::generate(&mut OsRng);
    let hash = Argon2::default()
        .hash_password(payload.password.as_bytes(), &salt)
        .map_err(|e| AppError::Internal(e.to_string()))?
        .to_string();

    let _ = state.firebase.sign_up(&payload.email, &payload.password).await;

    sqlx::query(
        "INSERT INTO users (email, hashed_password, full_name, is_active, waitlist_status, created_at)
         VALUES ($1, $2, $3, true, 'approved', CURRENT_TIMESTAMP)",
    )
    .bind(&payload.email)
    .bind(&hash)
    .bind(payload.full_name.unwrap_or_default())
    .execute(&state.db)
    .await?;

    let row = sqlx::query("SELECT id FROM users WHERE email = $1")
        .bind(&payload.email)
        .fetch_one(&state.db)
        .await?;
    let user_id: i64 = row.try_get("id")?;
    let (access_token, _) = create_jwt(user_id, &payload.email, "user", &state.config.secret_key, 30)?;

    Ok((
        StatusCode::CREATED,
        Json(json!({ "access_token": access_token, "token_type": "bearer", "user_id": user_id })),
    ))
}

async fn login(State(state): State<AppState>, Json(payload): Json<AuthPayload>) -> Result<impl IntoResponse, AppError> {
    let row = sqlx::query("SELECT id, hashed_password, is_active, waitlist_status FROM users WHERE email = $1")
        .bind(&payload.email)
        .fetch_optional(&state.db)
        .await?
        .ok_or_else(|| AppError::Unauthorized("Invalid credentials".into()))?;

    let user_id: i64 = row.try_get("id")?;
    let hashed: String = row.try_get("hashed_password").unwrap_or_default();
    let is_active: bool = row.try_get("is_active").unwrap_or(true);
    let waitlist_status: String = row.try_get("waitlist_status").unwrap_or_else(|_| "approved".into());

    if !is_active {
        return Err(AppError::forbidden("Account is restricted"));
    }

    let parsed = PasswordHash::new(&hashed).map_err(|_| AppError::Unauthorized("Invalid credentials".into()))?;
    Argon2::default()
        .verify_password(payload.password.as_bytes(), &parsed)
        .map_err(|_| AppError::Unauthorized("Invalid credentials".into()))?;

    let (access_token, _) = create_jwt(user_id, &payload.email, "user", &state.config.secret_key, 30)?;
    let (refresh_token, jti) = create_jwt(user_id, &payload.email, "user", &state.config.secret_key, 60 * 24 * 14)?;

    Ok(Json(json!({
        "access_token": access_token,
        "refresh_token": refresh_token,
        "refresh_jti": jti,
        "token_type": "bearer",
        "waitlist_status": waitlist_status
    })))
}

#[derive(Deserialize)]
struct GooglePayload {
    email: String,
    full_name: Option<String>,
}

async fn google_login(State(state): State<AppState>, Json(payload): Json<GooglePayload>) -> Result<impl IntoResponse, AppError> {
    let existing = sqlx::query("SELECT id, is_active, waitlist_status FROM users WHERE email = $1")
        .bind(&payload.email)
        .fetch_optional(&state.db)
        .await?;

    let (user_id, waitlist_status) = if let Some(row) = existing {
        let is_active: bool = row.try_get("is_active").unwrap_or(true);
        if !is_active {
            return Err(AppError::forbidden("Account is restricted"));
        }
        (
            row.try_get::<i64, _>("id")?,
            row.try_get::<String, _>("waitlist_status").unwrap_or_else(|_| "approved".into()),
        )
    } else {
        sqlx::query(
            "INSERT INTO users (email, hashed_password, full_name, is_active, waitlist_status, created_at)
             VALUES ($1, '', $2, true, 'approved', CURRENT_TIMESTAMP)",
        )
        .bind(&payload.email)
        .bind(payload.full_name.unwrap_or_default())
        .execute(&state.db)
        .await?;
        let row = sqlx::query("SELECT id FROM users WHERE email = $1")
            .bind(&payload.email)
            .fetch_one(&state.db)
            .await?;
        (row.try_get::<i64, _>("id")?, "approved".to_string())
    };

    let (access_token, _) = create_jwt(user_id, &payload.email, "user", &state.config.secret_key, 30)?;
    Ok(Json(json!({
        "access_token": access_token,
        "token_type": "bearer",
        "waitlist_status": waitlist_status
    })))
}

async fn refresh_token(State(state): State<AppState>, headers: HeaderMap) -> Result<impl IntoResponse, AppError> {
    let token = headers
        .get("authorization")
        .and_then(|v| v.to_str().ok())
        .and_then(|s| s.strip_prefix("Bearer "))
        .ok_or_else(|| AppError::Unauthorized("Missing refresh token".into()))?;

    let mut validation = Validation::new(Algorithm::HS256);
    validation.set_issuer(&["mythri-backend"]);
    validation.set_audience(&["mythri-client"]);

    let data = decode::<Claims>(
        token,
        &DecodingKey::from_secret(state.config.secret_key.as_bytes()),
        &validation,
    )
    .map_err(|_| AppError::Unauthorized("Invalid refresh token".into()))?;

    let user_id: i64 = data.claims.sub.parse().unwrap_or(0);
    let email = data.claims.email.unwrap_or_default();
    let (new_access, _) = create_jwt(user_id, &email, "user", &state.config.secret_key, 30)?;
    Ok(Json(json!({ "access_token": new_access, "token_type": "bearer" })))
}

async fn logout(State(state): State<AppState>, headers: HeaderMap) -> impl IntoResponse {
    if let Some(token) = headers
        .get("authorization")
        .and_then(|v| v.to_str().ok())
        .and_then(|s| s.strip_prefix("Bearer "))
    {
        let mut validation = Validation::new(Algorithm::HS256);
        validation.set_issuer(&["mythri-backend"]);
        validation.set_audience(&["mythri-client"]);
        if let Ok(data) = decode::<Claims>(
            token,
            &DecodingKey::from_secret(state.config.secret_key.as_bytes()),
            &validation,
        ) {
            state.revoked_jtis.insert(data.claims.jti, data.claims.exp);
        }
    }
    Json(json!({ "status": "logged_out" }))
}

async fn issue_ws_ticket(State(state): State<AppState>, user: AuthUser) -> impl IntoResponse {
    let ticket = Uuid::new_v4().to_string();
    state.ws_tickets.insert(ticket.clone(), (user.user_id, Instant::now()));
    Json(json!({ "ticket": ticket }))
}

async fn get_me(State(state): State<AppState>, user: AuthUser) -> Result<impl IntoResponse, AppError> {
    let row = sqlx::query("SELECT id, email, full_name, is_active, waitlist_status FROM users WHERE id = $1")
        .bind(user.user_id)
        .fetch_optional(&state.db)
        .await?
        .ok_or_else(|| AppError::NotFound("User".into()))?;

    Ok(Json(json!({
        "id": row.try_get::<i64, _>("id")?,
        "email": row.try_get::<String, _>("email").unwrap_or_default(),
        "full_name": row.try_get::<String, _>("full_name").unwrap_or_default(),
        "is_active": row.try_get::<bool, _>("is_active").unwrap_or(true),
        "waitlist_status": row.try_get::<String, _>("waitlist_status").unwrap_or_else(|_| "approved".into())
    })))
}

#[derive(Deserialize)]
struct ForgotPayload {
    email: String,
}

async fn forgot_password(State(state): State<AppState>, Json(payload): Json<ForgotPayload>) -> impl IntoResponse {
    let _ = state.firebase.send_password_reset(&payload.email).await;
    Json(json!({ "message": "If the account exists, a reset email has been sent." }))
}

async fn report_issue(user: AuthUser, Json(payload): Json<Value>) -> impl IntoResponse {
    tracing::warn!(user_id = user.user_id, issue = %payload, "User issue reported");
    Json(json!({ "status": "received" }))
}
