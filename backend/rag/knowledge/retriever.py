"""
Multi-Format RAG Retriever
Given a user message, retrieves the most relevant therapy knowledge chunks
from ChromaDB (when ENABLE_LOCAL_RAG=true) or a lightweight lexical index
over docs/ (low-memory default for 512 MB containers).
"""

import json
import os
import re
import pathlib as _pl
from dotenv import load_dotenv

_BASE = _pl.Path(__file__).resolve().parent.parent.parent
load_dotenv(_BASE / ".env")
load_dotenv(_BASE / ".env.local", override=True)

DOCS_DIR = os.path.join(os.path.dirname(__file__), "docs")
CHROMA_DIR = os.path.join(os.path.dirname(__file__), "chroma_db")
COLLECTION_NAME = "therapy_knowledge_v2"

_client = None
_collection = None
_low_mem_logged = False
_lexical_chunks = None


def _is_low_memory_mode() -> bool:
    if os.getenv("RENDER", "").strip().lower() == "true":
        return True
    if os.getenv("LOW_MEMORY_MODE", "").strip().lower() == "true":
        return True
    return os.getenv("ENABLE_LOCAL_RAG", "").strip().lower() != "true"


def get_collection():
    """Lazy-load ChromaDB collection (singleton); skipped in low-memory mode."""
    global _client, _collection, _low_mem_logged
    if _is_low_memory_mode():
        if not _low_mem_logged:
            print("[RAG] Low-memory mode active; skipping ChromaDB/ONNX load (using lightweight lexical retriever).")
            _low_mem_logged = True
        return None

    if _collection is None:
        try:
            import chromadb
            from chromadb.config import Settings
            _client = chromadb.PersistentClient(
                path=CHROMA_DIR,
                settings=Settings(anonymized_telemetry=False)
            )
            from chromadb.utils.embedding_functions import DefaultEmbeddingFunction
            embedding_fn = DefaultEmbeddingFunction()

            _collection = _client.get_collection(
                name=COLLECTION_NAME,
                embedding_function=embedding_fn,
            )
        except Exception as e:
            print(f"[RAG] Initialization failed gracefully: {e}")
            _collection = None
    return _collection


def _tokenize(text: str) -> set[str]:
    return {t for t in re.findall(r"[a-z0-9]{3,}", text.lower())}


def _load_lexical_chunks() -> list[dict]:
    """Lazily load lightweight text/JSON chunks from docs/ without heavy ML deps."""
    global _lexical_chunks
    if _lexical_chunks is not None:
        return _lexical_chunks

    chunks: list[dict] = []
    if not os.path.exists(DOCS_DIR):
        _lexical_chunks = chunks
        return chunks

    for root, _, files in os.walk(DOCS_DIR):
        for filename in files:
            filepath = os.path.join(root, filename)
            source_name = os.path.splitext(filename)[0]
            if filename.endswith(".json"):
                try:
                    with open(filepath, "r", encoding="utf-8") as f:
                        data = json.load(f)
                    if isinstance(data, list):
                        for item in data:
                            text = str(item.get("text", "")).strip()
                            if text:
                                chunks.append({
                                    "text": text,
                                    "source": source_name,
                                    "concept": str(item.get("concept", "general")),
                                    "tokens": _tokenize(f"{item.get('concept', '')} {text}"),
                                })
                except Exception:
                    pass
            elif filename.endswith((".txt", ".md")):
                try:
                    with open(filepath, "r", encoding="utf-8", errors="ignore") as f:
                        content = f.read()
                    step = 400
                    size = 500
                    for start in range(0, len(content), step):
                        part = content[start:start + size].strip()
                        if part:
                            chunks.append({
                                "text": part,
                                "source": source_name,
                                "concept": source_name,
                                "tokens": _tokenize(part),
                            })
                except Exception:
                    pass

    _lexical_chunks = chunks
    return _lexical_chunks


def _retrieve_lightweight(query: str, n_results: int = 3) -> str:
    """Zero-RAM-overhead lexical retrieval fallback over docs/."""
    q_tokens = _tokenize(query)
    if not q_tokens:
        return ""
    chunks = _load_lexical_chunks()
    if not chunks:
        return ""

    scored = []
    for chunk in chunks:
        overlap = len(q_tokens & chunk["tokens"])
        if overlap > 0:
            scored.append((overlap, chunk))

    if not scored:
        return ""

    scored.sort(key=lambda item: item[0], reverse=True)
    context_parts = []
    for _, chunk in scored[:n_results]:
        context_parts.append(
            f"[SOURCE: {chunk['source'].upper()} | TOPIC: {chunk['concept'].upper()}]\n{chunk['text']}"
        )
    return "\n\n".join(context_parts)


def retrieve_context(query: str, n_results: int = 3) -> str:
    """
    Retrieve the top-n most relevant therapy knowledge chunks for a query.
    Returns a formatted string ready to inject into the LLM prompt.
    """
    if _is_low_memory_mode():
        return _retrieve_lightweight(query, n_results=n_results)

    collection = get_collection()
    if not collection:
        return _retrieve_lightweight(query, n_results=n_results)
    try:
        results = collection.query(
            query_texts=[query],
            n_results=n_results,
        )
        chunks = results["documents"][0]
        sources = [m["source"] for m in results["metadatas"][0]]
        concepts = [m.get("concept", "clinical_knowledge") for m in results["metadatas"][0]]

        if not chunks:
            return ""

        context_parts = []
        for chunk, source, concept in zip(chunks, sources, concepts):
            context_parts.append(f"[SOURCE: {source.upper()} | TOPIC: {concept.upper()}]\n{chunk}")

        return "\n\n".join(context_parts)

    except Exception as e:
        print(f"Multi-format RAG retrieval error: {e}")
        return _retrieve_lightweight(query, n_results=n_results)


def is_knowledge_base_ready() -> bool:
    """Check if ChromaDB or lightweight docs/ knowledge base is available."""
    try:
        sqlite_file = os.path.join(CHROMA_DIR, "chroma.sqlite3")
        if os.path.exists(sqlite_file) and os.path.getsize(sqlite_file) > 1024:
            return True
        return os.path.isdir(DOCS_DIR) and any(os.scandir(DOCS_DIR))
    except Exception:
        return False
