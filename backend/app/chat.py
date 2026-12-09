from __future__ import annotations

import json
import logging
import re
import uuid
from datetime import date, datetime, timedelta
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

from .config import get_ai_config
from .db import database, now_iso
from .documents import get_chunks, get_documents_by_ids
from .llm import invoke_text
from .planner import get_latest_plan
from .retrieval import (
    is_summary_question,
    make_snippet,
    select_context,
    tokenize,
)

logger = logging.getLogger(__name__)

_SENTENCE_SPLIT = re.compile(r"(?<=[。！？!?；;])\s*")
_CN_DIGITS = {
    "一": 1,
    "二": 2,
    "三": 3,
    "四": 4,
    "五": 5,
    "六": 6,
    "七": 7,
    "八": 8,
    "九": 9,
}
_PLAN_DAY_HINT = re.compile(r"第\s*(\d+|[一二三四五六七八九十]+)\s*天")


class ChatError(ValueError):
    pass


def _citation_from_chunk(index: int, chunk: dict, question: str) -> dict:
    return {
        "index": index,
        "document_id": chunk["document_id"],
        "document_title": chunk["document_title"],
        "file_type": chunk["file_type"],
        "location": chunk.get("location") or "",
        "snippet": make_snippet(chunk["content"], question, 380),
        "content": chunk["content"],
    }


def _context_blocks(citations: list[dict]) -> str:
    blocks: list[str] = []
    for citation in citations:
        blocks.append(
            f"[{citation['index']}] 资料：《{citation['document_title']}》"
            f"｜{citation['location'] or '正文'}\n{citation['content']}"
        )
    return "\n\n".join(blocks)


def _history_rows(project_id: str, limit: int = 8) -> list[dict]:
    with database() as conn:
        rows = conn.execute(
            """
            SELECT role, content, created_at
              FROM messages
             WHERE project_id = ?
             ORDER BY created_at DESC, rowid DESC
             LIMIT ?
            """,
            (project_id, limit),
        ).fetchall()
    return [dict(row) for row in reversed(rows)]


def get_history(project_id: str, limit: int = 100) -> list[dict]:
    with database() as conn:
        rows = conn.execute(
            """
            SELECT id, role, content, citations_json, mode, created_at
              FROM messages
             WHERE project_id = ?
             ORDER BY created_at ASC, rowid ASC
             LIMIT ?
            """,
            (project_id, limit),
        ).fetchall()
    messages: list[dict] = []
    for row in rows:
        try:
            citations = json.loads(row["citations_json"])
        except json.JSONDecodeError:
            citations = []
        messages.append(
            {
                "id": row["id"],
                "role": row["role"],
                "content": row["content"],
                "citations": citations if isinstance(citations, list) else [],
                "mode": row["mode"],
                "created_at": row["created_at"],
            }
        )
    return messages


def clear_history(project_id: str) -> None:
    with database() as conn:
        conn.execute("DELETE FROM messages WHERE project_id = ?", (project_id,))


def _save_exchange(
    question: str,
    answer: str,
    citations: list[dict],
    mode: str,
    project_id: str,
) -> dict:
    user_id = uuid.uuid4().hex
    assistant_id = uuid.uuid4().hex
    created_at = now_iso()
    with database() as conn:
        conn.execute(
            """
            INSERT INTO messages (id, project_id, role, content, citations_json, mode, created_at)
            VALUES (?, ?, 'user', ?, '[]', ?, ?)
            """,
            (user_id, project_id, question, mode, created_at),
        )
        conn.execute(
            """
            INSERT INTO messages (id, project_id, role, content, citations_json, mode, created_at)
            VALUES (?, ?, 'assistant', ?, ?, ?, ?)
            """,
            (
                assistant_id,
                project_id,
                answer,
                json.dumps(citations, ensure_ascii=False),
                mode,
                created_at,
            ),
        )
    return {
        "id": assistant_id,
        "role": "assistant",
        "content": answer,
        "citations": citations,
        "mode": mode,
        "created_at": created_at,
    }


def _best_sentence(text: str, question: str) -> str:
    query_terms = set(token for token in tokenize(question) if len(token) >= 2)
    candidates: list[tuple[int, str]] = []
    for raw in _SENTENCE_SPLIT.split(text or ""):
        sentence = " ".join(raw.split()).strip(" -#*•\t")
        if len(sentence) < 18:
            continue
        lowered = sentence.lower()
        overlap = sum(1 for term in query_terms if term in lowered)
        candidates.append((overlap, sentence))
    if not candidates:
        return " ".join((text or "").split())[:150]
    candidates.sort(key=lambda item: (item[0], min(len(item[1]), 80)), reverse=True)
    return candidates[0][1][:180]


def _local_answer(question: str, citations: list[dict]) -> tuple[str, list[dict]]:
    if not citations:
        return (
            "资料中暂时没有检索到相关内容。你可以换一种问法，或补充上传更相关的资料。",
            [],
        )

    selected = citations[: min(4, len(citations))]
    if is_summary_question(question):
        lines = ["以下是从资料中梳理出的内容线索：", ""]
        for citation in selected:
            excerpt = citation["snippet"].replace("\n", " ")
            lines.append(f"- **{citation['document_title']}** · {citation['location']}：{excerpt} [{citation['index']}]")
        lines.append("")
        lines.append("> 当前未连接大模型，以上为资料原文摘录。连接模型后，我可以进一步归纳成完整答案。")
        return "\n".join(lines), selected

    lines = ["我在资料中检索到以下相关内容：", ""]
    for citation in selected:
        sentence = _best_sentence(citation["content"], question)
        lines.append(f"- {sentence} [{citation['index']}]")
    lines.append("")
    lines.append("> 当前未连接大模型，以上为本地检索摘录。连接模型后，我可以基于这些资料生成完整回答。")
    return "\n".join(lines), selected


def _llm_answer(
    question: str,
    citations: list[dict],
    *,
    document_count: int,
    history: list[dict],
) -> str:
    config = get_ai_config()
    if not config.configured:
        raise RuntimeError("not configured")

    system = f"""
你是「知页」的 AI 学习助手。你正在帮助一位学习者理解他上传的 {document_count} 份资料。

回答规则：
1. 【参考资料】是重要的依据，但不是唯一来源。资料能回答的部分优先使用资料，并在相应句子后标注引用编号，例如 [1]、[2]；编号只能来自提供的资料。
2. 如果资料没有覆盖、覆盖不完整，或问题需要概念解释、原理推演、例子、类比、记忆方法和学习建议，可以结合通用的学科知识补充。补充内容不要编造引用编号，也不要把通用知识说成资料原文。
3. 不要用大段篇幅说明“资料里没有写什么”。资料不足时，用一两句话说明，然后直接给出有用的解释，不要因为缺少逐字定义就拒绝回答。
4. 需要区分来源时，用自然的表述，例如“资料中的依据是……；下面再补充一点通用知识……”。
5. 解析自测题时，围绕题目考查的概念讲清楚：正确答案为什么成立、其他选项错在哪里、学习者的作答问题出在哪、怎样理解和记忆。题目和资料里没有给出的选项、定义或数据不要虚构。
6. 回答要像一位耐心的老师：先给直接结论，再用通俗语言展开；术语第一次出现时顺带解释；能举例或类比就举例。避免空话、套话和复述目录。
7. 如果涉及你不确定、可能过时或有争议的事实，明确说明不确定性，不要编造。
8. 用中文回答，可以使用 Markdown（标题、列表、粗体）。一般控制在 600 字以内；用户要求详细解析时可以适当展开。
9. 不要提及“参考资料中第几段”这类内部结构，只使用引用编号。
10. 如果用户要求出题、总结、比较或列提纲，优先基于资料，但允许用通用知识补全资料没有覆盖的部分，并标明补充内容。
""".strip()

    messages: list[Any] = [SystemMessage(content=system)]
    for item in history[-6:]:
        if item["role"] == "user":
            messages.append(HumanMessage(content=item["content"]))
        elif item["role"] == "assistant":
            messages.append(AIMessage(content=item["content"]))

    human = f"""
【参考资料】
{_context_blocks(citations)}

【学习者的提问】
{question}

请回答上面的问题。资料能够支撑的内容请标注引用编号；资料没有覆盖的部分，可以结合通用知识补充并说明，不要因为资料缺少原文而拒绝回答。
""".strip()
    messages.append(HumanMessage(content=human))
    return invoke_text(messages, config)


def _parse_day_number(value: str) -> int:
    value = (value or "").strip()
    if value.isdigit():
        return int(value)
    if value == "十":
        return 10
    if "十" in value:
        tens, _, ones = value.partition("十")
        return (_CN_DIGITS.get(tens, 1) * 10) + (_CN_DIGITS.get(ones, 0) if ones else 0)
    return _CN_DIGITS.get(value, 0)


def _plan_intent(question: str) -> str | None:
    text = (question or "").strip()
    if not text:
        return None
    if _PLAN_DAY_HINT.search(text):
        return "day"
    if any(word in text for word in ("今天", "今日", "明天", "后天")):
        if any(
            word in text
            for word in ("任务", "学", "安排", "计划", "知识点", "做什么", "进度", "完成", "复习")
        ):
            return "day"
    if any(word in text for word in ("接下来", "下一步", "这周", "本周")):
        if any(word in text for word in ("学", "任务", "安排", "计划")):
            return "day"
    if any(word in text for word in ("学习计划", "今日任务", "每日任务")):
        if any(
            word in text
            for word in ("是什么", "什么内容", "概览", "多少天", "几天", "有哪些", "安排", "进度")
        ):
            return "overview"
        return "day"
    return None


def _plan_date_label(day: dict) -> str:
    raw = (day.get("date") or "").strip()
    weekday = (day.get("weekday") or "").strip()
    try:
        parsed = date.fromisoformat(raw)
    except ValueError:
        return " ".join(item for item in (raw, weekday) if item)
    label = f"{parsed.year}年{parsed.month}月{parsed.day}日"
    return f"{label} · {weekday}" if weekday else label


def _plan_overview_answer(plan: dict) -> str:
    days = plan.get("days") or []
    lines = [f"**{plan.get('title') or '你的学习计划'}**", ""]
    overview = (plan.get("overview") or "").strip()
    if overview:
        lines.extend([overview, ""])
    lines.append(f"计划共 {len(days)} 天：")
    for day in days:
        lines.append(
            f"- 第 {day.get('day_index')} 天（{_plan_date_label(day)}）：{day.get('title') or '未命名'}"
        )
    lines.extend(
        [
            "",
            "你可以继续问“今天的任务是什么”“明天学什么”或“第 3 天要掌握哪些知识点”，我会展开当天安排。",
        ]
    )
    return "\n".join(lines)


def _plan_day_answer(day: dict, label: str, note: str = "") -> str:
    title = day.get("title") or "当天的学习安排"
    day_index = int(day.get("day_index") or 0)
    if f"第 {day_index} 天" in label:
        heading = f"**{label}（{_plan_date_label(day)}）：{title}**"
    else:
        heading = f"**{label}（{_plan_date_label(day)}）· 第 {day_index} 天：{title}**"
    lines = [heading]
    if note:
        lines.extend(["", note])
    summary = (day.get("summary") or "").strip()
    if summary:
        lines.extend(["", summary])

    knowledge_points = day.get("knowledge_points") or []
    if knowledge_points:
        lines.extend(["", "**当天的核心知识点**"])
        for index, point in enumerate(knowledge_points[:5], 1):
            concept = (point.get("concept") or "").strip()
            if not concept:
                continue
            location = (point.get("location") or "").strip()
            location_text = f"（{location}）" if location else ""
            explanation = (point.get("explanation") or "").strip()
            explanation_text = f"：{explanation}" if explanation else ""
            lines.append(f"{index}. **{concept}**{location_text}{explanation_text}")
    else:
        lines.extend(
            [
                "",
                "> 这份计划是旧版本，还没有拆出核心知识点。可以在「学习计划」中重新规划。",
            ]
        )

    tasks = day.get("tasks") or []
    if tasks:
        lines.extend(["", "**当天的学习任务**"])
        for task in tasks:
            mark = "✓" if task.get("completed") else "○"
            minutes = task.get("minutes")
            minutes_text = f" · {minutes} 分钟" if minutes else ""
            lines.append(f"- {mark} **{task.get('title') or '未命名任务'}**{minutes_text}")
            detail = (task.get("detail") or "").strip()
            if detail:
                lines.append(f"  {detail}")

    done = sum(1 for task in tasks if task.get("completed"))
    total = len(tasks)
    duration = day.get("duration_minutes") or sum(
        int(task.get("minutes") or 0) for task in tasks
    )
    lines.extend(["", f"预计用时 {duration} 分钟；当前完成 {done}/{total} 项。"])
    if total and done == total:
        lines.append("这一天的任务已经全部完成，可以再做一次不看资料的复述。")
    lines.extend(
        [
            "",
            "> 以上来自你的学习计划。需要调整时，可在「学习计划」里重新规划。",
        ]
    )
    return "\n".join(lines)


def _plan_answer(question: str, project_id: str) -> str | None:
    kind = _plan_intent(question)
    if not kind:
        return None
    plan = get_latest_plan(project_id)
    if not plan:
        return (
            "你还没有生成学习计划。请打开「学习计划」，点击「生成学习计划」，"
            "选择周期和开始日期后再来问我，我就能告诉你每天要学什么。"
        )
    days = plan.get("days") or []
    if not days:
        return "当前学习计划里还没有每日安排，请重新生成一次计划。"
    if kind == "overview":
        return _plan_overview_answer(plan)

    match = _PLAN_DAY_HINT.search(question)
    if match:
        number = _parse_day_number(match.group(1))
        target = next(
            (day for day in days if int(day.get("day_index") or 0) == number), None
        )
        label = f"第 {number} 天"
        if not target:
            return (
                f"当前计划只有 {len(days)} 天，没有第 {number} 天。"
                f"计划从 {_plan_date_label(days[0])} 到 {_plan_date_label(days[-1])}，"
                "你可以换一个天数，或者重新规划。"
            )
        return _plan_day_answer(target, label)

    offset = None
    if "后天" in question:
        offset = 2
    elif "明天" in question:
        offset = 1
    elif "今天" in question or "今日" in question:
        offset = 0

    if offset is not None:
        wanted = date.today() + timedelta(days=offset)
        label = {0: "今天", 1: "明天", 2: "后天"}[offset]
        target = next(
            (day for day in days if (day.get("date") or "") == wanted.isoformat()), None
        )
        if target:
            return _plan_day_answer(target, label)
        first_date = (days[0].get("date") or "")[:10]
        last_date = (days[-1].get("date") or "")[:10]
        if first_date and wanted.isoformat() < first_date:
            return (
                f"{label}（{wanted.year}年{wanted.month}月{wanted.day}日）还没到计划开始日。"
                f"这份计划从 {_plan_date_label(days[0])} 开始，第 1 天的安排是：\n\n"
                + _plan_day_answer(days[0], "第 1 天")
            )
        if last_date and wanted.isoformat() > last_date:
            return (
                f"这份计划在 {_plan_date_label(days[-1])} 已经结束，{label}不在当前计划范围内。"
                "你可以到「学习计划」里重新规划，生成下一阶段安排。"
            )

    today = date.today().isoformat()
    target = next((day for day in days if (day.get("date") or "") == today), None)
    if target:
        return _plan_day_answer(target, "今天")
    target = next(
        (
            day
            for day in days
            if any(not task.get("completed") for task in (day.get("tasks") or []))
        ),
        days[0],
    )
    return _plan_day_answer(target, "接下来")


def _quiz_search_query(question: str) -> str:
    """Use the quiz stem and knowledge point for retrieval when a long quiz
    explanation prompt is pasted into the chat box."""
    if "【题目】" not in question:
        return ""
    stem = re.search(r"【题目】([^\n]+)", question)
    point = re.search(r"【考查知识点】([^\n]+)", question)
    parts = [
        match.group(1).strip()
        for match in (stem, point)
        if match and match.group(1).strip()
    ]
    return " ".join(parts)


def answer_question(
    question: str,
    document_ids: list[str] | None = None,
    project_id: str | None = None,
) -> dict:
    question = (question or "").strip()
    if not question:
        raise ChatError("问题不能为空。")
    if len(question) > 3000:
        raise ChatError("问题太长了，请控制在 3000 字以内。")
    if not project_id:
        raise ChatError("缺少学习项目。")

    docs = get_documents_by_ids(document_ids, project_id)
    if not docs:
        raise ChatError("请先上传资料，再开始提问。")
    chunks = get_chunks([doc["id"] for doc in docs])
    if not chunks:
        raise ChatError("当前资料中还没有可用文本。")

    plan_answer = _plan_answer(question, project_id)
    if plan_answer is not None:
        return _save_exchange(question, plan_answer, [], "plan", project_id)

    history = _history_rows(project_id, 8)
    search_query = _quiz_search_query(question) or question
    previous_user = next(
        (item["content"] for item in reversed(history) if item["role"] == "user"), ""
    )
    if previous_user and (
        len(question) <= 18
        or any(word in question for word in ("继续", "展开", "详细", "为什么", "还有呢"))
    ):
        search_query = f"{previous_user} {question}"

    top_k = 8 if is_summary_question(question) else 6
    retrieved = select_context(chunks, search_query, top_k=top_k)
    citations = [
        _citation_from_chunk(index + 1, item.chunk, search_query)
        for index, item in enumerate(retrieved)
    ]

    mode = "local"
    if get_ai_config().configured:
        try:
            answer = _llm_answer(
                question,
                citations,
                document_count=len(docs),
                history=history,
            )
            mode = "llm"
        except Exception as exc:
            logger.exception("Chat model call failed: %s", exc)
            answer, used_citations = _local_answer(question, citations)
            citations = used_citations
            mode = "fallback"
    else:
        answer, citations = _local_answer(question, citations)

    return _save_exchange(question, answer.strip(), citations, mode, project_id)
