from __future__ import annotations

import json
import logging
import re
import uuid
from dataclasses import dataclass
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage

from .config import get_ai_config
from .db import database, now_iso
from .documents import get_chunks, get_documents_by_ids
from .llm import invoke_text
from .planner import (
    _build_outline_units,
    _is_bad_concept,
    _knowledge_points_from_chunks,
    _parse_json_object,
    _select_outline_units,
    _sentences,
    get_latest_plan,
)
from .retrieval import make_snippet, tokenize

logger = logging.getLogger(__name__)

MIN_QUESTIONS = 3
MAX_QUESTIONS = 20
DAY_MIN_QUESTIONS = 15
DAY_MAX_QUESTIONS = 30
# One model call cannot reliably emit 30 long-form questions, so daily quizzes
# are generated in batches and de-duplicated afterwards.
DAY_AI_BATCH = 10

DIFFICULTIES: dict[str, dict[str, str]] = {
    "basic": {
        "label": "基础",
        "guide": "考查定义、术语、基本功能与直接识记，答案应当能在资料中直接找到。",
    },
    "medium": {
        "label": "进阶",
        "guide": "考查理解、机制、流程、分类与概念之间的关系，需要用自己的话组织答案。",
    },
    "hard": {
        "label": "挑战",
        "guide": "考查综合运用、对比辨析、边界条件与易错点，需要跨段整合资料内容。",
    },
}

QUESTION_TYPES: dict[str, str] = {
    "short": "简答题",
    "single": "单选题",
    "mixed": "混合题型",
}

_OPTION_PREFIX = re.compile(r"^\s*(?:[A-Da-d]|[1-4１-４])[\s.、．:：)）]\s*")
_SENTENCE_SPLIT = re.compile(r"(?<=[。！？!?；;])\s*")
_GENERIC_EXPLANATION = re.compile(r"^理解「.+」在本日内容中的含义与作用。$")
_BAD_CONCEPT_START = re.compile(
    r"^(?:一个|一种|一些|这个|那个|我们|你们|可以|能够|通过|由于|因此|所以|"
    r"但是|如果|当|将|把|在|从|到|为|与|和|及|或|主要|基本|大体|一般|"
    r"首先|然后|接着|例如|比如|包括|分为|划分)"
)
_BAD_CONCEPT_END = re.compile(
    r"(?:按|可|的|了|是|为|在|从|到|与|和|及|或|等|中|上|下|内|外|时|后|前|成)$"
)


class QuizError(ValueError):
    pass


@dataclass
class QuizAnswer:
    question_id: str
    answer: str = ""


def _clip(value: Any, limit: int) -> str:
    text = " ".join(str(value or "").split())
    if len(text) > limit:
        return text[: limit - 1].rstrip() + "…"
    return text


def _clean_text(value: Any, limit: int) -> str:
    text = " ".join(str(value or "").split())
    text = text.strip("•●▪·-—–*#>「」『』\"';； \t")
    return _clip(text, limit)


def _string_list(value: Any, limit: int = 5, clip: int = 100) -> list[str]:
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list):
        return []
    result: list[str] = []
    for item in value:
        text = _clean_text(item, clip)
        if text and text not in result:
            result.append(text)
        if len(result) >= limit:
            break
    return result


def _normalise_difficulty(value: str | None) -> str:
    key = (value or "").strip().lower()
    if key in DIFFICULTIES:
        return key
    for name, meta in DIFFICULTIES.items():
        if meta["label"] == key:
            return name
    return "medium"


def _normalise_question_type(value: str | None) -> str:
    key = (value or "").strip().lower()
    if key in QUESTION_TYPES:
        return key
    for name, label in QUESTION_TYPES.items():
        if label == key:
            return name
    return "short"


def _question_key(text: str) -> str:
    return re.sub(r"\W+", "", (text or "").lower())[:60]


def _day_question_count(day: dict) -> int:
    """Choose 15–30 questions from the day's breadth and complexity.

    More knowledge points, longer explanations, more objectives/key points and
    heavier task load all push the quiz towards the upper bound.
    """
    points = [
        point for point in day.get("knowledge_points") or [] if point.get("concept")
    ]
    concept_count = len(points)
    explanation_chars = sum(
        len(str(point.get("explanation") or "")) for point in points
    )
    objectives = len(day.get("objectives") or [])
    key_points = len(day.get("key_points") or [])
    tasks = len(day.get("tasks") or [])

    target = (
        DAY_MIN_QUESTIONS
        + min(concept_count, 7)
        + min(explanation_chars // 160, 4)
        + (1 if objectives >= 4 else 0)
        + (1 if key_points >= 4 else 0)
        + (1 if tasks >= 4 else 0)
    )
    return max(DAY_MIN_QUESTIONS, min(target, DAY_MAX_QUESTIONS))


def _choice_first(questions: list[dict]) -> list[dict]:
    """Put every single-choice question before the short-answer ones."""
    return [
        item for item in questions if item.get("type") == "single"
    ] + [item for item in questions if item.get("type") != "single"]


_SHORT_TEMPLATES = (
    "请解释「{concept}」。",
    "简述「{concept}」的含义与主要作用。",
    "「{concept}」包含哪些关键要点？请简要说明。",
    "请用自己的话概括「{concept}」的核心内容。",
    "学习「{concept}」时，最需要理解的是什么？请说明。",
    "「{concept}」在本日内容中处于什么位置？请简要说明。",
    "「{concept}」对理解本日内容有什么帮助？请简要说明。",
    "如果向同学介绍「{concept}」，你会强调哪些要点？",
)

_SINGLE_TEMPLATES = (
    "下面哪一项最准确地描述了「{concept}」？",
    "关于「{concept}」，下列表述最准确的是？",
    "下列哪一项是对「{concept}」的正确描述？",
    "下列哪一项最符合「{concept}」的含义？",
    "对于「{concept}」，以下哪一项说法是正确的？",
    "下列选项中，哪一项最能概括「{concept}」？",
    "关于「{concept}」的理解，正确的是哪一项？",
    "下列哪一项准确概括了「{concept}」的核心内容？",
)


def _material_catalog(
    docs: list[dict], chunks: list[dict], max_units: int = 56
) -> tuple[list[dict], str]:
    units = _build_outline_units(docs, chunks, max_chunks=3, max_chars=1200)
    units = _select_outline_units(units, max_units)
    blocks: list[str] = []
    for unit in units:
        content = " ".join(
            chunk.get("content") or "" for chunk in unit.get("chunks") or []
        )
        content = " ".join(content.split())
        blocks.append(
            f"[{unit['id']}] 《{_clip(unit['document_title'], 40)}》"
            f"· {unit['location'] or '资料'}：{_clip(content, 480)}"
        )
    return units, "\n".join(blocks)


def _docs_overview(docs: list[dict]) -> str:
    return "\n".join(
        f"{index}. 《{_clip(doc['title'], 42)}》"
        f"（约 {doc.get('char_count', 0):,} 字，{doc.get('page_count', 0)} 页/张）"
        for index, doc in enumerate(docs, 1)
    )


def _unit_text(unit: dict) -> str:
    return " ".join(
        " ".join((chunk.get("content") or "").split())
        for chunk in unit.get("chunks") or []
    )


def _best_unit(text: str, units: list[dict]) -> dict | None:
    terms = {term for term in tokenize(text) if len(term) >= 2}
    if not terms:
        return None
    best: dict | None = None
    best_score = 0.0
    for unit in units:
        unit_terms = set(tokenize(_unit_text(unit)))
        if not unit_terms:
            continue
        overlap = len(terms & unit_terms)
        if overlap > best_score:
            best_score = overlap
            best = unit
    return best if best_score >= 2 else None


def _source_from_unit(unit: dict | None, question: str) -> dict:
    if not unit:
        return {
            "document_id": "",
            "document_title": "",
            "location": "",
            "source_snippet": "",
        }
    content = _unit_text(unit)
    return {
        "document_id": unit.get("document_id") or "",
        "document_title": unit.get("document_title") or "",
        "location": unit.get("location") or "",
        "source_snippet": make_snippet(content, question, 280),
    }


def _resolve_unit(raw: Any, units: list[dict]) -> dict | None:
    text = str(raw or "").strip()
    if not text:
        return None
    candidates = {text}
    stripped = text.lstrip("uU")
    if stripped:
        candidates.add(stripped)
        candidates.add(f"u{stripped}")
    for unit in units:
        if unit.get("id") in candidates:
            return unit
    return None


def _normalise_options(raw: Any) -> list[str]:
    if isinstance(raw, dict):
        raw = [raw[key] for key in sorted(raw)]
    if not isinstance(raw, list):
        return []
    options: list[str] = []
    for item in raw:
        text = _OPTION_PREFIX.sub("", _clean_text(item, 160))
        if text and text not in options:
            options.append(text)
    return options[:4]


def _resolve_answer_index(raw: Any, options: list[str], answer_text: str) -> int | None:
    value = raw
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        index = value
    elif isinstance(value, float) and value.is_integer():
        index = int(value)
    elif isinstance(value, str):
        text = value.strip()
        if text.isdigit():
            index = int(text)
        elif len(text) == 1 and text.upper() in {"A", "B", "C", "D"}:
            index = ord(text.upper()) - ord("A")
        else:
            index = None
    else:
        index = None
    if index is not None and 0 <= index < len(options):
        return index
    if answer_text:
        normalised = re.sub(r"\W+", "", answer_text.lower())
        for position, option in enumerate(options):
            if re.sub(r"\W+", "", option.lower()) == normalised:
                return position
    return None


def _normalise_question(
    raw: dict,
    units: list[dict],
    index: int,
) -> dict | None:
    if not isinstance(raw, dict):
        return None
    question = _clean_text(
        raw.get("question") or raw.get("title") or raw.get("stem"), 360
    )
    if len(question) < 6:
        return None

    raw_type = str(raw.get("type") or "").strip().lower()
    if raw_type in {"single", "choice", "选择题", "单选题"}:
        qtype = "single"
    elif raw_type in {"short", "简答题", "问答", "简答"}:
        qtype = "short"
    else:
        qtype = "single" if raw.get("options") else "short"

    answer = _clean_text(raw.get("answer") or raw.get("reference_answer"), 420)
    explanation = _clean_text(raw.get("explanation") or raw.get("analysis"), 320)
    key_points = _string_list(raw.get("key_points") or raw.get("points"), 5, 90)
    knowledge_point = _clean_text(
        raw.get("knowledge_point") or raw.get("concept") or raw.get("topic"), 36
    )

    options: list[str] = []
    answer_index: int | None = None
    if qtype == "single":
        options = _normalise_options(raw.get("options"))
        if len(options) < 3:
            return None
        answer_index = _resolve_answer_index(
            raw.get("answer_index", raw.get("correct_index")),
            options,
            answer,
        )
        if answer_index is None:
            return None
        if not answer:
            answer = options[answer_index]
    else:
        if not answer:
            return None

    unit = _resolve_unit(
        raw.get("source") or raw.get("source_id") or raw.get("unit"), units
    )
    if unit is None:
        unit = _best_unit(f"{question} {answer}", units)
    source = _source_from_unit(unit, question)

    item = {
        "id": f"q{index + 1}",
        "type": qtype,
        "question": question,
        "answer": answer,
        "explanation": explanation,
        "key_points": key_points,
        "knowledge_point": knowledge_point,
        **source,
    }
    if qtype == "single":
        item["options"] = options
        item["answer_index"] = answer_index
    return item


def _token_index(units: list[dict]) -> list[tuple[dict, set[str]]]:
    index: list[tuple[dict, set[str]]] = []
    for unit in units:
        terms = {term for term in tokenize(_unit_text(unit)) if len(term) >= 2}
        if terms:
            index.append((unit, terms))
    return index


def _best_matching_unit(
    text: str,
    index: list[tuple[dict, set[str]]],
    minimum: int = 2,
    concept: str = "",
) -> dict | None:
    terms = {term for term in tokenize(text) if len(term) >= 2}
    if not terms:
        return None
    # When we know the concept, the unit must actually contain it. Without this,
    # generic words such as "协议" or "数据" can attach a DNS concept to a
    # transport-layer slide and the quoted source will not support the answer.
    concept_terms = {term for term in tokenize(concept) if len(term) >= 2}
    concept_hits = max(1, (len(concept_terms) + 3) // 4) if concept_terms else 0
    # Latin abbreviations (URL, AIMD, RIP...) are the most distinctive part of a
    # concept. If the unit does not mention any of them it is talking about
    # something else, even when generic Chinese words overlap.
    latin_terms = {
        word for word in re.findall(r"[a-z][a-z0-9+#]*", (concept or "").lower())
        if len(word) >= 2
    }
    best: dict | None = None
    best_score = 0
    for unit, unit_terms in index:
        if concept_hits and len(concept_terms & unit_terms) < concept_hits:
            continue
        if latin_terms and not (latin_terms & unit_terms):
            continue
        score = len(terms & unit_terms)
        if score > best_score:
            best_score = score
            best = unit
    return best if best_score >= minimum else None


def _usable_concept(concept: str) -> bool:
    """Reject the sentence fragments that chunk extraction tends to produce."""
    text = (concept or "").strip()
    if not (2 <= len(text) <= 24):
        return False
    if re.search(r"\s", text):
        return False
    if _is_bad_concept(text):
        return False
    if _BAD_CONCEPT_START.search(text) or _BAD_CONCEPT_END.search(text):
        return False
    return bool(re.search(r"[一-鿿]", text))


def _entry(
    concept: str,
    reference: str,
    source: dict,
    key_points: list[str] | None = None,
) -> dict:
    return {
        "concept": concept,
        "reference": _clip(reference, 220),
        "key_points": key_points or _sentences(reference)[:3] or [_clip(reference, 80)],
        "document_id": source.get("document_id") or "",
        "document_title": source.get("document_title") or "",
        "location": source.get("location") or "",
        "source_snippet": source.get("source_snippet") or _clip(reference, 220),
    }


def _plan_concepts(
    project_id: str,
    doc_ids: set[str],
    index: list[tuple[dict, set[str]]],
    day_index: int | None = None,
) -> list[dict]:
    """Use the latest learning plan's knowledge points as the best local source.

    When ``day_index`` is given, only that day's knowledge points are used so a
    daily quiz stays anchored to what the learner is supposed to master today.
    """
    try:
        plan = get_latest_plan(project_id)
    except Exception as exc:  # pragma: no cover - defensive
        logger.warning("Failed to load plan for quiz concepts: %s", exc)
        return []
    if not plan or not index:
        return []

    plan_days = plan.get("days") or []
    if day_index is not None:
        plan_days = [
            day
            for day in plan_days
            if int(day.get("day_index") or 0) == int(day_index)
        ]

    day_buckets: list[list[dict]] = []
    seen: set[str] = set()
    for day in plan_days:
        # The plan records which documents each day was built from. Use that to
        # keep a filtered quiz from borrowing concepts taught in another file.
        ref_ids = {
            str(ref.get("document_id") or "")
            for ref in day.get("source_refs") or []
        }
        if ref_ids:
            day_doc_ids = ref_ids & doc_ids
            if not day_doc_ids:
                continue
            day_index = [
                (unit, terms)
                for unit, terms in index
                if unit.get("document_id") in day_doc_ids
            ]
        else:
            day_index = index
        if not day_index:
            continue

        bucket: list[dict] = []
        for point in day.get("knowledge_points") or []:
            concept = _clean_text(point.get("concept"), 28)
            if not concept or _is_bad_concept(concept):
                continue
            key = _question_key(concept)
            if not key or key in seen:
                continue
            explanation = _clean_text(point.get("explanation"), 220)
            unit = _best_matching_unit(
                f"{concept} {explanation}", day_index, concept=concept
            )
            if unit is None:
                continue
            source = _source_from_unit(unit, concept)
            if not source["source_snippet"]:
                continue
            point_location = _clean_text(point.get("location"), 60)
            if point_location:
                source["location"] = point_location
            if len(explanation) >= 18 and not _GENERIC_EXPLANATION.match(explanation):
                reference = explanation
            else:
                reference = source["source_snippet"]
            if len(reference) < 18:
                continue
            seen.add(key)
            bucket.append(_entry(concept, reference, source))
        if bucket:
            day_buckets.append(bucket)

    # Interleave days so the first questions are not all from chapter one.
    pool: list[dict] = []
    depth = max((len(bucket) for bucket in day_buckets), default=0)
    for position in range(depth):
        for bucket in day_buckets:
            if position < len(bucket):
                pool.append(bucket[position])
    return pool


def _graph_concepts(project_id: str, doc_ids: set[str]) -> list[dict]:
    """Fall back to knowledge-graph node names and summaries."""
    try:
        from .graph import get_graph_state
    except ImportError:  # pragma: no cover - graph module is optional
        return []
    try:
        graph = (get_graph_state(project_id) or {}).get("graph") or {}
    except Exception as exc:  # pragma: no cover - defensive
        logger.warning("Failed to load graph for quiz concepts: %s", exc)
        return []

    pool: list[dict] = []
    seen: set[str] = set()
    for node in graph.get("nodes") or []:
        concept = _clean_text(node.get("name"), 24)
        if not concept or _is_bad_concept(concept):
            continue
        key = _question_key(concept)
        if not key or key in seen:
            continue
        # Only cite nodes that were actually extracted from the selected
        # documents. Searching the index for the name alone can attach a
        # concept to an unrelated slide that merely mentions it in passing.
        sources = [
            item
            for item in node.get("sources") or []
            if item.get("document_id") in doc_ids
        ]
        if not sources:
            continue
        source = sources[0]
        summary = _clean_text(node.get("summary"), 220)
        snippet = _clean_text(
            source.get("snippet")
            or source.get("content")
            or source.get("source_snippet"),
            280,
        )
        source = {**source, "source_snippet": snippet}
        reference = summary if len(summary) >= 18 else snippet
        if len(reference) < 18:
            continue
        seen.add(key)
        pool.append(_entry(concept, reference, source))
    return pool


def _chunk_concepts(
    docs: list[dict], chunks: list[dict], per_doc: int = 6
) -> list[dict]:
    by_doc: dict[str, list[dict]] = {doc["id"]: [] for doc in docs}
    for chunk in chunks:
        by_doc.setdefault(chunk["document_id"], []).append(chunk)
    for group in by_doc.values():
        group.sort(key=lambda item: item["chunk_index"])

    pool: list[dict] = []
    seen: set[str] = set()
    for doc in docs:
        group = by_doc.get(doc["id"]) or []
        if not group:
            continue
        by_location: dict[str, dict] = {}
        for chunk in group:
            by_location.setdefault(chunk.get("location") or "", chunk)
        for point in _knowledge_points_from_chunks(group, limit=per_doc):
            concept = _clean_text(point.get("concept"), 30)
            if not _usable_concept(concept) or concept in seen:
                continue
            explanation = _clean_text(point.get("explanation"), 220)
            chunk = by_location.get(point.get("location") or "") or group[0]
            snippet = make_snippet(chunk.get("content") or "", concept, 280)
            if _GENERIC_EXPLANATION.match(explanation) or len(explanation) < 18:
                reference = snippet
            else:
                reference = explanation
            if len(reference) < 18:
                continue
            seen.add(concept)
            pool.append(
                _entry(
                    concept,
                    reference,
                    {
                        "document_id": doc["id"],
                        "document_title": doc["title"],
                        "location": chunk.get("location") or "",
                        "source_snippet": snippet,
                    },
                )
            )
    return pool


def _local_concept_pool(
    project_id: str,
    docs: list[dict],
    chunks: list[dict],
    per_doc: int = 6,
    day_index: int | None = None,
) -> list[dict]:
    """Collect concepts in quality order: plan points, graph nodes, raw chunks."""
    units = _build_outline_units(docs, chunks, max_chunks=3, max_chars=1200)
    index = _token_index(units)
    doc_ids = {doc["id"] for doc in docs}

    pool: list[dict] = []
    seen: set[str] = set()
    groups = [
        _plan_concepts(project_id, doc_ids, index, day_index=day_index),
        _chunk_concepts(docs, chunks, per_doc),
    ]
    # Graph nodes are project-wide; for a single day they could pull in
    # concepts taught on another day, so day quizzes rely on plan points and
    # the day's own chunks only.
    if day_index is None:
        groups.insert(1, _graph_concepts(project_id, doc_ids))
    for group in groups:
        for item in group:
            key = _question_key(item["concept"])
            if not key or key in seen:
                continue
            seen.add(key)
            pool.append(item)
    return pool


def _local_question_from_concept(
    concept: dict,
    pool: list[dict],
    position: int,
    question_type: str,
    angle: int = 0,
) -> dict | None:
    if question_type == "single":
        candidates = [
            item
            for item in pool
            if item["concept"] != concept["concept"]
            and 20 <= len(item["reference"]) <= 140
        ]
        if len(candidates) < 2:
            return None
        options: list[str] = []
        seen_options: set[str] = set()
        for item in [concept, *candidates[:3]]:
            text = _clip(item["reference"], 120)
            signature = re.sub(r"\W+", "", text.lower())
            if not signature or signature in seen_options:
                continue
            seen_options.add(signature)
            options.append(text)
        # Three options are enough when the day only offers three concepts;
        # four is preferred whenever another concept is available.
        if len(options) < 3:
            return None
        rotate = position % len(options)
        options = options[rotate:] + options[:rotate]
        answer_index = (len(options) - rotate) % len(options)
        stem = _SINGLE_TEMPLATES[angle % len(_SINGLE_TEMPLATES)]
        return {
            "id": "",
            "type": "single",
            "question": stem.format(concept=concept["concept"]),
            "options": options,
            "answer_index": answer_index,
            "answer": options[answer_index],
            "explanation": f"其余选项描述的是其他知识点。{_clip(concept['source_snippet'], 120)}",
            "key_points": concept["key_points"],
            "knowledge_point": concept["concept"],
            "document_id": concept["document_id"],
            "document_title": concept["document_title"],
            "location": concept["location"],
            "source_snippet": concept["source_snippet"],
        }

    concept_name = concept["concept"]
    if angle == 0 and "区别" in concept_name:
        question = f"请说明{concept_name}。"
    else:
        template = _SHORT_TEMPLATES[angle % len(_SHORT_TEMPLATES)]
        question = template.format(concept=concept_name)
    return {
        "id": "",
        "type": "short",
        "question": question,
        "answer": concept["reference"],
        "explanation": "回答应覆盖概念的含义、作用以及与相邻知识点的区别或联系。",
        "key_points": concept["key_points"],
        "knowledge_point": concept["concept"],
        "document_id": concept["document_id"],
        "document_title": concept["document_title"],
        "location": concept["location"],
        "source_snippet": concept["source_snippet"],
    }


def _build_local_questions(
    project_id: str,
    docs: list[dict],
    chunks: list[dict],
    count: int,
    question_type: str,
    existing: list[dict] | None = None,
    day_index: int | None = None,
    variants: bool = False,
) -> list[dict]:
    pool = _local_concept_pool(
        project_id,
        docs,
        chunks,
        per_doc=12 if day_index is not None else 6,
        day_index=day_index,
    )
    if not pool:
        return []

    questions = list(existing or [])
    seen = {_question_key(item["question"]) for item in questions}
    used_concepts = {
        str(item.get("knowledge_point") or "").strip()
        for item in questions
        if str(item.get("knowledge_point") or "").strip()
    }

    # Daily quizzes need 15–30 items, but a day may only offer a handful of
    # concepts. Revisit each concept with different wording after every concept
    # has been used once so the paper still reaches the required length.
    angles = range(len(_SHORT_TEMPLATES)) if variants else range(1)
    for angle in angles:
        if len(questions) >= count:
            break
        for concept in pool:
            if len(questions) >= count:
                break
            if angle == 0 and concept["concept"] in used_concepts:
                continue
            if question_type == "mixed":
                wanted = "single" if len(questions) % 2 == 1 else "short"
            else:
                wanted = question_type
            item = _local_question_from_concept(
                concept, pool, len(questions), wanted, angle=angle
            )
            if item is None and wanted == "single":
                item = _local_question_from_concept(
                    concept, pool, len(questions), "short", angle=angle
                )
            if item is None:
                continue
            key = _question_key(item["question"])
            if not key or key in seen:
                continue
            seen.add(key)
            used_concepts.add(concept["concept"])
            questions.append(item)

    for index, item in enumerate(questions):
        item["id"] = f"q{index + 1}"
    return questions[:count]


def _ai_questions(
    *,
    docs: list[dict],
    units: list[dict],
    catalog: str,
    count: int,
    difficulty: str,
    question_type: str,
    focus: dict | None = None,
    existing: list[dict] | None = None,
) -> tuple[list[dict], dict]:
    config = get_ai_config()
    if not config.configured:
        return [], {}

    type_guide = {
        "short": f"全部 {count} 道都是简答题。",
        "single": f"全部 {count} 道都是四选一单选题。",
        "mixed": (
            f"共 {count} 道，简答题与单选题各占大约一半；"
            "单选题必须是四选一。"
        ),
    }[question_type]

    focus_block = ""
    if focus:
        concepts = [
            _clip(point.get("concept"), 26)
            for point in focus.get("knowledge_points") or []
            if point.get("concept")
        ]
        objectives = [
            _clip(item, 80) for item in focus.get("objectives") or [] if item
        ]
        focus_lines = [f"当天主题：{_clip(focus.get('title'), 60)}"]
        if concepts:
            focus_lines.append(f"今天要掌握的知识点：{'、'.join(concepts[:6])}")
        if objectives:
            focus_lines.append(f"当天学习目标：{'；'.join(objectives[:4])}")
        focus_block = "\n【当天学习目标】\n" + "\n".join(focus_lines) + "\n"

    existing_block = ""
    if existing:
        stems = [
            f"{index}. {_clip(item.get('question'), 80)}"
            for index, item in enumerate(existing[-30:], 1)
        ]
        existing_block = (
            "\n【已经出过的题目，不要重复】\n" + "\n".join(stems) + "\n"
        )

    system = (
        "你是一位严谨的中文命题老师，擅长把课程资料变成能检验理解程度的测试题。"
        "你只依据用户提供的资料出题，不编造资料之外的知识。"
        "必须只输出合法 JSON，不要输出 Markdown 代码围栏、解释或前后缀。"
    )
    human = f"""
请根据下面的资料，出一套 {count} 道题的随堂自测。

【资料概况】
{_docs_overview(docs)}
{focus_block}{existing_block}
【可用资料条目】（每个条目都有编号，出题时必须引用）
{catalog}

【出题要求】
1. 题量：恰好 {count} 道。题型：{type_guide}
2. 难度：{DIFFICULTIES[difficulty]['label']}。{DIFFICULTIES[difficulty]['guide']}
3. 题目必须围绕上面的当天学习目标出题，覆盖当天要掌握的知识点，不要考查其它天的内容。
4. 尽量覆盖不同的资料与章节，不要所有题都来自同一页。
5. 优先考查核心概念、工作机制、分类对比、易错点与前后联系；不要出只靠背诵年份、数字、标题的题。
6. 每道题的答案必须能从【可用资料条目】中找到依据。不要问资料中没有的内容。
7. 简答题：answer 写标准答案（60–180 字），key_points 写 2–5 个采分点（每个 6–30 字），用于后续阅卷。
8. 单选题：必须给 4 个选项，有且只有一个正确；answer_index 从 0 开始；干扰项要合理但明确错误；不要出现“以上都对/以上都不对”；选项之间不要互相包含。
9. knowledge_point 用 4–18 字概括该题考查的知识点。
10. source 填资料条目的编号（如 "u12"），表示题目依据的条目。
11. 题目之间不要重复，也不要与【已经出过的题目】重复；题干要完整、无歧义，不直接泄露答案。
12. 题干用正式测验的口吻直接问知识点本身，不要出现“根据资料”“资料中提到”“在资料中的作用”“与其他概念的联系”“结合资料”等说法。

【输出 JSON】
{{
  "title": "这套题的标题（不超过 30 字）",
  "overview": "这套题覆盖的内容与考查重点（不超过 100 字）",
  "questions": [
    {{
      "type": "short",
      "question": "题干",
      "answer": "标准答案",
      "key_points": ["采分点 1", "采分点 2"],
      "explanation": "简要解析（可选）",
      "knowledge_point": "知识点名称",
      "source": "u12"
    }},
    {{
      "type": "single",
      "question": "题干",
      "options": ["选项 A", "选项 B", "选项 C", "选项 D"],
      "answer_index": 1,
      "answer": "正确选项的文字",
      "explanation": "简要解析",
      "knowledge_point": "知识点名称",
      "source": "u7"
    }}
  ]
}}
questions 必须恰好 {count} 项。
""".strip()

    try:
        text = invoke_text(
            [SystemMessage(content=system), HumanMessage(content=human)], config
        )
        data = _parse_json_object(text)
    except Exception as exc:
        logger.warning("AI quiz generation failed: %s", exc)
        return [], {}

    raw_questions = data.get("questions")
    if not isinstance(raw_questions, list):
        return [], {}

    questions: list[dict] = []
    seen: set[str] = set()
    for raw in raw_questions:
        item = _normalise_question(raw, units, len(questions))
        if item is None:
            continue
        key = _question_key(item["question"])
        if key in seen:
            continue
        seen.add(key)
        questions.append(item)
        if len(questions) >= count:
            break

    meta = {
        "title": _clean_text(data.get("title"), 40),
        "overview": _clean_text(data.get("overview"), 160),
    }
    return questions, meta


def _ai_day_questions(
    *,
    docs: list[dict],
    units: list[dict],
    catalog: str,
    day: dict,
    target: int,
    difficulty: str,
    question_type: str,
) -> tuple[list[dict], dict]:
    """Generate a long daily paper in several model calls."""
    questions: list[dict] = []
    meta: dict = {}
    seen: set[str] = set()

    for _ in range(6):
        need = target - len(questions)
        if need <= 0:
            break
        batch, batch_meta = _ai_questions(
            docs=docs,
            units=units,
            catalog=catalog,
            count=min(DAY_AI_BATCH, need),
            difficulty=difficulty,
            question_type=question_type,
            focus=day,
            existing=questions,
        )
        if batch_meta and not meta:
            meta = batch_meta
        if not batch:
            break

        added = 0
        for item in batch:
            key = _question_key(item["question"])
            if not key or key in seen:
                continue
            seen.add(key)
            questions.append(item)
            added += 1
            if len(questions) >= target:
                break
        if added == 0:
            break

    return questions, meta


def _quiz_title(docs: list[dict], difficulty: str) -> str:
    label = DIFFICULTIES[difficulty]["label"]
    if len(docs) == 1:
        return f"《{_clip(docs[0]['title'], 24)}》{label}自测"
    return f"{len(docs)} 份资料的{label}自测"


def _local_overview(docs: list[dict], count: int, difficulty: str, qtype: str) -> str:
    return (
        f"从 {len(docs)} 份资料中抽取核心知识点，共 {count} 道"
        f"{QUESTION_TYPES[qtype]}，难度为{DIFFICULTIES[difficulty]['label']}。"
        "建议先独立作答，再对照原文复盘。"
    )


def _save_quiz(quiz: dict, project_id: str) -> dict:
    quiz_id = uuid.uuid4().hex
    created_at = now_iso()
    quiz["id"] = quiz_id
    quiz["project_id"] = project_id
    quiz["created_at"] = created_at
    with database() as conn:
        conn.execute(
            """
            INSERT INTO quizzes (
                id, project_id, plan_id, day_index, title, difficulty,
                question_count, question_type, generated_by, source_doc_ids,
                quiz_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                quiz_id,
                project_id,
                quiz.get("plan_id"),
                quiz.get("day_index"),
                quiz["title"],
                quiz["difficulty"],
                quiz["question_count"],
                quiz["question_type"],
                quiz["generated_by"],
                json.dumps(quiz["source_doc_ids"], ensure_ascii=False),
                json.dumps(quiz, ensure_ascii=False),
                created_at,
            ),
        )
        conn.execute(
            "UPDATE projects SET updated_at = ? WHERE id = ?",
            (created_at, project_id),
        )
    return quiz


def generate_quiz(
    *,
    project_id: str,
    document_ids: list[str] | None = None,
    count: int = 5,
    difficulty: str = "medium",
    question_type: str = "short",
    day_index: int | None = None,
    regenerate: bool = False,
) -> dict:
    if day_index is not None:
        return generate_day_quiz(
            project_id=project_id,
            day_index=day_index,
            count=count,
            difficulty=difficulty,
            question_type=question_type,
            regenerate=regenerate,
        )
    if count < MIN_QUESTIONS or count > MAX_QUESTIONS:
        raise QuizError(f"题目数量需在 {MIN_QUESTIONS} 到 {MAX_QUESTIONS} 道之间。")
    difficulty = _normalise_difficulty(difficulty)
    question_type = _normalise_question_type(question_type)

    docs = get_documents_by_ids(document_ids, project_id)
    if not docs:
        raise QuizError("请先选择至少一份资料，再生成自测题。")
    docs = sorted(docs, key=lambda item: (item["created_at"], item["id"]))
    chunks = get_chunks([doc["id"] for doc in docs])
    if not chunks:
        raise QuizError("所选资料中还没有可用的文本，无法出题。")

    units, catalog = _material_catalog(docs, chunks)
    questions: list[dict] = []
    meta: dict = {}
    if catalog:
        questions, meta = _ai_questions(
            docs=docs,
            units=units,
            catalog=catalog,
            count=count,
            difficulty=difficulty,
            question_type=question_type,
        )

    generated_by = "llm" if questions else "local"
    note = ""
    if len(questions) < count:
        before = len(questions)
        questions = _build_local_questions(
            project_id, docs, chunks, count, question_type, existing=questions
        )
        if before and len(questions) > before:
            note = "部分题目由本地规则补充生成。"

    if not questions:
        raise QuizError(
            "没能从所选资料中提取到足够的出题素材，请换一份资料或重新生成。"
        )

    questions = _choice_first(questions)

    for index, item in enumerate(questions):
        item["id"] = f"q{index + 1}"

    title = meta.get("title") or _quiz_title(docs, difficulty)
    if len(title) < 4:
        title = _quiz_title(docs, difficulty)
    overview = meta.get("overview") or _local_overview(
        docs, len(questions), difficulty, question_type
    )

    quiz = {
        "title": title,
        "overview": overview,
        "difficulty": difficulty,
        "question_type": question_type,
        "question_count": len(questions),
        "requested_count": count,
        "generated_by": generated_by,
        "note": note,
        "source_doc_ids": [doc["id"] for doc in docs],
        "questions": questions,
        "version": 1,
    }
    return _save_quiz(quiz, project_id)


def _day_sources(
    project_id: str, plan: dict, day: dict
) -> tuple[list[dict], list[dict]]:
    """Restrict a day's quiz material to the sources the plan assigned to it.

    Plan days record the pages/slides they were built from, but only the first
    few refs are kept. We expand the matched chunks by index range so a day
    that covers several slides does not lose the ones beyond the ref list.
    """
    refs = day.get("source_refs") or []
    doc_ids: list[str] = []
    locations: set[str] = set()
    for ref in refs:
        doc_id = str(ref.get("document_id") or "")
        if doc_id and doc_id not in doc_ids:
            doc_ids.append(doc_id)
        location = str(ref.get("location") or "").strip()
        if location:
            locations.add(location)
    for point in day.get("knowledge_points") or []:
        location = str(point.get("location") or "").strip()
        if location:
            locations.add(location)

    if not doc_ids:
        doc_ids = [str(item) for item in plan.get("source_doc_ids") or [] if item]
    docs = get_documents_by_ids(doc_ids, project_id)
    if not docs:
        docs = get_documents_by_ids(
            list(plan.get("source_doc_ids") or []), project_id
        )
    if not docs:
        return [], []

    chunks = get_chunks([doc["id"] for doc in docs])
    if not chunks:
        return docs, []

    matched = [
        chunk
        for chunk in chunks
        if (chunk.get("location") or "").strip() in locations
    ]
    if matched:
        ranges: dict[str, list[int]] = {}
        for chunk in matched:
            doc_id = chunk["document_id"]
            index = int(chunk.get("chunk_index") or 0)
            if doc_id not in ranges:
                ranges[doc_id] = [index, index]
            else:
                ranges[doc_id][0] = min(ranges[doc_id][0], index)
                ranges[doc_id][1] = max(ranges[doc_id][1], index)
        day_chunks = [
            chunk
            for chunk in chunks
            if chunk["document_id"] in ranges
            and ranges[chunk["document_id"]][0]
            <= int(chunk.get("chunk_index") or 0)
            <= ranges[chunk["document_id"]][1]
        ]
        if day_chunks:
            return docs, day_chunks

    concepts = [
        str(point.get("concept") or "").strip()
        for point in day.get("knowledge_points") or []
    ]
    concepts = [item for item in concepts if len(item) >= 2]
    if concepts:
        related = [
            chunk
            for chunk in chunks
            if any(concept in (chunk.get("content") or "") for concept in concepts)
        ]
        if related:
            return docs, related
    return docs, chunks


def _usable_day_quiz(quiz: dict | None) -> bool:
    """Skip day quizzes made before the 15–30 question rule."""
    if not quiz:
        return False
    count = int(quiz.get("question_count") or len(quiz.get("questions") or []))
    return count >= DAY_MIN_QUESTIONS


def _get_day_quiz(
    project_id: str, plan_id: str | None, day_index: int
) -> dict | None:
    with database() as conn:
        rows = conn.execute(
            "SELECT quiz_json FROM quizzes "
            "WHERE project_id = ? AND plan_id = ? AND day_index = ? "
            "ORDER BY created_at DESC, rowid DESC LIMIT 8",
            (project_id, plan_id, day_index),
        ).fetchall()
    for row in rows:
        quiz = _row_quiz(row)
        if _usable_day_quiz(quiz):
            return quiz
    return None


def generate_day_quiz(
    *,
    project_id: str,
    day_index: int,
    count: int = 5,
    difficulty: str = "medium",
    question_type: str = "mixed",
    regenerate: bool = False,
) -> dict:
    """Build one quiz from a single day of the learning plan."""
    plan = get_latest_plan(project_id)
    if not plan:
        raise QuizError("请先生成学习计划，再按每天的学习目标自测。")
    days = plan.get("days") or []
    day = next(
        (
            item
            for item in days
            if int(item.get("day_index") or 0) == int(day_index)
        ),
        None,
    )
    if day is None:
        raise QuizError("没有找到这一天的学习安排。")

    if not regenerate:
        existing = _get_day_quiz(project_id, plan.get("id"), day_index)
        if existing:
            return existing

    difficulty = _normalise_difficulty(difficulty)
    question_type = _normalise_question_type(question_type)
    # The requested count only acts as a hint; a day's quiz is always sized by
    # how much that day actually covers (15–30 questions).
    count = _day_question_count(day)

    docs, chunks = _day_sources(project_id, plan, day)
    if not docs:
        raise QuizError("这一天的资料已不在资料库中，请重新生成学习计划。")
    if not chunks:
        raise QuizError("这一天的资料还没有可用的文本，暂时无法出题。")

    units, catalog = _material_catalog(docs, chunks)
    questions: list[dict] = []
    if catalog:
        questions, _ = _ai_day_questions(
            docs=docs,
            units=units,
            catalog=catalog,
            day=day,
            target=count,
            difficulty=difficulty,
            question_type=question_type,
        )

    generated_by = "llm" if questions else "local"
    note = ""
    if len(questions) < count:
        before = len(questions)
        questions = _build_local_questions(
            project_id,
            docs,
            chunks,
            count,
            question_type,
            existing=questions,
            day_index=day_index,
            variants=True,
        )
        if before and len(questions) > before:
            note = "部分题目由本地规则补充生成。"

    if not questions:
        raise QuizError(
            "没能从这一天的资料中提取到足够的出题素材，请换一天或重新规划。"
        )

    questions = _choice_first(questions)

    for index, item in enumerate(questions):
        item["id"] = f"q{index + 1}"

    day_title = _clean_text(day.get("title"), 40)
    title = (
        f"第 {day_index} 天自测 · {day_title}"
        if day_title
        else f"第 {day_index} 天自测"
    )
    objectives = _string_list(day.get("objectives"), 3, 90)
    # Batching means the model's overview only describes the first batch and
    # would misstate the total, so the day overview is always built locally.
    overview = (
        f"围绕「{day_title or f'第 {day_index} 天学习目标'}」的每日自测，"
        f"共 {len(questions)} 道{QUESTION_TYPES[question_type]}，"
        "选择题在前、简答题在后。"
        + (f"重点检验：{'；'.join(objectives[:2])}。" if objectives else "")
    )

    quiz = {
        "title": title,
        "overview": _clip(overview, 220),
        "difficulty": difficulty,
        "question_type": question_type,
        "question_count": len(questions),
        "requested_count": count,
        "generated_by": generated_by,
        "note": note,
        "source_doc_ids": [doc["id"] for doc in docs],
        "plan_id": plan.get("id"),
        "day_index": day_index,
        "day_title": day_title,
        "questions": questions,
        "version": 2,
    }
    return _save_quiz(quiz, project_id)


def _row_quiz(row) -> dict | None:
    try:
        quiz = json.loads(row["quiz_json"])
    except (json.JSONDecodeError, TypeError):
        return None
    return quiz if isinstance(quiz, dict) else None


def get_quiz(quiz_id: str) -> dict | None:
    with database() as conn:
        row = conn.execute(
            "SELECT quiz_json FROM quizzes WHERE id = ?", (quiz_id,)
        ).fetchone()
    return _row_quiz(row) if row else None


def get_latest_quiz(project_id: str) -> dict | None:
    with database() as conn:
        row = conn.execute(
            "SELECT quiz_json FROM quizzes WHERE project_id = ? "
            "ORDER BY created_at DESC, rowid DESC LIMIT 1",
            (project_id,),
        ).fetchone()
    return _row_quiz(row) if row else None


def _attempt_dict(row) -> dict | None:
    try:
        result = json.loads(row["result_json"])
    except (json.JSONDecodeError, TypeError):
        return None
    if not isinstance(result, dict):
        return None
    return result


def get_attempt(attempt_id: str) -> dict | None:
    with database() as conn:
        row = conn.execute(
            "SELECT result_json FROM quiz_attempts WHERE id = ?", (attempt_id,)
        ).fetchone()
    return _attempt_dict(row) if row else None


def get_latest_attempt(quiz_id: str) -> dict | None:
    with database() as conn:
        row = conn.execute(
            "SELECT result_json FROM quiz_attempts WHERE quiz_id = ? "
            "ORDER BY created_at DESC, rowid DESC LIMIT 1",
            (quiz_id,),
        ).fetchone()
    return _attempt_dict(row) if row else None


def list_attempts(project_id: str, limit: int = 8) -> list[dict]:
    with database() as conn:
        rows = conn.execute(
            """
            SELECT a.id, a.quiz_id, a.score, a.max_score, a.correct_count,
                   a.total_count, a.created_at, q.title, q.difficulty,
                   q.question_type
              FROM quiz_attempts a
              JOIN quizzes q ON q.id = a.quiz_id
             WHERE a.project_id = ?
             ORDER BY a.created_at DESC, a.rowid DESC
             LIMIT ?
            """,
            (project_id, limit),
        ).fetchall()
    return [dict(row) for row in rows]


def _quiz_attempt_stats(
    project_id: str, quiz_ids: list[str]
) -> dict[str, dict]:
    if not quiz_ids:
        return {}
    placeholders = ",".join("?" for _ in quiz_ids)
    with database() as conn:
        rows = conn.execute(
            f"""
            SELECT quiz_id, COUNT(*) AS attempt_count, MAX(score) AS best_score,
                   MAX(created_at) AS last_attempt_at
              FROM quiz_attempts
             WHERE project_id = ? AND quiz_id IN ({placeholders})
             GROUP BY quiz_id
            """,
            (project_id, *quiz_ids),
        ).fetchall()
    return {row["quiz_id"]: dict(row) for row in rows}


def _quiz_summary(quiz: dict) -> dict:
    return {
        "id": quiz["id"],
        "title": quiz.get("title") or "",
        "question_count": quiz.get("question_count")
        or len(quiz.get("questions") or []),
        "difficulty": quiz.get("difficulty") or "medium",
        "question_type": quiz.get("question_type") or "short",
        "generated_by": quiz.get("generated_by") or "local",
        "created_at": quiz.get("created_at") or "",
        "day_index": quiz.get("day_index"),
    }


def list_quiz_attempts(quiz_id: str) -> list[dict]:
    with database() as conn:
        rows = conn.execute(
            """
            SELECT id, quiz_id, score, max_score, correct_count, total_count,
                   created_at
              FROM quiz_attempts
             WHERE quiz_id = ?
             ORDER BY created_at DESC, rowid DESC
            """,
            (quiz_id,),
        ).fetchall()
    return [dict(row) for row in rows]


def get_quiz_overview(project_id: str) -> dict:
    """One entry per learning-plan day, with the best score so far."""
    plan = get_latest_plan(project_id)
    if not plan:
        return {
            "plan": None,
            "days": [],
            "history": list_attempts(project_id),
        }

    quizzes: dict[int, dict] = {}
    with database() as conn:
        rows = conn.execute(
            "SELECT id, day_index, quiz_json FROM quizzes "
            "WHERE project_id = ? AND plan_id = ? "
            "ORDER BY created_at DESC, rowid DESC",
            (project_id, plan.get("id")),
        ).fetchall()
    for row in rows:
        day_index = row["day_index"]
        if day_index is None:
            continue
        key = int(day_index)
        if key in quizzes:
            continue
        quiz = _row_quiz(row)
        if _usable_day_quiz(quiz):
            quizzes[key] = quiz

    stats = _quiz_attempt_stats(
        project_id, [quiz["id"] for quiz in quizzes.values()]
    )

    days: list[dict] = []
    for day in plan.get("days") or []:
        day_index = int(day.get("day_index") or 0)
        quiz = quizzes.get(day_index)
        stat = stats.get(quiz["id"]) if quiz else None
        concepts = [
            _clean_text(point.get("concept"), 24)
            for point in day.get("knowledge_points") or []
            if point.get("concept")
        ]
        best_score = stat.get("best_score") if stat else None
        days.append(
            {
                "day_index": day_index,
                "date": day.get("date") or "",
                "weekday": day.get("weekday") or "",
                "title": day.get("title") or "",
                "summary": _clip(day.get("summary"), 160),
                "concepts": concepts[:5],
                "quiz": _quiz_summary(quiz) if quiz else None,
                "attempt_count": int(stat.get("attempt_count") or 0) if stat else 0,
                "best_score": int(best_score) if best_score is not None else None,
                "last_attempt_at": stat.get("last_attempt_at") if stat else None,
            }
        )

    return {
        "plan": {
            "id": plan.get("id"),
            "title": plan.get("title") or "",
            "start_date": plan.get("start_date") or "",
            "days_count": plan.get("days_count") or len(days),
        },
        "days": days,
        "history": list_attempts(project_id),
    }


def get_day_quiz_state(project_id: str, day_index: int) -> dict:
    plan = get_latest_plan(project_id)
    if not plan:
        return {"quiz": None, "attempt": None, "attempts": []}
    quiz = _get_day_quiz(project_id, plan.get("id"), day_index)
    if not quiz:
        return {"quiz": None, "attempt": None, "attempts": []}

    attempts = list_quiz_attempts(quiz["id"])
    best_attempt = None
    if attempts:
        best = max(
            attempts,
            key=lambda item: (int(item.get("score") or 0), item.get("created_at") or ""),
        )
        best_attempt = get_attempt(best["id"])
    return {"quiz": quiz, "attempt": best_attempt, "attempts": attempts}


def get_quiz_state(project_id: str) -> dict:
    """Backward-compatible alias for the day-based overview."""
    return get_quiz_overview(project_id)


def get_attempt_bundle(attempt_id: str, project_id: str) -> dict | None:
    with database() as conn:
        row = conn.execute(
            "SELECT quiz_id, result_json FROM quiz_attempts "
            "WHERE id = ? AND project_id = ?",
            (attempt_id, project_id),
        ).fetchone()
    if not row:
        return None
    attempt = _attempt_dict(row)
    quiz = get_quiz(row["quiz_id"])
    if not quiz or not attempt:
        return None
    return {"quiz": quiz, "attempt": attempt}


def _choice_index(value: str, options: list[str]) -> int | None:
    text = (value or "").strip()
    if not text:
        return None
    if text.isdigit():
        index = int(text)
        return index if 0 <= index < len(options) else None
    if len(text) == 1 and text.upper() in {"A", "B", "C", "D"}:
        index = ord(text.upper()) - ord("A")
        return index if 0 <= index < len(options) else None
    normalised = re.sub(r"\W+", "", text.lower())
    for position, option in enumerate(options):
        if re.sub(r"\W+", "", option.lower()) == normalised:
            return position
    return None


def _verdict_for(score: int, blank: bool = False) -> str:
    if blank:
        return "未作答"
    if score >= 8:
        return "准确"
    if score >= 5:
        return "部分正确"
    return "不准确"


def _grade_single(question: dict, answer: str) -> dict:
    options = question.get("options") or []
    index = _choice_index(answer, options)
    correct_index = int(question.get("answer_index") or 0)
    blank = index is None
    score = 0 if blank else (10 if index == correct_index else 0)
    if blank:
        feedback = "本题未作答。"
    elif index == correct_index:
        feedback = f"回答正确。标准答案是 {chr(65 + correct_index)}。"
    else:
        feedback = (
            f"你选择了 {chr(65 + index)}，正确答案是 {chr(65 + correct_index)}。"
            f"{question.get('explanation') or ''}"
        )
    return {
        "question_id": question["id"],
        "score": score,
        "max_score": 10,
        "verdict": _verdict_for(score, blank),
        "user_answer": answer or "",
        "feedback": _clip(feedback, 260),
        "missing_points": [] if score >= 8 else [question.get("answer") or ""],
        "matched_points": [] if score < 8 else [question.get("answer") or ""],
    }


def _phrase_coverage(phrase: str, answer_norm: str) -> float:
    terms = [term for term in tokenize(phrase) if len(term) >= 2]
    if not terms:
        return 0.0
    hits = sum(1 for term in terms if term in answer_norm)
    return hits / len(terms)


def _local_grade(question: dict, answer: str) -> dict:
    text = (answer or "").strip()
    if not text:
        return {
            "question_id": question["id"],
            "score": 0,
            "max_score": 10,
            "verdict": "未作答",
            "user_answer": "",
            "feedback": "本题未作答。可以先写下你记得的关键概念，再对照原文。",
            "missing_points": [question.get("answer") or ""],
            "matched_points": [],
        }

    answer_norm = re.sub(r"\W+", "", text.lower())
    points = [
        point for point in (question.get("key_points") or []) if point
    ] or [_clip(question.get("answer") or "", 90)]
    covered: list[str] = []
    missing: list[str] = []
    for point in points[:5]:
        if _phrase_coverage(point, answer_norm) >= 0.5:
            covered.append(point)
        else:
            missing.append(point)

    reference = question.get("answer") or ""
    reference_coverage = _phrase_coverage(reference, answer_norm)
    point_coverage = len(covered) / max(1, len(points))
    coverage = max(reference_coverage * 0.6, point_coverage * 0.8)
    if len(answer_norm) < 8:
        coverage *= 0.35
    elif len(answer_norm) < 18:
        coverage *= 0.7
    elif len(answer_norm) >= 40 and coverage > 0.6:
        coverage = min(1.0, coverage + 0.1)

    score = int(round(max(0.0, min(1.0, coverage)) * 10))
    if score >= 8 and not covered:
        score = 7
    verdict = _verdict_for(score)
    if covered:
        feedback = f"本地评分：覆盖了「{'、'.join(covered[:2])}」。"
    else:
        feedback = "本地评分：回答与参考要点的重合较少。"
    if missing:
        feedback += f"建议补充：{'、'.join(_clip(item, 24) for item in missing[:2])}。"
    return {
        "question_id": question["id"],
        "score": score,
        "max_score": 10,
        "verdict": verdict,
        "user_answer": text,
        "feedback": _clip(feedback, 260),
        "missing_points": missing[:3],
        "matched_points": covered[:3],
    }


def _ai_grade(
    questions: list[dict], answers: dict[str, str]
) -> tuple[dict[str, dict], str]:
    config = get_ai_config()
    if not config.configured:
        return {}, ""

    blocks: list[str] = []
    for question in questions:
        user_answer = (answers.get(question["id"]) or "").strip()
        points = "；".join(question.get("key_points") or []) or "（无）"
        blocks.append(
            f"""题号：{question['id']}
知识点：{question.get('knowledge_point') or '未标注'}
题目：{question['question']}
标准答案：{question.get('answer') or ''}
采分点：{points}
学生作答：{user_answer or '（未作答）'}"""
        )

    system = (
        "你是一位严谨、公正的中文阅卷老师。"
        "你只依据标准答案、采分点与题目要求评分，不因表达方式不同而扣分；"
        "同义表述、举例说明、换用术语都应视为正确。"
        "必须只输出合法 JSON，不要输出 Markdown 代码围栏、解释或前后缀。"
    )
    human = f"""
请批改下面这批简答题，每题满分 10 分。

【评分标准】
- 10 分：完整准确，覆盖全部核心采分点，表述清晰。
- 8–9 分：主要结论正确，覆盖大部分采分点，只有少量遗漏或表述不严谨。
- 5–7 分：方向正确，但遗漏关键点，或只答对一部分。
- 2–4 分：只涉及少量相关内容，核心结论错误或缺失。
- 0–1 分：未作答、完全跑题，或与题目无关。
注意：答案写的是别的知识点，即使语句通顺也应给 0–2 分；不要因为字数多而加分。

【待批改的题目】
{chr(10).join(blocks)}

【输出 JSON】
{{
  "summary": "整体评价（60–120 字，指出掌握较好的部分和最需要补的 1–2 个知识点）",
  "results": [
    {{
      "id": "q1",
      "score": 8,
      "verdict": "准确",
      "feedback": "指出答对的关键点，以及遗漏或表述不准确的地方（40–100 字）",
      "missing_points": ["未覆盖的采分点（最多 3 个）"]
    }}
  ]
}}
results 必须覆盖上面每一个题号，score 为 0–10 的整数，verdict 只能是“准确 / 部分正确 / 不准确”。
""".strip()

    try:
        text = invoke_text(
            [SystemMessage(content=system), HumanMessage(content=human)], config
        )
        data = _parse_json_object(text)
    except Exception as exc:
        logger.warning("AI quiz grading failed: %s", exc)
        return {}, ""

    raw_results = data.get("results")
    if not isinstance(raw_results, list):
        return {}, ""

    valid_ids = {question["id"] for question in questions}
    by_id: dict[str, dict] = {}
    for raw in raw_results:
        if not isinstance(raw, dict):
            continue
        question_id = str(raw.get("id") or "").strip().lstrip("#")
        if question_id not in valid_ids:
            continue
        try:
            score = int(round(float(raw.get("score", 0))))
        except (TypeError, ValueError):
            continue
        score = max(0, min(10, score))
        user_answer = (answers.get(question_id) or "").strip()
        blank = not user_answer
        if blank:
            score = 0
        verdict = _clean_text(raw.get("verdict"), 12)
        if verdict not in {"准确", "部分正确", "不准确", "未作答"}:
            verdict = _verdict_for(score, blank)
        feedback = _clean_text(raw.get("feedback"), 260)
        missing = _string_list(raw.get("missing_points"), 3, 60)
        question = next(item for item in questions if item["id"] == question_id)
        by_id[question_id] = {
            "question_id": question_id,
            "score": score,
            "max_score": 10,
            "verdict": verdict,
            "user_answer": user_answer,
            "feedback": feedback,
            "missing_points": missing,
            "matched_points": [],
            "knowledge_point": question.get("knowledge_point") or "",
        }

    summary = _clean_text(data.get("summary"), 300)
    return by_id, summary


def _local_summary(results: list[dict], questions: dict[str, dict]) -> str:
    if not results:
        return ""
    average = sum(item["score"] for item in results) / (len(results) * 10)
    weak = [
        questions[item["question_id"]].get("knowledge_point")
        for item in results
        if item["score"] < 8
        and questions.get(item["question_id"], {}).get("knowledge_point")
    ]
    if average >= 0.85:
        base = "整体掌握得很扎实，主要知识点都能准确复述。"
    elif average >= 0.7:
        base = "整体掌握不错，但还有个别知识点需要再核对原文。"
    elif average >= 0.5:
        base = "基础概念已经建立，但关键细节和机制还需要补强。"
    else:
        base = "这次答题暴露出不少缺口，建议先回到资料重新梳理核心概念。"
    if weak:
        return _clip(f"{base}建议重点复盘：{'、'.join(dict.fromkeys(weak[:3]))}。", 300)
    return base


def grade_quiz(
    quiz_id: str,
    *,
    answers: list[QuizAnswer],
    project_id: str,
) -> dict:
    with database() as conn:
        row = conn.execute(
            "SELECT quiz_json, project_id FROM quizzes WHERE id = ?", (quiz_id,)
        ).fetchone()
    if not row or row["project_id"] != project_id:
        raise QuizError("没有找到这套自测题。")
    try:
        quiz = json.loads(row["quiz_json"])
    except json.JSONDecodeError as exc:
        raise QuizError("这套自测题的数据已损坏，请重新生成。") from exc

    questions = quiz.get("questions") or []
    if not questions:
        raise QuizError("这套题没有可批改的题目。")

    answer_map: dict[str, str] = {}
    for item in answers:
        question_id = str(item.question_id or "").strip()
        if not question_id:
            continue
        answer_map[question_id] = (item.answer or "")[:2000]

    by_id: dict[str, dict] = {}
    short_questions: list[dict] = []
    for question in questions:
        question_id = question.get("id") or ""
        if not question_id:
            continue
        if question.get("type") == "single":
            by_id[question_id] = _grade_single(
                question, answer_map.get(question_id, "")
            )
        else:
            short_questions.append(question)

    graded_by = "local"
    summary = ""
    if short_questions:
        try:
            ai_results, ai_summary = _ai_grade(short_questions, answer_map)
        except Exception as exc:
            logger.warning("AI grading failed: %s", exc)
            ai_results, ai_summary = {}, ""
        if ai_results:
            graded_by = "llm"
            summary = ai_summary
        # Any question the model skipped still needs a score, so every short
        # answer falls back to the local keyword rubric individually.
        for question in short_questions:
            question_id = question["id"]
            by_id[question_id] = ai_results.get(question_id) or _local_grade(
                question, answer_map.get(question_id, "")
            )

    results = [
        by_id[question["id"]]
        for question in questions
        if question.get("id") in by_id
    ]
    total_score = sum(item["score"] for item in results)
    max_score = max(1, len(results) * 10)
    percent = round(total_score / max_score * 100)
    correct_count = sum(1 for item in results if item["score"] >= 8)
    if not summary:
        question_map = {question.get("id"): question for question in questions}
        summary = _local_summary(results, question_map)

    attempt = {
        "id": uuid.uuid4().hex,
        "quiz_id": quiz_id,
        "project_id": project_id,
        "score": percent,
        "max_score": 100,
        "correct_count": correct_count,
        "partial_count": sum(
            1 for item in results if 5 <= item["score"] < 8
        ),
        "total_count": len(results),
        "graded_by": graded_by,
        "summary": _clip(summary, 320),
        "results": results,
        "created_at": now_iso(),
    }
    with database() as conn:
        conn.execute(
            """
            INSERT INTO quiz_attempts (
                id, quiz_id, project_id, score, max_score, correct_count,
                total_count, answers_json, result_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                attempt["id"],
                quiz_id,
                project_id,
                attempt["score"],
                attempt["max_score"],
                attempt["correct_count"],
                attempt["total_count"],
                json.dumps(answer_map, ensure_ascii=False),
                json.dumps(attempt, ensure_ascii=False),
                attempt["created_at"],
            ),
        )
        conn.execute(
            "UPDATE projects SET updated_at = ? WHERE id = ?",
            (attempt["created_at"], project_id),
        )
    return attempt
