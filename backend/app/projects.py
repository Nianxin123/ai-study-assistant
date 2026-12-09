from __future__ import annotations

import uuid

from .config import UPLOAD_DIR
from .db import database, now_iso


class ProjectError(ValueError):
    pass


def _project_dict(row) -> dict:
    document_count = row["document_count"] if "document_count" in row.keys() else 0
    plan_count = row["plan_count"] if "plan_count" in row.keys() else 0
    return {
        "id": row["id"],
        "name": row["name"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "document_count": document_count,
        "plan_count": plan_count,
    }


def list_projects() -> list[dict]:
    with database() as conn:
        rows = conn.execute(
            """
            SELECT p.*,
                   (SELECT COUNT(*)
                      FROM documents d
                     WHERE d.project_id = p.id) AS document_count,
                   (SELECT COUNT(*)
                      FROM plans pl
                     WHERE pl.project_id = p.id) AS plan_count
              FROM projects p
             ORDER BY p.created_at ASC, p.rowid ASC
            """
        ).fetchall()
    return [_project_dict(row) for row in rows]


def get_project(project_id: str) -> dict | None:
    with database() as conn:
        row = conn.execute(
            """
            SELECT p.*,
                   (SELECT COUNT(*)
                      FROM documents d
                     WHERE d.project_id = p.id) AS document_count,
                   (SELECT COUNT(*)
                      FROM plans pl
                     WHERE pl.project_id = p.id) AS plan_count
              FROM projects p
             WHERE p.id = ?
            """,
            (project_id,),
        ).fetchone()
    return _project_dict(row) if row else None


def default_project() -> dict | None:
    with database() as conn:
        row = conn.execute(
            """
            SELECT p.*,
                   (SELECT COUNT(*)
                      FROM documents d
                     WHERE d.project_id = p.id) AS document_count,
                   (SELECT COUNT(*)
                      FROM plans pl
                     WHERE pl.project_id = p.id) AS plan_count
              FROM projects p
             ORDER BY p.created_at ASC, p.rowid ASC
             LIMIT 1
            """
        ).fetchone()
    return _project_dict(row) if row else None


def resolve_project_id(project_id: str | None) -> str:
    if project_id:
        if get_project(project_id) is None:
            raise ProjectError("学习项目不存在或已被删除。")
        return project_id
    project = default_project()
    if project is None:
        raise ProjectError("还没有学习项目，请先新建一个。")
    return project["id"]


def create_project(name: str) -> dict:
    cleaned = " ".join(str(name or "").split())
    if not cleaned:
        raise ProjectError("项目名称不能为空。")
    if len(cleaned) > 40:
        raise ProjectError("项目名称最多 40 个字符。")
    project_id = uuid.uuid4().hex
    stamp = now_iso()
    with database() as conn:
        conn.execute(
            "INSERT INTO projects (id, name, created_at, updated_at) VALUES (?, ?, ?, ?)",
            (project_id, cleaned, stamp, stamp),
        )
    return get_project(project_id)  # type: ignore[return-value]


def delete_project(project_id: str) -> bool:
    with database() as conn:
        row = conn.execute(
            "SELECT id FROM projects WHERE id = ?", (project_id,)
        ).fetchone()
        if not row:
            return False
        stored_names = [
            item["stored_name"]
            for item in conn.execute(
                "SELECT stored_name FROM documents WHERE project_id = ?",
                (project_id,),
            ).fetchall()
        ]
        conn.execute("DELETE FROM documents WHERE project_id = ?", (project_id,))
        conn.execute("DELETE FROM plans WHERE project_id = ?", (project_id,))
        conn.execute("DELETE FROM messages WHERE project_id = ?", (project_id,))
        conn.execute(
            "DELETE FROM knowledge_graphs WHERE project_id = ?", (project_id,)
        )
        conn.execute("DELETE FROM quiz_attempts WHERE project_id = ?", (project_id,))
        conn.execute("DELETE FROM quizzes WHERE project_id = ?", (project_id,))
        conn.execute("DELETE FROM projects WHERE id = ?", (project_id,))
    for stored_name in stored_names:
        try:
            (UPLOAD_DIR / stored_name).unlink(missing_ok=True)
        except OSError:
            pass
    return True
