use axum::{
    http::StatusCode,
    response::{IntoResponse, Response},
    Json,
};
use serde_json::json;
use thiserror::Error;
use uuid::Uuid;

#[derive(Debug, Error)]
pub enum AppError {
    #[error("{1}")]
    Domain(StatusCode, String),

    #[error("{0} not found")]
    NotFound(String),

    #[error("{0}")]
    Unauthorized(String),

    #[error("Database error: {0}")]
    Database(#[from] sqlx::Error),

    #[error("Internal error: {0}")]
    Internal(String),
}

impl AppError {
    pub fn bad_request(msg: impl Into<String>) -> Self {
        Self::Domain(StatusCode::BAD_REQUEST, msg.into())
    }

    pub fn forbidden(msg: impl Into<String>) -> Self {
        Self::Domain(StatusCode::FORBIDDEN, msg.into())
    }
}

impl IntoResponse for AppError {
    fn into_response(self) -> Response {
        match self {
            AppError::Domain(status, msg) => {
                (status, Json(json!({ "detail": msg }))).into_response()
            }
            AppError::NotFound(resource) => (
                StatusCode::NOT_FOUND,
                Json(json!({ "detail": format!("{resource} not found") })),
            )
                .into_response(),
            AppError::Unauthorized(detail) => (
                StatusCode::UNAUTHORIZED,
                Json(json!({ "detail": detail })),
            )
                .into_response(),
            AppError::Database(e) => {
                let trace_id = Uuid::new_v4().to_string();
                tracing::error!(trace_id = %trace_id, error = %e, "Database error");
                (
                    StatusCode::INTERNAL_SERVER_ERROR,
                    Json(json!({ "detail": "Internal Server Error", "trace_id": trace_id })),
                )
                    .into_response()
            }
            AppError::Internal(msg) => {
                let trace_id = Uuid::new_v4().to_string();
                tracing::error!(trace_id = %trace_id, error = %msg, "Unhandled internal error");
                (
                    StatusCode::INTERNAL_SERVER_ERROR,
                    Json(json!({ "detail": "Internal Server Error", "trace_id": trace_id })),
                )
                    .into_response()
            }
        }
    }
}
