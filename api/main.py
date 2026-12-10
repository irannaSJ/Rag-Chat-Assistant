from contextlib import asynccontextmanager
import json
import os
import shutil
import uuid

from fastapi import Depends, FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from auth.security import (
    authenticate_user,
    get_current_user,
    init_user_db,
    register_user,
)
from embeddings.embedder import Embedder
from ingestion.notes_loader import load_notes_file, load_notes_text
from ingestion.pdf_loader import load_pdf
from ingestion.universal_loader import auto_load_file, parse_smart_text_input
from ingestion.website_loader import load_website
from llm.llm_client import LLMClient
from processing.chunker import chunk_text
from prompts.rag_prompt import build_rag_prompt, format_sources
from retriever.retriever import Retriever
from retriever.sql_agent import SQLQueryRouter
from vectorstore.faiss_store import FAISSVectorStore
from vectorstore.sql_store import UserSQLStore


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_user_db()
    app.state.embedder = Embedder()
    yield


app = FastAPI(title="Multi-User Hybrid RAG + SQL API", version="0.4.0", lifespan=lifespan)

allowed_origins = [
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://localhost:3000",
]

extra_origins = os.getenv("ALLOWED_ORIGINS", "")
if extra_origins:
    allowed_origins.extend([o.strip() for o in extra_origins.split(",") if o.strip()])

app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class AuthRequest(BaseModel):
    username: str
    password: str


class WebsiteIngestRequest(BaseModel):
    url: str


class TextNoteIngestRequest(BaseModel):
    title: str = "Quick Note"
    content: str


class ChatRequest(BaseModel):
    query: str
    top_k: int = 6


def _get_user_store(user_id: str) -> FAISSVectorStore:
    """Load or initialize the isolated FAISS vector store for a specific user."""
    embedder: Embedder = app.state.embedder
    user_index_path = f"data/users/{user_id}/faiss.index"
    store = FAISSVectorStore(vector_dim=embedder.dimension, index_path=user_index_path)
    store.load()
    return store


def _ingest_documents(documents: list[dict], source_id: str, user_id: str) -> dict:
    if not documents:
        raise HTTPException(
            status_code=422,
            detail="No readable text or tabular data could be extracted from this source.",
        )

    all_chunks = []
    for doc in documents:
        meta = doc["metadata"].copy()
        meta["source_id"] = source_id
        chunks = chunk_text(doc["text"], meta)
        all_chunks.extend(chunks)

    if not all_chunks:
        raise HTTPException(
            status_code=422,
            detail="Document contained no valid text chunks after processing.",
        )

    embedder: Embedder = app.state.embedder
    vector_store = _get_user_store(user_id)

    embedded_chunks = embedder.embed_chunks(all_chunks)
    vector_store.add_embeddings(embedded_chunks)

    first_meta = documents[0]["metadata"]
    return {
        "status": "Ingested successfully",
        "source": {
            "source_id": source_id,
            "source_name": first_meta.get("source_name", "Untitled"),
            "source_type": first_meta.get("source_type", "UNKNOWN"),
            "url": first_meta.get("url"),
            "chunk_count": len(all_chunks),
        },
        "total_sources": len(vector_store.list_sources()),
    }


@app.get("/health")
async def health():
    return {"status": "ok"}


# --- AUTHENTICATION ENDPOINTS ---

@app.post("/auth/register")
async def register(data: AuthRequest):
    return register_user(data.username, data.password)


@app.post("/auth/login")
async def login(data: AuthRequest):
    return authenticate_user(data.username, data.password)


@app.get("/auth/me")
async def get_me(current_user: dict = Depends(get_current_user)):
    return {"user": current_user}


# --- USER-ISOLATED SOURCE MANAGEMENT ---

@app.get("/sources")
async def get_sources(current_user: dict = Depends(get_current_user)):
    vector_store = _get_user_store(current_user["user_id"])
    return {
        "sources": vector_store.list_sources(),
        "total_chunks": vector_store.total_chunks,
    }


@app.delete("/sources/{source_id}")
async def remove_source(source_id: str, current_user: dict = Depends(get_current_user)):
    user_id = current_user["user_id"]
    vector_store = _get_user_store(user_id)
    deleted = vector_store.delete_source(source_id)

    # Also drop any SQL tables linked to this source
    UserSQLStore(user_id).delete_by_source(source_id)

    if not deleted:
        raise HTTPException(status_code=404, detail="Source not found")
    return {
        "status": "Source removed",
        "sources": vector_store.list_sources(),
    }


@app.delete("/sources")
async def clear_all_sources(current_user: dict = Depends(get_current_user)):
    user_id = current_user["user_id"]
    vector_store = _get_user_store(user_id)
    vector_store.clear()

    # Clear user's SQLite tables and raw uploads
    UserSQLStore(user_id).clear_all()
    user_raw_dir = f"data/users/{user_id}/raw"
    if os.path.exists(user_raw_dir):
        shutil.rmtree(user_raw_dir, ignore_errors=True)

    return {"status": "All sources cleared", "sources": []}


# --- UNIFIED AUTO-INGESTION ENDPOINT ---

@app.post("/ingest/auto")
async def ingest_auto(
    files: list[UploadFile] = File(default=[]),
    text: str = Form(default=""),
    current_user: dict = Depends(get_current_user),
):
    """Unified endpoint: auto-detects uploaded files (PDF/Excel/Image/Docx/Txt), URLs, and raw notes."""
    user_id = current_user["user_id"]
    results = []
    errors = []

    # 1. Process all attached files
    for file in files:
        if not file.filename:
            continue
        raw_dir = f"data/users/{user_id}/raw/uploads"
        os.makedirs(raw_dir, exist_ok=True)

        source_id = f"src_{uuid.uuid4().hex[:10]}"
        safe_path = f"{raw_dir}/{source_id}_{os.path.basename(file.filename)}"

        try:
            with open(safe_path, "wb") as buffer:
                shutil.copyfileobj(file.file, buffer)
            docs = auto_load_file(
                safe_path,
                source_name=file.filename,
                user_id=user_id,
                source_id=source_id,
            )
            res = _ingest_documents(docs, source_id=source_id, user_id=user_id)
            results.append(res["source"])
        except Exception as exc:
            errors.append(f"{file.filename}: {str(exc)}")

    # 2. Process pasted URLs and/or raw notes
    if text and text.strip():
        urls, remaining_note = parse_smart_text_input(text.strip())

        for url in urls:
            try:
                source_id = f"web_{uuid.uuid4().hex[:10]}"
                docs = load_website(url)
                res = _ingest_documents(docs, source_id=source_id, user_id=user_id)
                results.append(res["source"])
            except Exception as exc:
                errors.append(f"{url}: {str(exc)}")

        if remaining_note:
            try:
                source_id = f"note_{uuid.uuid4().hex[:10]}"
                title_preview = remaining_note.splitlines()[0][:40] or "Quick Note"
                docs = load_notes_text(remaining_note, source_name=title_preview)
                res = _ingest_documents(docs, source_id=source_id, user_id=user_id)
                results.append(res["source"])
            except Exception as exc:
                errors.append(f"Note: {str(exc)}")

    if not results and errors:
        raise HTTPException(status_code=422, detail=" | ".join(errors))
    if not results:
        raise HTTPException(status_code=400, detail="Attach files, paste a link, or enter text first.")

    vector_store = _get_user_store(user_id)
    return {
        "status": "Ingested successfully",
        "ingested": results,
        "errors": errors,
        "total_sources": len(vector_store.list_sources()),
    }


# --- INDIVIDUAL INGESTION ENDPOINTS (BACKWARD COMPATIBLE) ---

@app.post("/ingest/pdf")
async def ingest_pdf(
    file: UploadFile = File(...),
    current_user: dict = Depends(get_current_user),
):
    if not file.filename or not file.filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Only PDF files are supported.")

    user_id = current_user["user_id"]
    raw_dir = f"data/users/{user_id}/raw/pdf"
    os.makedirs(raw_dir, exist_ok=True)

    source_id = f"pdf_{uuid.uuid4().hex[:10]}"
    safe_path = f"{raw_dir}/{source_id}_{os.path.basename(file.filename)}"

    try:
        with open(safe_path, "wb") as buffer:
            shutil.copyfileobj(file.file, buffer)
        documents = load_pdf(safe_path, source_name=file.filename)
        return _ingest_documents(documents, source_id=source_id, user_id=user_id)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to process PDF: {str(exc)}")


@app.post("/ingest/notes")
async def ingest_notes_file(
    file: UploadFile = File(...),
    current_user: dict = Depends(get_current_user),
):
    if not file.filename:
        raise HTTPException(status_code=400, detail="Missing filename.")

    user_id = current_user["user_id"]
    raw_dir = f"data/users/{user_id}/raw/notes"
    os.makedirs(raw_dir, exist_ok=True)

    source_id = f"note_{uuid.uuid4().hex[:10]}"
    safe_path = f"{raw_dir}/{source_id}_{os.path.basename(file.filename)}"

    try:
        with open(safe_path, "wb") as buffer:
            shutil.copyfileobj(file.file, buffer)
        documents = load_notes_file(safe_path, source_name=file.filename)
        return _ingest_documents(documents, source_id=source_id, user_id=user_id)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to process notes file: {str(exc)}")


@app.post("/ingest/notes/text")
async def ingest_notes_raw(
    data: TextNoteIngestRequest,
    current_user: dict = Depends(get_current_user),
):
    if not data.content.strip():
        raise HTTPException(status_code=400, detail="Note content cannot be empty.")

    source_id = f"note_{uuid.uuid4().hex[:10]}"
    documents = load_notes_text(data.content, source_name=data.title)
    return _ingest_documents(
        documents,
        source_id=source_id,
        user_id=current_user["user_id"],
    )


@app.post("/ingest/website")
async def ingest_website(
    data: WebsiteIngestRequest,
    current_user: dict = Depends(get_current_user),
):
    url = data.url.strip()
    if not url.startswith(("http://", "https://")):
        url = f"https://{url}"

    try:
        source_id = f"web_{uuid.uuid4().hex[:10]}"
        documents = load_website(url)
        return _ingest_documents(
            documents,
            source_id=source_id,
            user_id=current_user["user_id"],
        )
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Failed to fetch website: {str(exc)}")


# --- HYBRID SQL + VECTOR RAG CHAT ---

def _retrieve_hybrid_context(user_id: str, query: str, top_k: int) -> list[dict]:
    vector_store = _get_user_store(user_id)
    embedder: Embedder = app.state.embedder

    # 1. Run Text-to-SQL router if user has uploaded Excel/CSV tables
    sql_result = SQLQueryRouter().query_user_tables(user_id, query)
    chunks: list[dict] = []

    if sql_result:
        chunks.append({
            "chunk_text": (
                f"[Exact SQL Query Result from '{sql_result['source_file']}']\n"
                f"Executed SQL: {sql_result['sql']}\n"
                f"Matching Rows ({len(sql_result['rows'])}): "
                f"{json.dumps(sql_result['rows'], ensure_ascii=False, default=str)}"
            ),
            "metadata": {
                "source_name": sql_result["source_file"],
                "source_type": "EXCEL",
            },
        })

    # 2. Run semantic vector retrieval across FAISS documents
    if vector_store.total_chunks > 0:
        retriever = Retriever(embedder, vector_store, top_k=top_k)
        chunks.extend(retriever.retrieve(query))

    return chunks


@app.post("/chat")
async def chat(data: ChatRequest, current_user: dict = Depends(get_current_user)):
    user_id = current_user["user_id"]
    retrieved_chunks = _retrieve_hybrid_context(user_id, data.query, data.top_k)

    if not retrieved_chunks:
        return {
            "answer": "I couldn't find enough information in your uploaded sources to answer that.",
            "sources": [],
        }

    prompt = build_rag_prompt(data.query, retrieved_chunks)
    llm = LLMClient()
    answer = llm.generate(prompt)

    return {
        "answer": answer,
        "sources": format_sources(retrieved_chunks),
    }


@app.post("/chat-stream")
async def chat_stream(data: ChatRequest, current_user: dict = Depends(get_current_user)):
    user_id = current_user["user_id"]
    vector_store = _get_user_store(user_id)

    def ndjson_line(payload: dict) -> str:
        return json.dumps(payload, ensure_ascii=False) + "\n"

    if vector_store.total_chunks == 0:
        def empty_store_stream():
            yield ndjson_line({
                "type": "token",
                "content": "No documents ingested yet. Please upload a PDF, Excel file, image, note, or website first.",
            })
        return StreamingResponse(
            empty_store_stream(),
            media_type="application/x-ndjson",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    retrieved_chunks = _retrieve_hybrid_context(user_id, data.query, data.top_k)

    if not retrieved_chunks:
        def no_match_stream():
            yield ndjson_line({"type": "sources", "sources": []})
            yield ndjson_line({
                "type": "token",
                "content": "I couldn't find enough information in your uploaded sources to answer that.",
            })
        return StreamingResponse(
            no_match_stream(),
            media_type="application/x-ndjson",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    sources = format_sources(retrieved_chunks)
    prompt = build_rag_prompt(data.query, retrieved_chunks)
    llm = LLMClient()

    def stream():
        yield ndjson_line({"type": "sources", "sources": sources})
        for token in llm.generate_stream(prompt):
            yield ndjson_line({"type": "token", "content": token})

    return StreamingResponse(
        stream(),
        media_type="application/x-ndjson",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )