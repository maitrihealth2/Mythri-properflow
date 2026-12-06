use dashmap::DashMap;
use mythri_core::config::AppConfig;
use mythri_memory::manager::MemoryManager;
use mythri_providers::{
    firebase::FirebaseClient, llm_router::LlmRouter, rag_client::RagSidecarClient,
    voice_client::VoiceClient,
};
use serde_json::Value;
use sqlx::AnyPool;
use std::sync::Arc;
use std::time::Instant;
use tokio::sync::broadcast;

#[derive(Clone)]
pub struct AppState {
    pub config: AppConfig,
    pub db: AnyPool,
    pub llm: Arc<LlmRouter>,
    pub firebase: Arc<FirebaseClient>,
    pub voice: Arc<VoiceClient>,
    pub rag: Arc<RagSidecarClient>,
    pub memory: Arc<MemoryManager>,
    pub telemetry_tx: broadcast::Sender<Value>,
    pub ws_tickets: Arc<DashMap<String, (i64, Instant)>>,
    pub revoked_jtis: Arc<DashMap<String, i64>>,
}

impl AppState {
    pub fn new(config: AppConfig, db: AnyPool) -> Self {
        let (telemetry_tx, _) = broadcast::channel(256);
        let llm = Arc::new(LlmRouter::new(
            config.sarvam_api_key.clone(),
            config.nvidia_api_key.clone(),
        ));
        let firebase = Arc::new(FirebaseClient::new(config.firebase_api_key.clone()));
        let voice = Arc::new(VoiceClient::new(config.sarvam_api_key.clone()));
        let rag = Arc::new(RagSidecarClient::new(config.rag_sidecar_url.clone()));
        let memory = Arc::new(MemoryManager::new());

        Self {
            config,
            db,
            llm,
            firebase,
            voice,
            rag,
            memory,
            telemetry_tx,
            ws_tickets: Arc::new(DashMap::new()),
            revoked_jtis: Arc::new(DashMap::new()),
        }
    }

    pub fn emit_telemetry(&self, event: Value) {
        let _ = self.telemetry_tx.send(event);
    }
}
