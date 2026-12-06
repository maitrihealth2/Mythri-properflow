use thiserror::Error;

#[derive(Debug, Error)]
pub enum ProviderError {
    #[error("Provider timeout: {0}")]
    Timeout(String),
    #[error("Provider rate limit: {0}")]
    RateLimit(String),
    #[error("Provider server error ({0}): {1}")]
    Server(u16, String),
    #[error("Provider network error: {0}")]
    Network(#[from] reqwest::Error),
    #[error("Provider stream error: {0}")]
    Stream(String),
    #[error("Provider returned empty response")]
    EmptyResponse,
    #[error("Provider configuration error: {0}")]
    Configuration(String),
}
