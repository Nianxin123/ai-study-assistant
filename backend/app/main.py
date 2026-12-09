from __future__ import annotations

import logging
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, File, HTTPException, Query, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from .chat import ChatError, answer_question, clear_history, get_history
from .config import (
    ALLOWED_MIME_LABELS,
    API_PREFIX,
    APP_NAME,
    APP_VERSION,
    LEGACY_EXTENSIONS,
    MAX_UPLOAD_BYTES,
    SUPPORTED_EXTENSIONS,
    UPLOAD_DIR,
    ensure_directories,
    get_ai_config,
    looks_like_url,
    public_ai_settings,
    save_ai_settings,
)
from .db import init_db
from .graph import GraphError, generate_graph, get_graph_state
from .documents import (
    build_chunks,
    delete_document,
    document_stats,
    ingest_document,
    list_documents,
)
from .parser import ParseError, parse_document
from .planner import (
    PlanError,
    generate_plan,
    get_latest_plan,
    plan_progress,
    toggle_task,
)
from .quiz import (
    QuizAnswer,
    QuizError,
    generate_quiz,
    get_attempt_bundle,
    get_day_quiz_state,
    get_quiz_state,
    grade_quiz,
)
from .projects import (
    ProjectError,
    create_project as create_project_record,
    delete_project,
    list_projects,
    resolve_project_id,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_: FastAPI):
    ensure_directories()
    init_db()
    logger.info("%s v%s 启动", APP_NAME, APP_VERSION)
    yield


app = FastAPI(
    title=APP_NAME,
    version=APP_VERSION,
    description="上传资料，自动生成每日学习计划，并基于资料进行 AI 问答。",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


class ProjectIn(BaseModel):
    name: str = Field(min_length=1, max_length=40)


class PlanGenerateIn(BaseModel):
    project_id: Optional[str] = None
    days_count: int = Field(default=7, ge=3, le=30)
    start_date: Optional[str] = None
    document_ids: Optional[list[str]] = None


class TaskUpdateIn(BaseModel):
    completed: bool


class GraphGenerateIn(BaseModel):
    project_id: Optional[str] = None
    document_ids: Optional[list[str]] = None


class ChatIn(BaseModel):
    project_id: Optional[str] = None
    question: str = Field(min_length=1, max_length=3000)
    document_ids: Optional[list[str]] = None


class QuizGenerateIn(BaseModel):
    project_id: Optional[str] = None
    document_ids: Optional[list[str]] = None
    count: int = Field(default=5, ge=3, le=20)
    difficulty: str = Field(default="medium")
    question_type: str = Field(default="short")
    day_index: Optional[int] = Field(default=None, ge=1)
    regenerate: bool = False


class QuizAnswerIn(BaseModel):
    question_id: str = Field(min_length=1, max_length=40)
    answer: str = Field(default="", max_length=2000)


class QuizGradeIn(BaseModel):
    project_id: Optional[str] = None
    answers: list[QuizAnswerIn] = Field(default_factory=list)


class SettingsIn(BaseModel):
    api_key: Optional[str] = None
    base_url: Optional[str] = None
    model: Optional[str] = None
    temperature: Optional[float] = Field(default=None, ge=0, le=1)


def _project_id(project_id: Optional[str]) -> str:
    try:
        return resolve_project_id(project_id)
    except ProjectError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get(f"{API_PREFIX}/health")
def health():
    config = get_ai_config()
    return {
        "status": "ok",
        "app": APP_NAME,
        "version": APP_VERSION,
        "ai_mode": "ai" if config.configured else "local",
        "model": config.model if config.configured else None,
        "projects": len(list_projects()),
        "stats": document_stats(),
    }


@app.get(f"{API_PREFIX}/projects")
def projects():
    return {"projects": list_projects()}


@app.post(f"{API_PREFIX}/projects", status_code=201)
def add_project(payload: ProjectIn):
    try:
        project = create_project_record(payload.name)
    except ProjectError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"project": project}


@app.delete(f"{API_PREFIX}/projects/{{project_id}}")
def remove_project(project_id: str):
    try:
        if not delete_project(project_id):
            raise HTTPException(status_code=404, detail="学习项目不存在或已被删除。")
    except ProjectError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"ok": True}


@app.get(f"{API_PREFIX}/documents")
def documents(project_id: Optional[str] = Query(default=None)):
    pid = _project_id(project_id)
    return {
        "project_id": pid,
        "documents": list_documents(pid),
        "stats": document_stats(pid),
    }


@app.post(f"{API_PREFIX}/documents", status_code=201)
async def upload_document(
    file: UploadFile = File(...),
    project_id: Optional[str] = Query(default=None),
):
    pid = _project_id(project_id)
    raw_name = file.filename or "未命名资料"
    original_name = Path(raw_name.replace("\\", "/")).name.strip()
    if not original_name:
        raise HTTPException(status_code=400, detail="文件名无效。")

    suffix = Path(original_name).suffix.lower()
    if suffix in LEGACY_EXTENSIONS:
        raise HTTPException(
            status_code=415,
            detail=f"暂不支持{LEGACY_EXTENSIONS[suffix]}，请另存为 .docx / .pptx 后重新上传。",
        )
    if suffix not in SUPPORTED_EXTENSIONS:
        raise HTTPException(
            status_code=415,
            detail=f"暂不支持该格式。支持：{ALLOWED_MIME_LABELS}。",
        )

    ensure_directories()
    doc_id = uuid.uuid4().hex
    stored_name = f"{doc_id}{suffix}"
    target = UPLOAD_DIR / stored_name
    size_bytes = 0

    try:
        with target.open("wb") as stream:
            while True:
                block = await file.read(1024 * 1024)
                if not block:
                    break
                size_bytes += len(block)
                if size_bytes > MAX_UPLOAD_BYTES:
                    raise HTTPException(
                        status_code=413,
                        detail="文件超过 50 MB 上限，请压缩或拆分后上传。",
                    )
                stream.write(block)
    except HTTPException:
        target.unlink(missing_ok=True)
        raise
    except OSError as exc:
        target.unlink(missing_ok=True)
        logger.exception("Failed to save upload")
        raise HTTPException(status_code=500, detail="文件保存失败，请重试。") from exc
    finally:
        await file.close()

    if size_bytes == 0:
        target.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail="上传的文件为空。")

    def process() -> dict:
        parsed = parse_document(target, original_name)
        chunks = build_chunks(parsed)
        return ingest_document(
            project_id=pid,
            doc_id=doc_id,
            stored_name=stored_name,
            original_name=original_name,
            size_bytes=size_bytes,
            parsed=parsed,
            chunks=chunks,
        )

    try:
        doc = await run_in_threadpool(process)
    except ParseError as exc:
        target.unlink(missing_ok=True)
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        target.unlink(missing_ok=True)
        logger.exception("Failed to parse uploaded document")
        raise HTTPException(status_code=500, detail="资料解析失败，请稍后重试。") from exc
    return doc


@app.delete(f"{API_PREFIX}/documents/{{doc_id}}")
def remove_document(doc_id: str):
    if not delete_document(doc_id):
        raise HTTPException(status_code=404, detail="资料不存在或已被删除。")
    return {"ok": True}


@app.get(f"{API_PREFIX}/plan")
def latest_plan(project_id: Optional[str] = Query(default=None)):
    return {"plan": get_latest_plan(_project_id(project_id))}


@app.post(f"{API_PREFIX}/plan/generate")
async def create_plan(payload: PlanGenerateIn):
    pid = _project_id(payload.project_id)
    try:
        plan = await run_in_threadpool(
            generate_plan,
            project_id=pid,
            days_count=payload.days_count,
            start_date=payload.start_date,
            document_ids=payload.document_ids,
        )
    except PlanError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("Failed to generate plan")
        raise HTTPException(status_code=500, detail="学习计划生成失败，请稍后重试。") from exc
    done, total = plan_progress(plan)
    return {"plan": plan, "progress": {"done": done, "total": total}}


@app.patch(f"{API_PREFIX}/plan/{{plan_id}}/tasks/{{task_id}}")
def update_task(plan_id: str, task_id: str, payload: TaskUpdateIn):
    try:
        plan = toggle_task(plan_id, task_id, payload.completed)
    except PlanError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    done, total = plan_progress(plan)
    return {"plan": plan, "progress": {"done": done, "total": total}}


@app.get(f"{API_PREFIX}/graph")
def knowledge_graph(project_id: Optional[str] = Query(default=None)):
    return get_graph_state(_project_id(project_id))


@app.post(f"{API_PREFIX}/graph/generate")
async def rebuild_knowledge_graph(payload: GraphGenerateIn):
    pid = _project_id(payload.project_id)
    try:
        graph = await run_in_threadpool(
            generate_graph,
            project_id=pid,
            document_ids=payload.document_ids,
        )
    except GraphError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("Failed to generate knowledge graph")
        raise HTTPException(
            status_code=500, detail="知识图谱生成失败，请稍后重试。"
        ) from exc
    return {"graph": graph, "stale": False}


@app.get(f"{API_PREFIX}/quiz")
def quiz_state(project_id: Optional[str] = Query(default=None)):
    return get_quiz_state(_project_id(project_id))


@app.get(f"{API_PREFIX}/quiz/days/{{day_index}}")
def day_quiz_state(
    day_index: int,
    project_id: Optional[str] = Query(default=None),
):
    if day_index < 1:
        raise HTTPException(status_code=400, detail="天数需要从 1 开始。")
    return get_day_quiz_state(_project_id(project_id), day_index)


@app.post(f"{API_PREFIX}/quiz/generate")
async def create_quiz(payload: QuizGenerateIn):
    pid = _project_id(payload.project_id)
    try:
        quiz = await run_in_threadpool(
            generate_quiz,
            project_id=pid,
            document_ids=payload.document_ids,
            count=payload.count,
            difficulty=payload.difficulty,
            question_type=payload.question_type,
            day_index=payload.day_index,
            regenerate=payload.regenerate,
        )
    except QuizError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("Failed to generate quiz")
        raise HTTPException(status_code=500, detail="自测题生成失败，请稍后重试。") from exc
    return {"quiz": quiz}


@app.post(f"{API_PREFIX}/quiz/{{quiz_id}}/grade")
async def grade_quiz_endpoint(quiz_id: str, payload: QuizGradeIn):
    pid = _project_id(payload.project_id)
    answers = [
        QuizAnswer(question_id=item.question_id, answer=item.answer)
        for item in payload.answers
    ]
    try:
        attempt = await run_in_threadpool(
            grade_quiz,
            quiz_id,
            answers=answers,
            project_id=pid,
        )
    except QuizError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("Failed to grade quiz")
        raise HTTPException(status_code=500, detail="自动批改失败，请稍后重试。") from exc
    return {"attempt": attempt}


@app.get(f"{API_PREFIX}/quiz/attempts/{{attempt_id}}")
def quiz_attempt(
    attempt_id: str,
    project_id: Optional[str] = Query(default=None),
):
    bundle = get_attempt_bundle(attempt_id, _project_id(project_id))
    if not bundle:
        raise HTTPException(status_code=404, detail="没有找到这次练习记录。")
    return bundle


@app.post(f"{API_PREFIX}/chat")
async def chat(payload: ChatIn):
    pid = _project_id(payload.project_id)
    try:
        return await run_in_threadpool(
            answer_question,
            payload.question,
            payload.document_ids,
            pid,
        )
    except ChatError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("Chat failed")
        raise HTTPException(status_code=500, detail="问答服务暂时不可用，请稍后重试。") from exc


@app.get(f"{API_PREFIX}/chat/history")
def chat_history(
    limit: int = Query(default=100, ge=1, le=300),
    project_id: Optional[str] = Query(default=None),
):
    return {"messages": get_history(_project_id(project_id), limit)}


@app.delete(f"{API_PREFIX}/chat/history")
def remove_chat_history(project_id: Optional[str] = Query(default=None)):
    clear_history(_project_id(project_id))
    return {"ok": True}


@app.get(f"{API_PREFIX}/settings")
def settings():
    return public_ai_settings()


@app.put(f"{API_PREFIX}/settings")
def update_settings(payload: SettingsIn):
    if payload.base_url is not None and payload.base_url.strip():
        if not looks_like_url(payload.base_url):
            raise HTTPException(
                status_code=400,
                detail="接口地址需要以 http:// 或 https:// 开头。",
            )
    if payload.model is not None and not payload.model.strip():
        raise HTTPException(status_code=400, detail="模型名称不能为空。")
    try:
        return save_ai_settings(
            api_key=payload.api_key,
            base_url=payload.base_url,
            model=payload.model,
            temperature=payload.temperature,
        )
    except OSError as exc:
        logger.exception("Failed to save settings")
        raise HTTPException(status_code=500, detail="设置保存失败。") from exc


@app.get("/")
def root():
    return {
        "app": APP_NAME,
        "version": APP_VERSION,
        "api": API_PREFIX,
        "docs": "/docs",
        "frontend": "http://localhost:5173",
    }
