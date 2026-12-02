from __future__ import annotations

from typing import Any

from langchain_core.messages import BaseMessage
from langchain_openai import ChatOpenAI

from .config import AIConfig, get_ai_config


def get_chat_model(config: AIConfig | None = None) -> ChatOpenAI | None:
    config = config or get_ai_config()
    if not config.configured:
        return None

    api_key = config.api_key
    if not api_key and config.is_local_endpoint:
        api_key = "local-model"

    kwargs: dict[str, Any] = {
        "model": config.model,
        "api_key": api_key,
        "temperature": config.temperature,
        "timeout": 300,
        "max_retries": 1,
    }
    if config.base_url:
        kwargs["base_url"] = config.base_url
    return ChatOpenAI(**kwargs)


def message_text(message: BaseMessage) -> str:
    content = message.content
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict):
                text = block.get("text")
                if isinstance(text, str):
                    parts.append(text)
        return "".join(parts)
    return str(content)


def invoke_text(messages: list[BaseMessage], config: AIConfig | None = None) -> str:
    model = get_chat_model(config)
    if model is None:
        raise RuntimeError("尚未配置 AI 模型")
    response = model.invoke(messages)
    return message_text(response).strip()
