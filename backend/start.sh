#!/bin/sh
set -e

# Start untouched Python RAG sidecar on loopback 127.0.0.1:8001
uvicorn rag_sidecar:app --host 127.0.0.1 --port 8001 --workers 1 &
RAG_PID=$!

# Wait briefly for RAG sidecar warmup
for i in $(seq 1 30); do
    if python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8001/health')" 2>/dev/null; then
        break
    fi
    sleep 1
done

# Exec Rust Axum server on 0.0.0.0:${PORT:-8000}
exec /app/mythri-server
