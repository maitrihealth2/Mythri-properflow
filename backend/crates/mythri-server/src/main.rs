mod routes;
mod state;

use axum::{
    http::{header, HeaderValue, Method},
    middleware,
    routing::get,
    Router,
};
use mythri_core::{
    config::AppConfig,
    db::init_pool,
    middleware::{audit_middleware, security_middleware},
};
use state::AppState;
use std::net::SocketAddr;
use tower_http::{cors::CorsLayer, services::ServeDir};
use tracing_subscriber::EnvFilter;

#[tokio::main]
async fn main() -> anyhow::Result<()> {
    tracing_subscriber::fmt()
        .with_env_filter(EnvFilter::from_default_env().add_directive("info".parse()?))
        .init();

    let config = AppConfig::from_env();
    let pool = init_pool(&config.database_url).await?;
    let port = config.port;
    let origins: Vec<HeaderValue> = config
        .allowed_origins
        .iter()
        .filter_map(|o| o.parse::<HeaderValue>().ok())
        .collect();
    let cors = CorsLayer::new()
        .allow_origin(origins)
        .allow_methods([Method::GET, Method::POST, Method::PUT, Method::DELETE, Method::OPTIONS, Method::HEAD])
        .allow_headers([header::AUTHORIZATION, header::CONTENT_TYPE, header::COOKIE])
        .allow_credentials(true);

    let state = AppState::new(config, pool);

    let app = Router::new()
        .route("/", get(routes::health::root))
        .route("/health", get(routes::health::health).head(routes::health::health))
        .nest("/api/auth", routes::auth::router())
        .nest("/api/consultation", routes::consultation::router())
        .merge(routes::system::router())
        .merge(routes::voice::router())
        .nest_service("/telemetry_ui", ServeDir::new("modules/telemetry_ui"))
        .layer(middleware::from_fn(audit_middleware))
        .layer(middleware::from_fn(security_middleware))
        .layer(cors)
        .with_state(state);

    let addr = SocketAddr::from(([0, 0, 0, 0], port));
    tracing::info!("Mythri Rust Server listening on http://{addr}");
    let listener = tokio::net::TcpListener::bind(addr).await?;
    axum::serve(listener, app).await?;
    Ok(())
}
