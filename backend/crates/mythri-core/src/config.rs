use std::env;

#[derive(Debug, Clone)]
pub struct AppConfig {
    pub database_url: String,
    pub secret_key: String,
    pub firebase_api_key: String,
    pub sarvam_api_key: String,
    pub nvidia_api_key: String,
    pub rag_sidecar_url: String,
    pub environment: String,
    pub allowed_origins: Vec<String>,
    pub admin_email: String,
    pub admin_password: String,
    pub port: u16,
}

impl AppConfig {
    pub fn from_env() -> Self {
        let _ = dotenvy::from_filename(".env.local");
        let _ = dotenvy::dotenv();

        let database_url = env::var("DATABASE_URL")
            .unwrap_or_else(|_| "sqlite://mythri.db?mode=rwc".to_string());
        let secret_key = env::var("SECRET_KEY")
            .unwrap_or_else(|_| "dev-insecure-secret-key-change-in-production".to_string());
        let firebase_api_key = env::var("FIREBASE_API_KEY").unwrap_or_default();
        let sarvam_api_key = env::var("SARVAM_API_KEY").unwrap_or_default();
        let nvidia_api_key = env::var("NVIDIA_API_KEY").unwrap_or_default();
        let rag_sidecar_url = env::var("RAG_SIDECAR_URL")
            .unwrap_or_else(|_| "http://127.0.0.1:8001".to_string());
        let environment = env::var("ENVIRONMENT").unwrap_or_else(|_| "development".to_string());
        let allowed_origins = env::var("ALLOWED_ORIGINS")
            .unwrap_or_else(|_| "http://localhost:3000,http://127.0.0.1:3000".to_string())
            .split(',')
            .map(|s| s.trim().to_string())
            .filter(|s| !s.is_empty())
            .collect();
        let admin_email = env::var("ADMIN_EMAIL").unwrap_or_default();
        let admin_password = env::var("ADMIN_PASSWORD").unwrap_or_default();
        let port = env::var("PORT")
            .ok()
            .and_then(|p| p.parse::<u16>().ok())
            .unwrap_or(8000);

        Self {
            database_url,
            secret_key,
            firebase_api_key,
            sarvam_api_key,
            nvidia_api_key,
            rag_sidecar_url,
            environment,
            allowed_origins,
            admin_email,
            admin_password,
            port,
        }
    }

    pub fn is_production(&self) -> bool {
        self.environment.eq_ignore_ascii_case("production")
    }
}
