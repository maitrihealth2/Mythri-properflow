use crate::state::AppState;
use axum::{extract::State, http::StatusCode, response::IntoResponse, Json};
use serde_json::json;

pub async fn health(State(state): State<AppState>) -> impl IntoResponse {
    let rag_ok = state.rag.health().await;
    let db_ok = sqlx::query("SELECT 1").execute(&state.db).await.is_ok();
    let status = if db_ok {
        StatusCode::OK
    } else {
        StatusCode::SERVICE_UNAVAILABLE
    };
    (
        status,
        Json(json!({
            "status": if db_ok { "healthy" } else { "degraded" },
            "engine": "rust-axum",
            "database": db_ok,
            "rag_sidecar": rag_ok
        })),
    )
}

pub async fn root() -> impl IntoResponse {
    Json(json!({
        "service": "Mythri Sanctuary API",
        "runtime": "rust",
        "status": "online"
    }))
}
