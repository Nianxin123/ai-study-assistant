from __future__ import annotations

from pathlib import Path
from typing import Iterable

from langchain_text_splitters import RecursiveCharacterTextSplitter

from .config import MAX_CHUNKS_PER_DOCUMENT, UPLOAD_DIR
from .db import database, now_iso
from .parser import ParsedDocument, ParseError


def _splitter() -> RecursiveCharacterTextSplitter:
    return RecursiveCharacterTextSplitter(
        chunk_size=800,
        chunk_overlap=120,
        length_function=len,
        separators=["\n\n", "\n", "。", "！", "？", "；", "，", " ", ""],
        keep_separator=True,
    )


def build_chunks(parsed: ParsedDocument) -> list[dict]:
    splitter = _splitter()
    chunks: list[dict] = []
    for section in parsed.sections:
        pieces = splitter.split_text(section.text)
        for piece in pieces:
            piece = piece.strip()
            if not piece:
                continue
            chunks.append(
                {
                    "location": section.location,
                    "content": piece,
                    "char_count": len(piece),
                }
            )
            if len(chunks) > MAX_CHUNKS_PER_DOCUMENT:
                raise ParseError("文档内容过大，请拆分后再上传。")
    return chunks


def ingest_document(
    *,
    project_id: str,
    doc_id: str,
    stored_name: str,
    original_name: str,
    size_bytes: int,
    parsed: ParsedDocument,
    chunks: list[dict],
) -> dict:
    created_at = now_iso()
    with database() as conn:
        conn.execute(
            """
            INSERT INTO documents (
                id, project_id, title, original_name, stored_name, file_type,
                size_bytes, page_count, char_count, chunk_count, status, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'ready', ?)
            """,
            (
                doc_id,
                project_id,
                parsed.title,
                original_name,
                stored_name,
                parsed.file_type,
                size_bytes,
                parsed.page_count,
                parsed.char_count,
                len(chunks),
                created_at,
            ),
        )
        conn.executemany(
            """
            INSERT INTO chunks (document_id, chunk_index, location, content, char_count)
            VALUES (?, ?, ?, ?, ?)
            """,
            [
                (
                    doc_id,
                    index,
                    chunk["location"],
                    chunk["content"],
                    chunk["char_count"],
                )
                for index, chunk in enumerate(chunks)
            ],
        )
    return get_document(doc_id)  # type: ignore[return-value]


def _document_dict(row) -> dict:
    excerpt = row["excerpt"] if "excerpt" in row.keys() else ""
    return {
        "id": row["id"],
        "title": row["title"],
        "original_name": row["original_name"],
        "file_type": row["file_type"],
        "size_bytes": row["size_bytes"],
        "page_count": row["page_count"],
        "char_count": row["char_count"],
        "chunk_count": row["chunk_count"],
        "status": row["status"],
        "created_at": row["created_at"],
        "excerpt": (excerpt or "").strip(),
    }


def list_documents(project_id: str) -> list[dict]:
    with database() as conn:
        rows = conn.execute(
            """
            SELECT d.*,
                   (SELECT substr(c.content, 1, 240)
                      FROM chunks c
                     WHERE c.document_id = d.id
                     ORDER BY c.chunk_index
                     LIMIT 1) AS excerpt
              FROM documents d
             WHERE d.project_id = ?
             ORDER BY d.created_at DESC
            """,
            (project_id,),
        ).fetchall()
    return [_document_dict(row) for row in rows]


def get_document(doc_id: str) -> dict | None:
    with database() as conn:
        row = conn.execute(
            """
            SELECT d.*,
                   (SELECT substr(c.content, 1, 240)
                      FROM chunks c
                     WHERE c.document_id = d.id
                     ORDER BY c.chunk_index
                     LIMIT 1) AS excerpt
              FROM documents d
             WHERE d.id = ?
            """,
            (doc_id,),
        ).fetchone()
    return _document_dict(row) if row else None


def get_documents_by_ids(
    doc_ids: Iterable[str] | None = None,
    project_id: str | None = None,
) -> list[dict]:
    docs = list_documents(project_id) if project_id else []
    if not doc_ids:
        return docs
    wanted = set(doc_ids)
    return [doc for doc in docs if doc["id"] in wanted]


def get_chunks(doc_ids: Iterable[str] | None = None) -> list[dict]:
    params: list[str] = []
    where = ""
    if doc_ids:
        ids = list(dict.fromkeys(doc_ids))
        if not ids:
            return []
        placeholders = ",".join("?" for _ in ids)
        where = f"WHERE d.id IN ({placeholders})"
        params = ids
    with database() as conn:
        rows = conn.execute(
            f"""
            SELECT c.id, c.document_id, c.chunk_index, c.location,
                   c.content, c.char_count,
                   d.title AS document_title, d.file_type, d.created_at AS document_created
              FROM chunks c
              JOIN documents d ON d.id = c.document_id
              {where}
             ORDER BY d.created_at, c.chunk_index
            """,
            params,
        ).fetchall()
    return [dict(row) for row in rows]


def delete_document(doc_id: str) -> bool:
    with database() as conn:
        row = conn.execute(
            "SELECT stored_name FROM documents WHERE id = ?", (doc_id,)
        ).fetchone()
        if not row:
            return False
        conn.execute("DELETE FROM documents WHERE id = ?", (doc_id,))
    file_path = UPLOAD_DIR / row["stored_name"]
    try:
        file_path.unlink(missing_ok=True)
    except OSError:
        pass
    return True


def document_stats(project_id: str | None = None) -> dict:
    where = "WHERE project_id = ?" if project_id else ""
    params: tuple[str, ...] = (project_id,) if project_id else ()
    with database() as conn:
        row = conn.execute(
            f"""
            SELECT COUNT(*) AS documents,
                   COALESCE(SUM(char_count), 0) AS chars,
                   COALESCE(SUM(chunk_count), 0) AS chunks
              FROM documents
              {where}
            """,
            params,
        ).fetchone()
    return {
        "documents": row["documents"],
        "chars": row["chars"],
        "chunks": row["chunks"],
    }


def store_file_path(stored_name: str) -> Path:
    return UPLOAD_DIR / stored_name
