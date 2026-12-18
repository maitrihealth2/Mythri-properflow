"""
Knowledge Base Builder (Multi-Format RAG)
Reads PDFs, DOCX, TXT, and JSON files from the docs/ directory.
Uses LangChain for text splitting and ChromaDB for vector storage.
"""

import os
import sys
import json
import shutil
import pathlib as _pl
from dotenv import load_dotenv

_BASE = _pl.Path(__file__).resolve().parent.parent.parent
load_dotenv(_BASE / ".env")
load_dotenv(_BASE / ".env.local", override=True)

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

DOCS_DIR = os.path.join(os.path.dirname(__file__), "docs")
CHROMA_DIR = os.path.join(os.path.dirname(__file__), "chroma_db")
COLLECTION_NAME = "therapy_knowledge_v2"


def _is_low_memory_mode() -> bool:
    if os.getenv("RENDER", "").strip().lower() == "true":
        return True
    if os.getenv("LOW_MEMORY_MODE", "").strip().lower() == "true":
        return True
    return os.getenv("ENABLE_LOCAL_RAG", "").strip().lower() != "true"


def extract_text_from_pdf(filepath: str) -> str:
    try:
        import pymupdf as fitz
    except ImportError:
        try:
            import fitz
        except ImportError:
            fitz = None
    if not fitz:
        print("PyMuPDF (pymupdf) is not installed. Skipping PDF.")
        return ""
    text = ""
    with fitz.open(filepath) as doc:
        for page in doc:
            text += page.get_text() + "\n"
    return text


def extract_text_from_docx(filepath: str) -> str:
    try:
        import docx
    except ImportError:
        docx = None
    if not docx:
        print("python-docx is not installed. Skipping DOCX.")
        return ""
    doc = docx.Document(filepath)
    text = "\n".join([para.text for para in doc.paragraphs])
    for table in doc.tables:
        for row in table.rows:
            row_data = [cell.text.strip() for cell in row.cells if cell.text.strip()]
            if row_data:
                text += "\n" + " | ".join(row_data)
    return text


def chunk_text(text: str) -> list[str]:
    try:
        from langchain_text_splitters import RecursiveCharacterTextSplitter
    except ImportError:
        RecursiveCharacterTextSplitter = None
    if RecursiveCharacterTextSplitter:
        splitter = RecursiveCharacterTextSplitter(
            chunk_size=500,
            chunk_overlap=100,
            separators=["\n\n", "\n", ".", " ", ""]
        )
        return splitter.split_text(text)
    else:
        chunks = []
        chunk_size = 500
        overlap = 100
        start = 0
        while start < len(text):
            end = start + chunk_size
            chunk = text[start:end].strip()
            if chunk:
                chunks.append(chunk)
            start += chunk_size - overlap
        return chunks


def load_documents() -> list[dict]:
    documents = []
    
    if not os.path.exists(DOCS_DIR):
        print(f"[RAG] Directory not found: {DOCS_DIR}")
        return documents
        
    for root, _, files in os.walk(DOCS_DIR):
        for filename in files:
            filepath = os.path.join(root, filename)
            rel_path = os.path.relpath(filepath, DOCS_DIR)
            source_name = os.path.splitext(filename)[0]
            
            if filename.endswith(".json"):
                with open(filepath, "r", encoding="utf-8") as f:
                    try:
                        data = json.load(f)
                        if isinstance(data, list):
                            for idx, chunk in enumerate(data):
                                documents.append({
                                    "id": f"{source_name}_{idx}",
                                    "text": chunk.get("text", ""),
                                    "source": source_name,
                                    "concept": chunk.get("concept", "general"),
                                    "technique": chunk.get("technique", "none")
                                })
                            print(f"  [JSON] {rel_path} -> {len(data)} structured chunks")
                    except json.JSONDecodeError:
                        print(f"  [ERROR] Error parsing {rel_path}")

            elif filename.endswith(".txt") or filename.endswith(".md"):
                with open(filepath, "r", encoding="utf-8", errors="ignore") as f:
                    content = f.read()
                    chunks = chunk_text(content)
                    for idx, chunk in enumerate(chunks):
                        documents.append({
                            "id": f"{source_name}_txt_{idx}",
                            "text": chunk,
                            "source": source_name,
                            "concept": source_name,
                            "technique": "general"
                        })
                    print(f"  [TXT] {rel_path} -> {len(chunks)} text chunks")

            elif filename.endswith(".pdf"):
                content = extract_text_from_pdf(filepath)
                if content.strip():
                    chunks = chunk_text(content)
                    for idx, chunk in enumerate(chunks):
                        documents.append({
                            "id": f"{source_name}_pdf_{idx}",
                            "text": chunk,
                            "source": source_name,
                            "concept": "clinical_knowledge",
                            "technique": "general"
                        })
                    print(f"  [PDF] {rel_path} -> {len(chunks)} PDF chunks")

            elif filename.endswith(".docx"):
                content = extract_text_from_docx(filepath)
                if content.strip():
                    chunks = chunk_text(content)
                    for idx, chunk in enumerate(chunks):
                        documents.append({
                            "id": f"{source_name}_docx_{idx}",
                            "text": chunk,
                            "source": source_name,
                            "concept": "clinical_knowledge",
                            "technique": "general"
                        })
                    print(f"  [DOCX] {rel_path} -> {len(chunks)} DOCX chunks")
                    
    return documents


def build_knowledge_base():
    print("\n[RAG] Building Affyne Labs - Mythri Knowledge Base (Multi-Format)...")
    documents = load_documents()
    print(f"\n[RAG] Total chunks loaded: {len(documents)}")

    if os.path.exists(CHROMA_DIR):
        try:
            shutil.rmtree(CHROMA_DIR)
            print("[RAG] Cleared previous ChromaDB directory")
        except Exception as e:
            print(f"[RAG] Directory reset note: {e}")

    try:
        import chromadb
        from chromadb.config import Settings
        from chromadb.utils import embedding_functions
        print("[RAG] Initializing local ONNX DefaultEmbeddingFunction...")
        embedding_fn = embedding_functions.DefaultEmbeddingFunction()
    except Exception as e:
        print(f"[WARNING] Could not initialize EmbeddingFunction: {e}")
        print("[WARNING] Skipping RAG build.")
        return None

    client = chromadb.PersistentClient(
        path=CHROMA_DIR,
        settings=Settings(anonymized_telemetry=False)
    )

    try:
        client.delete_collection(name=COLLECTION_NAME)
        print("[RAG] Cleared previous ChromaDB collection safely via API")
    except Exception:
        pass

    try:
        collection = client.create_collection(
            name=COLLECTION_NAME,
            embedding_function=embedding_fn,
            metadata={"hnsw:space": "cosine"},
        )
    except Exception as e:
        if "conflict" in str(e).lower() or "already exists" in str(e).lower():
            print("[WARNING] Detected embedding function conflict. Wiping database to rebuild...")
            try:
                if os.path.exists(CHROMA_DIR):
                    shutil.rmtree(CHROMA_DIR)
                client = chromadb.PersistentClient(
                    path=CHROMA_DIR,
                    settings=Settings(anonymized_telemetry=False)
                )
                collection = client.create_collection(
                    name=COLLECTION_NAME,
                    embedding_function=embedding_fn,
                    metadata={"hnsw:space": "cosine"},
                )
            except Exception as inner_e:
                print(f"[ERROR] Fatal rebuild error: {inner_e}")
                return None
        else:
            print(f"[ERROR] Failed to create collection: {e}")
            return None

    batch_size = 50
    for i in range(0, len(documents), batch_size):
        batch = documents[i:i + batch_size]
        for attempt in range(5):
            try:
                collection.add(
                    ids=[d["id"] for d in batch],
                    documents=[d["text"] for d in batch],
                    metadatas=[{"source": d["source"], "concept": d["concept"], "technique": d["technique"]} for d in batch],
                )
                print(f"[RAG] Processed batch {i//batch_size + 1}")
                break
            except Exception as e:
                print(f"[RAG] Error ({e}). Retrying in 5s (attempt {attempt+1}/5)...")
                import time
                time.sleep(5)
        else:
            print("[ERROR] Failed to add batch after 5 attempts.")
            return None

    print(f"[RAG] Knowledge base built: {collection.count()} chunks stored")
    
    try:
        marker_path = os.path.join(CHROMA_DIR, ".built_at")
        with open(marker_path, "w") as f:
            f.write(str(os.path.getmtime(CHROMA_DIR)))
    except Exception:
        pass

    return collection


def is_knowledge_base_up_to_date() -> bool:
    if not os.path.exists(CHROMA_DIR):
        return False

    marker_path = os.path.join(CHROMA_DIR, ".built_at")
    if not os.path.exists(marker_path):
        return False

    built_time = os.path.getmtime(marker_path)

    if not os.path.exists(DOCS_DIR):
        return True

    for root, _, files in os.walk(DOCS_DIR):
        for file in files:
            fp = os.path.join(root, file)
            if os.path.getmtime(fp) > built_time:
                return False

    return True


_INIT_LOCK_FILE = os.path.join(os.path.dirname(__file__), "chroma_db", ".init_lock")
_init_completed = False


def ensure_knowledge_base_built(force: bool = False):
    global _init_completed
    if _init_completed and not force:
        print("[RAG] Knowledge base already initialized in this process. Skipping.")
        return None

    if not force and _is_low_memory_mode():
        print("[RAG] Low-memory mode active; skipping ChromaDB build on startup.")
        _init_completed = True
        return None

    if not force and is_knowledge_base_up_to_date():
        print("[RAG] Knowledge Base is up to date. Skipping rebuild.")
        _init_completed = True
        return None

    lock_dir = os.path.dirname(_INIT_LOCK_FILE)
    if lock_dir:
        os.makedirs(lock_dir, exist_ok=True)
    if os.path.exists(_INIT_LOCK_FILE):
        print("[RAG] Another worker is already building the knowledge base. Waiting...")
        import time as _time
        for _ in range(60):
            _time.sleep(1)
            if not os.path.exists(_INIT_LOCK_FILE):
                break
        print("[RAG] Knowledge Base initialized by another worker.")
        _init_completed = True
        return None

    try:
        with open(_INIT_LOCK_FILE, "w") as lf:
            lf.write(str(os.getpid()))
    except Exception:
        pass

    print("[RAG] Knowledge Base missing or outdated. Building now...")
    collection = None
    try:
        collection = build_knowledge_base()
    except Exception as e:
        import traceback
        error_trace = traceback.format_exc()
        print(f"[RAG] Knowledge Base build failed: {e}")
        print(f"[RAG] Diagnostic Traceback:\n{error_trace}")
    finally:
        try:
            os.remove(_INIT_LOCK_FILE)
        except Exception:
            pass

    if collection is not None:
        try:
            count = collection.count()
            print(f"[RAG] Knowledge Base ready - {count} chunks indexed.")
        except Exception as e:
            print(f"[RAG] Knowledge Base validation failed: {e}")
    else:
        print("[RAG] Knowledge Base build returned no collection. Check logs above for errors.")

    _init_completed = True
    return collection


if __name__ == "__main__":
    ensure_knowledge_base_built()
    print("\n[RAG] Done! Multi-format knowledge base is ready.")
