from __future__ import annotations

import json
import os
import re
import threading
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parent.parent
PROJECT_DIR = BACKEND_DIR.parent

load_dotenv(BACKEND_DIR / ".env")

DATA_DIR = BACKEND_DIR / "data"
UPLOAD_DIR = DATA_DIR / "uploads"
DB_PATH = DATA_DIR / "study.db"
SETTINGS_PATH = DATA_DIR / "settings.json"

APP_NAME = "知页 AI 学习助手"
APP_VERSION = "0.1.0"
API_PREFIX = "/api"

MAX_UPLOAD_BYTES = 50 * 1024 * 1024
MAX_CHUNKS_PER_DOCUMENT = 3000

SUPPORTED_EXTENSIONS = {
    ".pdf": "pdf",
    ".docx": "docx",
    ".pptx": "pptx",
    ".txt": "txt",
    ".md": "md",
    ".markdown": "md",
}

LEGACY_EXTENSIONS = {
    ".doc": "旧版 Word 文档",
    ".ppt": "旧版 PowerPoint 文档",
}

ALLOWED_MIME_LABELS = "PDF、Word (.docx)、PowerPoint (.pptx)、TXT、Markdown"

_SETTINGS_LOCK = threading.Lock()
_DEFAULT_MODEL = "gpt-4o-mini"


@dataclass(frozen=True)
class AIConfig:
    configured: bool
    api_key: str
    base_url: str
    model: str
    temperature: float
    source: str

    @property
    def is_local_endpoint(self) -> bool:
        host = self.base_url.lower()
        return any(token in host for token in ("localhost", "127.0.0.1", "0.0.0.0"))


def ensure_directories() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)


def _clean_base_url(value: str) -> str:
    return value.strip().rstrip("/")


def _read_saved_settings() -> dict:
    if not SETTINGS_PATH.exists():
        return {}
    try:
        raw = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
        return raw if isinstance(raw, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _env_settings() -> dict:
    api_key = os.getenv("LLM_API_KEY") or os.getenv("OPENAI_API_KEY") or ""
    base_url = os.getenv("LLM_BASE_URL") or os.getenv("OPENAI_BASE_URL") or ""
    model = os.getenv("LLM_MODEL") or os.getenv("OPENAI_MODEL") or ""
    temperature = os.getenv("LLM_TEMPERATURE") or ""
    return {
        "api_key": api_key.strip(),
        "base_url": _clean_base_url(base_url),
        "model": model.strip(),
        "temperature": temperature.strip(),
    }


def get_ai_config() -> AIConfig:
    """Merge saved UI settings over environment variables."""
    env = _env_settings()
    saved = _read_saved_settings()

    api_key = str(saved.get("api_key") or env["api_key"] or "").strip()
    base_url = _clean_base_url(str(saved.get("base_url") or env["base_url"] or ""))
    model = str(saved.get("model") or env["model"] or _DEFAULT_MODEL).strip()

    temperature_raw = saved.get("temperature")
    if temperature_raw is None:
        temperature_raw = env.get("temperature")
    try:
        temperature = float(temperature_raw) if temperature_raw not in (None, "") else 0.2
    except (TypeError, ValueError):
        temperature = 0.2
    temperature = max(0.0, min(temperature, 1.0))

    local_endpoint = any(
        token in base_url.lower() for token in ("localhost", "127.0.0.1", "0.0.0.0")
    )
    configured = bool(api_key or local_endpoint)

    source = "none"
    if any(saved.get(key) for key in ("api_key", "base_url", "model")):
        source = "saved"
    elif env["api_key"] or env["base_url"] or env["model"]:
        source = "env"

    return AIConfig(
        configured=configured,
        api_key=api_key,
        base_url=base_url,
        model=model,
        temperature=temperature,
        source=source,
    )


def mask_key(api_key: str) -> str:
    if not api_key:
        return ""
    if len(api_key) <= 8:
        return "•" * len(api_key)
    return f"{api_key[:3]}…{api_key[-4:]}"


def public_ai_settings() -> dict:
    config = get_ai_config()
    return {
        "configured": config.configured,
        "model": config.model,
        "base_url": config.base_url,
        "api_key_masked": mask_key(config.api_key),
        "has_api_key": bool(config.api_key),
        "source": config.source,
        "mode": "ai" if config.configured else "local",
        "mode_label": (
            f"AI 模式 · {config.model}"
            if config.configured
            else "本地检索模式 · 未连接大模型"
        ),
    }


def save_ai_settings(
    *,
    api_key: str | None = None,
    base_url: str | None = None,
    model: str | None = None,
    temperature: float | None = None,
) -> dict:
    """Persist model settings locally. An empty key does not overwrite an existing one."""
    with _SETTINGS_LOCK:
        saved = _read_saved_settings()
        if api_key is not None and api_key.strip():
            saved["api_key"] = api_key.strip()
        if base_url is not None:
            saved["base_url"] = _clean_base_url(base_url)
        if model is not None and model.strip():
            saved["model"] = model.strip()
        if temperature is not None:
            saved["temperature"] = max(0.0, min(float(temperature), 1.0))

        ensure_directories()
        tmp_path = SETTINGS_PATH.with_suffix(".tmp")
        tmp_path.write_text(
            json.dumps(saved, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        tmp_path.replace(SETTINGS_PATH)
    return public_ai_settings()


def looks_like_url(value: str) -> bool:
    return bool(re.match(r"^https?://", value.strip(), flags=re.IGNORECASE))
