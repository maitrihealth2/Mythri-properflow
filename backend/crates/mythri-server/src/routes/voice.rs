use crate::routes::auth::AuthUser;
use crate::state::AppState;
use axum::{
    extract::{
        ws::{Message as WsMessage, WebSocket, WebSocketUpgrade},
        Multipart, Path, Query, State,
    },
    http::header,
    response::IntoResponse,
    routing::{get, post},
    Json, Router,
};
use mythri_core::error::AppError;
use mythri_providers::llm_router::ChatMessage;
use mythri_safety::crisis_handler::check_for_crisis;
use serde::Deserialize;
use serde_json::json;

pub fn router() -> Router<AppState> {
    Router::new()
        .route("/api/voice/languages", get(list_languages))
        .route("/api/voice/speak", post(speak))
        .route("/api/voice/transcribe", post(transcribe))
        .route("/api/voice/conversation", post(voice_conversation))
        .route("/api/streaming/ws/stream/{session_id}", get(ws_stream))
}

async fn list_languages() -> impl IntoResponse {
    Json(json!({
        "languages": [
            { "code": "en-IN", "name": "English (India)" },
            { "code": "hi-IN", "name": "Hindi" },
            { "code": "ta-IN", "name": "Tamil" },
            { "code": "te-IN", "name": "Telugu" }
        ]
    }))
}

#[derive(Deserialize)]
struct SpeakPayload {
    text: String,
    language: Option<String>,
}

async fn speak(
    State(state): State<AppState>,
    _user: AuthUser,
    Json(payload): Json<SpeakPayload>,
) -> Result<impl IntoResponse, AppError> {
    let lang = payload.language.unwrap_or_else(|| "en-IN".into());
    let audio = state
        .voice
        .synthesize_speech(&payload.text, &lang)
        .await
        .map_err(|e| AppError::Internal(e.to_string()))?;
    Ok(([(header::CONTENT_TYPE, "audio/wav")], audio))
}

async fn transcribe(
    State(state): State<AppState>,
    _user: AuthUser,
    mut multipart: Multipart,
) -> Result<impl IntoResponse, AppError> {
    let mut audio_bytes = Vec::new();
    let mut language = "en-IN".to_string();

    while let Ok(Some(field)) = multipart.next_field().await {
        let name = field.name().unwrap_or("").to_string();
        if name == "file" || name == "audio" {
            if let Ok(bytes) = field.bytes().await {
                audio_bytes = bytes.to_vec();
            }
        } else if name == "language" {
            if let Ok(txt) = field.text().await {
                language = txt;
            }
        }
    }

    if audio_bytes.is_empty() {
        return Err(AppError::bad_request("Missing audio file"));
    }

    let wav = state
        .voice
        .convert_to_wav(&audio_bytes, "webm")
        .await
        .map_err(|e| AppError::Internal(e.to_string()))?;
    let transcript = state
        .voice
        .transcribe_audio(wav, &language)
        .await
        .map_err(|e| AppError::Internal(e.to_string()))?;

    Ok(Json(json!({ "transcript": transcript, "language": language })))
}

async fn voice_conversation(
    State(state): State<AppState>,
    _user: AuthUser,
    mut multipart: Multipart,
) -> Result<impl IntoResponse, AppError> {
    let mut audio_bytes = Vec::new();
    let mut language = "en-IN".to_string();

    while let Ok(Some(field)) = multipart.next_field().await {
        let name = field.name().unwrap_or("").to_string();
        if name == "file" || name == "audio" {
            if let Ok(bytes) = field.bytes().await {
                audio_bytes = bytes.to_vec();
            }
        } else if name == "language" {
            if let Ok(txt) = field.text().await {
                language = txt;
            }
        }
    }

    if audio_bytes.is_empty() {
        return Err(AppError::bad_request("Missing audio file"));
    }

    let wav = state
        .voice
        .convert_to_wav(&audio_bytes, "webm")
        .await
        .map_err(|e| AppError::Internal(e.to_string()))?;
    let transcript = state
        .voice
        .transcribe_audio(wav, &language)
        .await
        .map_err(|e| AppError::Internal(e.to_string()))?;

    let crisis = check_for_crisis(&transcript);
    let reply_text = if crisis.is_crisis {
        crisis.response.unwrap_or_default()
    } else {
        let rag_ctx = state.rag.retrieve_context(&transcript, 2).await.unwrap_or_default();
        let sys = format!(
            "You are Mythri, a warm voice mental health companion. Keep responses concise and natural for speech in {language}. {rag_ctx}"
        );
        state
            .llm
            .generate_sarvam(
                &[
                    ChatMessage { role: "system".into(), content: sys },
                    ChatMessage { role: "user".into(), content: transcript.clone() },
                ],
                0.7,
                250,
            )
            .await
            .map_err(|e| AppError::Internal(e.to_string()))?
    };

    let tts_wav = state
        .voice
        .synthesize_speech(&reply_text, &language)
        .await
        .map_err(|e| AppError::Internal(e.to_string()))?;

    use base64::{engine::general_purpose::STANDARD as BASE64, Engine as _};
    Ok(Json(json!({
        "transcript": transcript,
        "reply": reply_text,
        "is_crisis": crisis.is_crisis,
        "audio_base64": BASE64.encode(&tts_wav)
    })))
}

#[derive(Deserialize)]
struct StreamWsQuery {
    ticket: Option<String>,
}

async fn ws_stream(
    ws: WebSocketUpgrade,
    Path(session_id): Path<String>,
    Query(q): Query<StreamWsQuery>,
    State(state): State<AppState>,
) -> Result<impl IntoResponse, AppError> {
    let ticket = q
        .ticket
        .filter(|t| !t.is_empty())
        .ok_or_else(|| AppError::Unauthorized("WebSocket ticket required".into()))?;
    let (_, (user_id, _)) = state
        .ws_tickets
        .remove(&ticket)
        .ok_or_else(|| AppError::Unauthorized("Invalid or expired WebSocket ticket".into()))?;

    let owns_session = sqlx::query("SELECT id FROM sessions WHERE (id = $1 OR session_token = $2) AND user_id = $3")
        .bind(session_id.parse::<i64>().unwrap_or(-1))
        .bind(&session_id)
        .bind(user_id)
        .fetch_optional(&state.db)
        .await?
        .is_some();

    if !owns_session {
        return Err(AppError::forbidden("Session does not belong to user"));
    }

    Ok(ws.on_upgrade(move |socket| handle_ws_socket(socket, session_id, state)))
}

async fn handle_ws_socket(mut socket: WebSocket, session_id: String, state: AppState) {
    state.emit_telemetry(json!({ "stage": "ws_connected", "session_id": session_id }));
    while let Some(Ok(msg)) = socket.recv().await {
        match msg {
            WsMessage::Text(txt) => {
                let _ = socket.send(WsMessage::Text(json!({ "ack": txt }).to_string().into())).await;
            }
            WsMessage::Close(_) => break,
            _ => {}
        }
    }
}
