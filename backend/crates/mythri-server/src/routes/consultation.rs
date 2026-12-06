use crate::routes::auth::AuthUser;
use crate::state::AppState;
use axum::{
    extract::{Path, State},
    response::sse::{Event, KeepAlive, Sse},
    response::IntoResponse,
    routing::{get, post},
    Json, Router,
};
use futures::{Stream, StreamExt};
use mythri_ai_engine::{
    support_router,
    turn_gate::{classify_turn_complexity, history_limit_for, TurnComplexity},
};
use mythri_core::error::AppError;
use mythri_providers::llm_router::ChatMessage;
use mythri_safety::crisis_handler::check_for_crisis;
use mythri_security::{
    pii_scrubber::scrub_pii,
    prompt_guard::{sanitize_input_for_prompt, scan_user_input},
};
use serde::Deserialize;
use serde_json::{json, Value};
use sqlx::Row;
use std::convert::Infallible;

pub fn router() -> Router<AppState> {
    Router::new()
        .route("/start", post(start_session))
        .route("/message", post(send_message))
        .route("/history", get(get_history))
        .route("/dashboard_stats/overview", get(dashboard_stats))
        .route("/{session_id}", get(get_session))
        .route("/{session_id}/end", post(end_session))
        .route("/{session_id}/analysis", get(get_analysis))
}

async fn start_session(State(state): State<AppState>, user: AuthUser) -> Result<impl IntoResponse, AppError> {
    let sess_token = uuid::Uuid::new_v4().to_string();
    sqlx::query(
        "INSERT INTO sessions (user_id, session_token, session_status, started_at) VALUES ($1, $2, 'active', CURRENT_TIMESTAMP)",
    )
    .bind(user.user_id)
    .bind(&sess_token)
    .execute(&state.db)
    .await?;

    let row = sqlx::query("SELECT id FROM sessions WHERE user_id = $1 ORDER BY id DESC LIMIT 1")
        .bind(user.user_id)
        .fetch_one(&state.db)
        .await?;
    let session_id: i64 = row.try_get("id")?;

    state.emit_telemetry(json!({ "stage": "session_start", "session_id": session_id }));
    Ok(Json(json!({ "session_id": session_id, "status": "active" })))
}

#[derive(Deserialize)]
struct MessagePayload {
    session_id: i64,
    message: String,
    language: Option<String>,
}

async fn send_message(
    State(state): State<AppState>,
    user: AuthUser,
    Json(payload): Json<MessagePayload>,
) -> Result<Sse<impl Stream<Item = Result<Event, Infallible>>>, AppError> {
    let raw_msg = payload.message.trim().to_string();
    if raw_msg.is_empty() {
        return Err(AppError::bad_request("Message cannot be empty"));
    }

    // 1. Prompt Guard
    let guard = scan_user_input(&raw_msg);
    if !guard.is_safe {
        let msg = "I'm here to support your emotional wellbeing. Let's keep our conversation focused on how you're feeling.";
        let stream = futures::stream::once(async move {
            Ok(Event::default().data(json!({ "token": msg, "done": true }).to_string()))
        });
        return Ok(Sse::new(stream).keep_alive(KeepAlive::default()));
    }

    // 2. Crisis Check (deterministic, zero-LLM)
    let crisis = check_for_crisis(&raw_msg);
    let complexity = classify_turn_complexity(&raw_msg, crisis.is_crisis);

    if crisis.is_crisis {
        let crisis_payload = json!({
            "is_crisis": true,
            "response": crisis.response,
            "helplines": crisis.helplines,
            "done": true
        });
        state.emit_telemetry(json!({ "stage": "crisis_escalate", "session_id": payload.session_id }));
        let stream = futures::stream::once(async move {
            Ok(Event::default().data(crisis_payload.to_string()))
        });
        return Ok(Sse::new(stream).keep_alive(KeepAlive::default()));
    }

    // 3. Persist user message (encrypted at rest via AES-256-GCM)
    let enc_user_msg = mythri_security::encryption::encrypt_field(
        &raw_msg,
        "v1",
        &state.config.secret_key,
    );
    let _ = sqlx::query(
        "INSERT INTO messages (session_id, role, content, created_at) VALUES ($1, 'user', $2, CURRENT_TIMESTAMP)",
    )
    .bind(payload.session_id)
    .bind(&enc_user_msg)
    .execute(&state.db)
    .await;

    // 4. Scrub PII before external AI / RAG calls
    let (scrubbed_msg, _) = scrub_pii(&raw_msg);
    let sanitized_msg = sanitize_input_for_prompt(&scrubbed_msg);

    // 5. Call untouched Python RAG Sidecar for Emotion + Knowledge Retrieval (skipped on Trivial turns)
    let mut emotion = "neutral".to_string();
    let mut rag_context = String::new();
    if complexity != TurnComplexity::Trivial {
        if let Ok(emo) = state.rag.detect_emotion(&sanitized_msg).await {
            emotion = emo.primary_emotion;
        }
        if let Ok(ctx) = state.rag.retrieve_context(&sanitized_msg, 3).await {
            rag_context = ctx;
        }
    }

    // 6. Memory Manager (write + read)
    let session_key = payload.session_id.to_string();
    state
        .memory
        .process_turn(&state.db, user.user_id, &session_key, &raw_msg, &emotion)
        .await;
    let memory_block = state
        .memory
        .get_prompt_context(&state.db, user.user_id, &sanitized_msg, &emotion)
        .await;

    // 7. Support Router
    let decision = support_router::route(&json!({}), false, "idle", &raw_msg, &emotion);

    // 8. Build history + system prompt
    let limit = history_limit_for(complexity) as i64;
    let hist_rows = sqlx::query(
        "SELECT role, content FROM messages WHERE session_id = $1 ORDER BY id DESC LIMIT $2",
    )
    .bind(payload.session_id)
    .bind(limit)
    .fetch_all(&state.db)
    .await
    .unwrap_or_default();

    let lang = payload.language.unwrap_or_else(|| "en-IN".to_string());
    let mut system_prompt = format!(
        "You are Mythri, a warm, compassionate mental health companion. Respond in {lang}. Support mode: {}. Detected emotion: {emotion}.",
        decision.mode
    );
    if !memory_block.is_empty() {
        system_prompt.push_str("\n\n### User Memory Context\n");
        system_prompt.push_str(&memory_block);
    }
    if !rag_context.is_empty() {
        system_prompt.push_str("\n\n### Clinical Knowledge Reference\n");
        system_prompt.push_str(&rag_context);
    }

    let mut messages = vec![ChatMessage {
        role: "system".into(),
        content: system_prompt,
    }];
    let secret_key = state.config.secret_key.clone();
    for r in hist_rows.into_iter().rev() {
        let role: String = r.try_get("role").unwrap_or_else(|_| "user".into());
        let raw_content: String = r.try_get("content").unwrap_or_default();
        let content = mythri_security::encryption::decrypt_field(&raw_content, &secret_key);
        messages.push(ChatMessage { role, content });
    }

    state.emit_telemetry(json!({
        "stage": "llm_stream",
        "session_id": payload.session_id,
        "emotion": emotion,
        "mode": decision.mode
    }));

    // 9. Stream Sarvam response tokens
    let token_stream = state
        .llm
        .stream_sarvam(&messages, 0.7, 600)
        .await
        .map_err(|e| AppError::Internal(e.to_string()))?;

    let db = state.db.clone();
    let sid = payload.session_id;
    let enc_secret = state.config.secret_key.clone();
    let full_response = std::sync::Arc::new(tokio::sync::Mutex::new(String::new()));
    let full_ref = full_response.clone();

    let sse_stream = token_stream
        .map(move |chunk_res| {
            let full_ref = full_ref.clone();
            match chunk_res {
                Ok(tok) => {
                    if let Ok(mut buf) = full_ref.try_lock() {
                        buf.push_str(&tok);
                    }
                    Ok(Event::default().data(json!({ "token": tok, "done": false }).to_string()))
                }
                Err(e) => {
                    tracing::error!(error = %e, "LLM stream chunk error");
                    Ok(Event::default().data(json!({ "error": "stream_error", "done": true }).to_string()))
                }
            }
        })
        .chain(futures::stream::once(async move {
            let text = full_response.lock().await.clone();
            if !text.is_empty() {
                let enc_text = mythri_security::encryption::encrypt_field(&text, "v1", &enc_secret);
                let _ = sqlx::query(
                    "INSERT INTO messages (session_id, role, content, created_at) VALUES ($1, 'assistant', $2, CURRENT_TIMESTAMP)",
                )
                .bind(sid)
                .bind(&enc_text)
                .execute(&db)
                .await;
            }
            Ok(Event::default().data(json!({ "done": true, "support_mode": decision.mode, "exercise_type": decision.exercise_type }).to_string()))
        }));

    Ok(Sse::new(sse_stream).keep_alive(KeepAlive::default()))
}

async fn get_history(State(state): State<AppState>, user: AuthUser) -> Result<impl IntoResponse, AppError> {
    let rows = sqlx::query("SELECT id, session_status, dominant_emotion, started_at FROM sessions WHERE user_id = $1 ORDER BY id DESC LIMIT 50")
        .bind(user.user_id)
        .fetch_all(&state.db)
        .await?;
    let sessions: Vec<Value> = rows
        .into_iter()
        .map(|r| {
            json!({
                "id": r.try_get::<i64, _>("id").unwrap_or(0),
                "status": r.try_get::<String, _>("session_status").unwrap_or_default(),
                "dominant_emotion": r.try_get::<String, _>("dominant_emotion").unwrap_or_default()
            })
        })
        .collect();
    Ok(Json(json!({ "sessions": sessions })))
}

async fn dashboard_stats(State(state): State<AppState>, user: AuthUser) -> Result<impl IntoResponse, AppError> {
    let row = sqlx::query("SELECT COUNT(*) AS cnt FROM sessions WHERE user_id = $1")
        .bind(user.user_id)
        .fetch_one(&state.db)
        .await?;
    let cnt: i64 = row.try_get("cnt").unwrap_or(0);
    Ok(Json(json!({ "total_sessions": cnt })))
}

async fn get_session(
    State(state): State<AppState>,
    user: AuthUser,
    Path(session_id): Path<i64>,
) -> Result<impl IntoResponse, AppError> {
    let sess = sqlx::query("SELECT id FROM sessions WHERE id = $1 AND user_id = $2")
        .bind(session_id)
        .bind(user.user_id)
        .fetch_optional(&state.db)
        .await?
        .ok_or_else(|| AppError::NotFound("Session".into()))?;
    let sid: i64 = sess.try_get("id")?;

    let msgs = sqlx::query("SELECT id, role, content FROM messages WHERE session_id = $1 ORDER BY id ASC")
        .bind(sid)
        .fetch_all(&state.db)
        .await?;
    let transcript: Vec<Value> = msgs
        .into_iter()
        .map(|m| {
            let raw: String = m.try_get("content").unwrap_or_default();
            let decrypted = mythri_security::encryption::decrypt_field(&raw, &state.config.secret_key);
            json!({
                "id": m.try_get::<i64, _>("id").unwrap_or(0),
                "role": m.try_get::<String, _>("role").unwrap_or_default(),
                "content": decrypted
            })
        })
        .collect();
    Ok(Json(json!({ "session_id": sid, "messages": transcript })))
}

async fn end_session(
    State(state): State<AppState>,
    user: AuthUser,
    Path(session_id): Path<i64>,
) -> Result<impl IntoResponse, AppError> {
    sqlx::query("UPDATE sessions SET session_status = 'completed' WHERE id = $1 AND user_id = $2")
        .bind(session_id)
        .bind(user.user_id)
        .execute(&state.db)
        .await?;
    state.memory.short_term.clear_session(&session_id.to_string());
    Ok(Json(json!({ "status": "ended", "session_id": session_id })))
}

async fn get_analysis(
    State(state): State<AppState>,
    user: AuthUser,
    Path(session_id): Path<i64>,
) -> Result<impl IntoResponse, AppError> {
    let row = sqlx::query("SELECT summary, dominant_emotion, risk_level FROM sessions WHERE id = $1 AND user_id = $2")
        .bind(session_id)
        .bind(user.user_id)
        .fetch_optional(&state.db)
        .await?
        .ok_or_else(|| AppError::NotFound("Session".into()))?;
    Ok(Json(json!({
        "session_id": session_id,
        "summary": row.try_get::<String, _>("summary").unwrap_or_default(),
        "dominant_emotion": row.try_get::<String, _>("dominant_emotion").unwrap_or_default(),
        "risk_level": row.try_get::<String, _>("risk_level").unwrap_or_else(|_| "low".into())
    })))
}
