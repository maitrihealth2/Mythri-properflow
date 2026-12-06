# ── Stage 1: Build Rust Workspace ────────────────────────────────────────────
FROM rust:1.85-slim AS rust-builder

WORKDIR /build
RUN apt-get update && apt-get install -y --no-install-recommends \
    pkg-config libssl-dev \
    && rm -rf /var/lib/apt/lists/*

COPY Cargo.toml ./
COPY crates ./crates

RUN cargo build --release -p mythri-server

# ── Stage 2: Runtime (Rust Server + Untouched Python RAG Sidecar) ────────────
FROM python:3.12-slim

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    libsndfile1 \
    ffmpeg \
    libpq5 \
    && rm -rf /var/lib/apt/lists/*

# Install Python dependencies required by the untouched rag/ sidecar
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy compiled Rust server binary
COPY --from=rust-builder /build/target/release/mythri-server /app/mythri-server

# Copy untouched Python RAG package, sidecar wrapper, static UI, and assets
COPY rag ./rag
COPY rag_sidecar.py ./rag_sidecar.py
COPY providers ./providers
COPY ai_engine ./ai_engine
COPY modules/telemetry_ui ./modules/telemetry_ui
COPY assets ./assets
COPY start.sh ./start.sh

RUN useradd -m -u 1000 appuser && \
    mkdir -p /app/logs /app/backups /app/rag/knowledge/chroma_db && \
    chmod +x /app/start.sh /app/mythri-server && \
    chown -R appuser:appuser /app

USER appuser

ENV ENVIRONMENT=production \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    RAG_SIDECAR_URL=http://127.0.0.1:8001 \
    PORT=8000

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=25s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health')" || exit 1

CMD ["/app/start.sh"]
