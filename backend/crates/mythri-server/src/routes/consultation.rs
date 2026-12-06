use crate::routes::auth::AuthUser;
use crate::state::AppState;
use axum::{
    extract::{
        ws::{Message as WsMessage, WebSocket, WebSocketUpgrade},
        Path, Query, State,
    },
    response::IntoResponse,
    routing::{get, post},
    Json, Router,
};
use mythri_ai_engine::{
    support_router,
    turn_gate::{classify_turn_complexity, history_limit_for, TurnComplexity},
};
use mythri_core::error::AppError;
use mythri_providers::llm_router::ChatMessage;
use mythri_safety::crisis_handler::check_for_crisis;
use mythri_security::{
    encryption::{decrypt_field, encrypt_field},
    pii_scrubber::scrub_pii,
    prompt_guard::{sanitize_input_for_prompt, scan_user_input},
};
use serde::Deserialize;
use serde_json::{json, Value};
use sqlx::Row;
use uuid::Uuid;

pub fn router() -> Router<AppState> {
    Router::new()
        .route("/start", post(start_session))
        .route("/message", post(send_message))
        .route("/history", get(get_history))
        .route("/dashboard_stats/overview", get(dashboard_stats))
        .route("/baseline_analytics", get(baseline_analytics))
        .route("/ws/events", get(ws_events))
        .route("/{session_id}", get(get_session))
        .route("/{session_id}/end", post(end_session))
        .route("/{session_id}/analysis", get(get_analysis))
}

async fn resolve_session_id(state: &AppState, user_id: i64, raw: &Value) -> Result<i64, AppError> {
    if let Some(id) = raw.as_i64() {
        return Ok(id);
    }
    if let Some(s) = raw.as_str() {
        if let Ok(id) = s.parse::<i64>() {
            return Ok(id);
        }
        if let Some(row) = sqlx::query(
            "SELECT id FROM sessions WHERE session_token = $1 AND user_id = $2",
        )
        .bind(s)
        .bind(user_id)
        .fetch_optional(&state.db)
        .await?
        {
            return Ok(row.try_get("id")?);
        }
    }
    Err(AppError::bad_request("Invalid session_id"))
}

async fn start_session(
    State(state): State<AppState>,
    user: AuthUser,
) -> Result<impl IntoResponse, AppError> {
    let sess_token = Uuid::new_v4().to_string();
    sqlx::query(
        "INSERT INTO sessions (user_id, session_token, session_status, started_at) VALUES ($1, $2, 'active', CURRENT_TIMESTAMP)",
    )
    .bind(user.user_id)
    .bind(&sess_token)
    .execute(&state.db)
    .await?;

    let row = sqlx::query("SELECT id FROM sessions WHERE session_token = $1")
        .bind(&sess_token)
        .fetch_one(&state.db)
        .await?;
    let session_id: i64 = row.try_get("id")?;

    state.emit_telemetry(json!({ "stage": "session_start", "session_id": session_id }));
    Ok(Json(json!({
        "session_id": session_id,
        "session_token": sess_token,
        "status": "active",
        "message": "Hi, I'm Mythri. I'm here with you—take your time and share whatever is on your mind."
    })))
}

#[derive(Deserialize)]
struct MessagePayload {
    session_id: Value,
    message: String,
    language: Option<String>,
}

async fn send_message(
    State(state): State<AppState>,
    user: AuthUser,
    Json(payload): Json<MessagePayload>,
) -> Result<impl IntoResponse, AppError> {
    let raw_msg = payload.message.trim().to_string();
    if raw_msg.is_empty() {
        return Err(AppError::bad_request("Message cannot be empty"));
    }

    let session_id = resolve_session_id(&state, user.user_id, &payload.session_id).await?;

    // 1. Prompt Guard
    let guard = scan_user_input(&raw_msg);
    if !guard.is_safe {
        return Ok(Json(json!({
            "session_id": session_id,
            "response": "I'm here to support your emotional wellbeing. Let's keep our conversation focused on how you're feeling.",
            "is_crisis": false,
            "support_mode": "TALK"
        })));
    }

    // 2. Crisis Check (deterministic, zero-LLM)
    let crisis = check_for_crisis(&raw_msg);
    let complexity = classify_turn_complexity(&raw_msg, crisis.is_crisis);

    if crisis.is_crisis {
        state.emit_telemetry(json!({ "stage": "crisis_escalate", "session_id": session_id }));
        return Ok(Json(json!({
            "session_id": session_id,
            "is_crisis": true,
            "response": crisis.response,
            "helplines": crisis.helplines,
            "support_mode": "ESCALATE"
        })));
    }

    // 3. Persist user message (encrypted at rest via AES-256-GCM)
    let enc_user_msg = encrypt_field(&raw_msg, "v1", &state.config.secret_key);
    let _ = sqlx::query(
        "INSERT INTO messages (session_id, role, content, created_at) VALUES ($1, 'user', $2, CURRENT_TIMESTAMP)",
    )
    .bind(session_id)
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
    let session_key = session_id.to_string();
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
    .bind(session_id)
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
    for r in hist_rows.into_iter().rev() {
        let role: String = r.try_get("role").unwrap_or_else(|_| "user".into());
        let raw_content: String = r.try_get("content").unwrap_or_default();
        let content = decrypt_field(&raw_content, &state.config.secret_key);
        messages.push(ChatMessage { role, content });
    }

    state.emit_telemetry(json!({
        "stage": "llm_generate",
        "session_id": session_id,
        "emotion": emotion,
        "mode": decision.mode
    }));

    // 9. Generate Sarvam response as JSON (matching frontend Axios api.post)
    let reply = state
        .llm
        .generate_sarvam(&messages, 0.7, 600)
        .await
        .map_err(|e| AppError::Internal(e.to_string()))?;

    let enc_reply = encrypt_field(&reply, "v1", &state.config.secret_key);
    let _ = sqlx::query(
        "INSERT INTO messages (session_id, role, content, created_at) VALUES ($1, 'assistant', $2, CURRENT_TIMESTAMP)",
    )
    .bind(session_id)
    .bind(&enc_reply)
    .execute(&state.db)
    .await;

    Ok(Json(json!({
        "session_id": session_id,
        "response": reply,
        "is_crisis": false,
        "emotion": emotion,
        "support_mode": decision.mode,
        "exercise_type": decision.exercise_type
    })))
}

async fn get_history(State(state): State<AppState>, user: AuthUser) -> Result<impl IntoResponse, AppError> {
    let rows = sqlx::query(
        "SELECT id, session_token, session_status, dominant_emotion, started_at FROM sessions WHERE user_id = $1 ORDER BY id DESC LIMIT 50",
    )
    .bind(user.user_id)
    .fetch_all(&state.db)
    .await?;
    let sessions: Vec<Value> = rows
        .into_iter()
        .map(|r| {
            json!({
                "id": r.try_get::<i64, _>("id").unwrap_or(0),
                "session_token": r.try_get::<String, _>("session_token").unwrap_or_default(),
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

async fn baseline_analytics(
    State(state): State<AppState>,
    user: AuthUser,
) -> Result<impl IntoResponse, AppError> {
    let rows = sqlx::query(
        "SELECT id, dominant_emotion, engagement_score, risk_score, session_status FROM sessions WHERE user_id = $1 ORDER BY id ASC LIMIT 30",
    )
    .bind(user.user_id)
    .fetch_all(&state.db)
    .await?;

    let mut emotion_distribution = std::collections::HashMap::<String, i64>::new();
    let mut trajectory = Vec::new();
    let mut sessions = Vec::new();

    for (idx, r) in rows.into_iter().enumerate() {
        let id: i64 = r.try_get("id").unwrap_or(0);
        let emo: String = r
            .try_get("dominant_emotion")
            .unwrap_or_else(|_| "neutral".into());
        let eng: f64 = r.try_get("engagement_score").unwrap_or(0.5);
        let risk: f64 = r.try_get("risk_score").unwrap_or(0.1);
        *emotion_distribution.entry(emo.clone()).or_insert(0) += 1;

        trajectory.push(json!({
            "session_index": idx + 1,
            "session_id": id,
            "baseline_score": (1.0 - risk).clamp(0.0, 1.0),
            "regulated_score": eng.clamp(0.0, 1.0)
        }));
        sessions.push(json!({
            "id": id,
            "dominant_emotion": emo,
            "status": r.try_get::<String, _>("session_status").unwrap_or_default()
        }));
    }

    Ok(Json(json!({
        "trajectory": trajectory,
        "emotion_distribution": emotion_distribution,
        "clinical_insights": [],
        "sessions": sessions
    })))
}

#[derive(Deserialize)]
struct WsQuery {
    ticket: Option<String>,
}

async fn ws_events(
    ws: WebSocketUpgrade,
    Query(q): Query<WsQuery>,
    State(state): State<AppState>,
) -> Result<impl IntoResponse, AppError> {
    let ticket = q
        .ticket
        .filter(|t| !t.is_empty())
        .ok_or_else(|| AppError::Unauthorized("WebSocket ticket required".into()))?;
    if state.ws_tickets.remove(&ticket).is_none() {
        return Err(AppError::Unauthorized("Invalid WebSocket ticket".into()));
    }
    Ok(ws.on_upgrade(move |socket| handle_events_socket(socket, state)))
}

async fn handle_events_socket(mut socket: WebSocket, _state: AppState) {
    while let Some(Ok(msg)) = socket.recv().await {
        match msg {
            WsMessage::Text(txt) => {
                let _ = socket
                    .send(WsMessage::Text(json!({ "type": "ack", "data": txt }).to_string().into()))
                    .await;
            }
            WsMessage::Close(_) => break,
            _ => {}
        }
    }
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
            let decrypted = decrypt_field(&raw, &state.config.secret_key);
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
    sqlx::query("UPDATE sessions SET session_status = 'completed', ended_at = CURRENT_TIMESTAMP WHERE id = $1 AND user_id = $2")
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
