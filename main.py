from pathlib import Path
from typing import List
import os
import re
import uuid

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from pypdf import PdfReader

BASE_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = BASE_DIR / "static"
MAX_FILE_SIZE = 20 * 1024 * 1024
documents = {}

app = FastAPI(title="DocuMind", version="1.0.0", description="A privacy-friendly PDF question-answering workspace.")
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


class AskRequest(BaseModel):
    document_id: str
    question: str


def clean_text(text: str) -> str:
    text = text.replace("\\x00", " ")
    text = re.sub(r"[ \\t]+", " ", text)
    text = re.sub(r"\\n{3,}", "\\n\\n", text)
    return text.strip()


def split_into_chunks(pages: List[dict], chunk_size: int = 1100, overlap: int = 180):
    chunks = []
    for page in pages:
        text = page["text"]
        start = 0
        while start < len(text):
            end = min(len(text), start + chunk_size)
            piece = text[start:end].strip()
            if piece:
                chunks.append({"page": page["page"], "text": piece})
            if end == len(text):
                break
            start = max(start + 1, end - overlap)
    return chunks


def terms(text: str):
    stop = {"the", "and", "for", "that", "with", "this", "from", "what", "when", "where",
            "which", "who", "how", "why", "are", "was", "were", "can", "does", "into",
            "about", "their", "there", "have", "has", "had", "you", "your", "will", "would"}
    return [w for w in re.findall(r"[a-zA-Z0-9]{2,}", text.lower()) if w not in stop]


def rank_chunks(question: str, chunks: list):
    q_terms = terms(question)
    if not q_terms:
        return []
    ranked = []
    for chunk in chunks:
        body = chunk["text"].lower()
        score = sum(body.count(term) for term in set(q_terms))
        if score:
            # Slightly prefer focused passages over very long/noisy ones.
            score = score / (1 + len(body) / 3500)
            ranked.append((score, chunk))
    ranked.sort(key=lambda item: item[0], reverse=True)
    return [chunk for _, chunk in ranked[:4]]


def extractive_answer(question: str, chunks: list):
    ranked = rank_chunks(question, chunks)
    if not ranked:
        return {
            "answer": "I couldn't find a strong match in this document. Try using a key term from the PDF or asking a more specific question.",
            "sources": []
        }
    sentences = []
    q_terms = set(terms(question))
    for chunk in ranked:
        for sentence in re.split(r"(?<=[.!?])\\s+|\\n+", chunk["text"]):
            sentence = sentence.strip()
            if len(sentence) < 35:
                continue
            words = set(terms(sentence))
            overlap = len(q_terms & words)
            if overlap:
                sentences.append((overlap / max(1, len(words) ** 0.35), sentence, chunk["page"]))
    sentences.sort(key=lambda x: x[0], reverse=True)
    selected = []
    seen = set()
    for _, sentence, page in sentences:
        key = sentence[:100].lower()
        if key not in seen:
            selected.append({"text": sentence, "page": page})
            seen.add(key)
        if len(selected) == 3:
            break
    if not selected:
        selected = [{"text": ranked[0]["text"][:650], "page": ranked[0]["page"]}]
    answer = "Here are the most relevant passages I found. This basic mode retrieves and quotes matching text rather than generating a verified explanation:\\n\\n"
    answer += "\\n\\n".join(f"• {item['text']}" for item in selected)
    return {"answer": answer, "sources": [{"page": p, "excerpt": t} for t, p in [(x["text"], x["page"]) for x in selected]]}


@app.get("/")
def home():
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/health")
def health():
    return {"status": "ok", "name": "DocuMind"}


@app.post("/api/upload")
async def upload_pdf(file: UploadFile = File(...)):
    if not file.filename or not file.filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Please upload a PDF file.")
    content = await file.read()
    if len(content) > MAX_FILE_SIZE:
        raise HTTPException(status_code=413, detail="PDF is too large. Maximum size is 20 MB.")
    if not content.startswith(b"%PDF"):
        raise HTTPException(status_code=400, detail="The uploaded file does not appear to be a valid PDF.")
    try:
        import io
        reader = PdfReader(io.BytesIO(content))
        pages = []
        for index, page in enumerate(reader.pages, start=1):
            page_text = clean_text(page.extract_text() or "")
            if page_text:
                pages.append({"page": index, "text": page_text})
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Could not read this PDF: {exc}")
    if not pages:
        raise HTTPException(status_code=422, detail="No selectable text was found. Scanned PDFs need OCR, which is not included yet.")
    doc_id = str(uuid.uuid4())
    chunks = split_into_chunks(pages)
    documents[doc_id] = {"name": Path(file.filename).name, "pages": pages, "chunks": chunks}
    return {
        "document_id": doc_id,
        "name": Path(file.filename).name,
        "page_count": len(reader.pages),
        "text_pages": len(pages),
        "word_count": sum(len(p["text"].split()) for p in pages)
    }


@app.post("/api/ask")
def ask(payload: AskRequest):
    doc = documents.get(payload.document_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found. Upload it again.")
    question = payload.question.strip()
    if not question:
        raise HTTPException(status_code=400, detail="Please enter a question.")
    if len(question) > 1000:
        raise HTTPException(status_code=400, detail="Question is too long.")
    result = extractive_answer(question, doc["chunks"])
    return result


@app.get("/api/document/{document_id}/summary")
def summary(document_id: str):
    doc = documents.get(document_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found.")
    # A simple local preview: first text from each of the first few pages.
    excerpts = []
    for page in doc["pages"][:5]:
        text = page["text"].strip()
        excerpts.append({"page": page["page"], "text": text[:420] + ("…" if len(text) > 420 else "")})
    return {"name": doc["name"], "pages": len(doc["pages"]), "excerpts": excerpts}


@app.delete("/api/document/{document_id}")
def delete_document(document_id: str):
    if document_id not in documents:
        raise HTTPException(status_code=404, detail="Document not found.")
    del documents[document_id]
    return {"deleted": True}
