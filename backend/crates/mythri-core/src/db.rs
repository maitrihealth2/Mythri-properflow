use sqlx::any::AnyPoolOptions;
use sqlx::AnyPool;
use std::time::Duration;

pub async fn init_pool(database_url: &str) -> Result<AnyPool, sqlx::Error> {
    sqlx::any::install_default_drivers();

    // Normalize SQLAlchemy-style URLs if present (e.g. postgresql+psycopg:// -> postgresql://)
    let normalized = database_url
        .replace("postgresql+psycopg2://", "postgresql://")
        .replace("postgresql+psycopg://", "postgresql://")
        .replace("sqlite:///", "sqlite://");

    AnyPoolOptions::new()
        .max_connections(20)
        .acquire_timeout(Duration::from_secs(10))
        .connect(&normalized)
        .await
}
