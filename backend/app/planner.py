from __future__ import annotations

import json
import logging
import math
import re
import uuid
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage

from .config import get_ai_config
from .db import database, now_iso
from .documents import get_chunks, get_documents_by_ids
from .llm import invoke_text

logger = logging.getLogger(__name__)

_WEEKDAYS = ("周一", "周二", "周三", "周四", "周五", "周六", "周日")
_SENTENCE_SPLIT = re.compile(r"(?<=[。！？!?；;])\s*")

_ENUM_PREFIX = re.compile(
    r"^(?:[0-9０-９]{1,2}|[一二三四五六七八九十]{1,3})\s*[、.．)）]\s*"
)
_SECTION_LABEL = re.compile(
    r"^(?:实验目的|实验内容|实验要求|实验安排|实验步骤|实验原理|编程提示|思考题|注意事项)[：:\s]*"
)
_EXPERIMENT_TITLE = re.compile(
    r"实验\s*([0-9０-９]{1,2}|[一二三四五六七八九十]{1,3})\s*[、.．:：\-—]?\s*([^\n。；;]{2,36})"
)
_PAGE_REFERENCE = re.compile(
    r"^(?:第\s*\d+\s*[页章节天]|P\.?\s*\d+|幻灯片\s*\d+)$",
    re.IGNORECASE,
)
_ASSEMBLY_START = re.compile(
    r"^(?:mov|push|pop|inc|dec|loop|jmp|jnz|jz|jl|jg|jle|jge|call|ret|int|out|in|cmp|add|sub|and|or|xor|not|shl|shr|sal|sar|rol|ror|cld|std|sti|cli|lea|test|nop|xchg|neg|mul|div|db|dw|dd|equ|segment|ends|assume|proc|endp|end)\b",
    re.IGNORECASE,
)
_GENERIC_CONCEPTS = {
    "实验目的",
    "实验内容",
    "实验要求",
    "实验安排",
    "实验步骤",
    "实验原理",
    "编程提示",
    "思考题",
    "注意事项",
    "实验报告",
    "实验台",
    "实验系统",
    "实验装置",
    "主程序",
    "流程图",
    "参考程序",
    "参考流程图",
    "存储器读写",
    "中断源中断类型号中断功能",
    "计数器读/写格式工作方式数制",
    "图",
    "内容",
    "小结",
    "总结",
}
_CODE_HINTS = (
    "code segment",
    "data segment",
    "mov ax",
    "mov dx",
    "mov al",
    "int 21h",
    "equ ",
    "proc near",
    "endp",
    "assume ",
    "db '",
)
_CONCEPT_HINTS = (
    "原理",
    "方法",
    "结构",
    "电路",
    "接口",
    "方式",
    "功能",
    "作用",
    "中断",
    "定时",
    "计数",
    "存储",
    "显示",
    "键盘",
    "数码管",
    "总线",
    "地址",
    "译码",
    "触发器",
    "脉冲",
    "继电器",
    "电机",
    "信号",
    "数据",
    "程序",
    "指令",
    "寄存器",
    "芯片",
    "存储器",
    "并行",
    "串行",
    "频率",
    "波形",
)


class PlanError(ValueError):
    pass


def _clip(value: Any, limit: int) -> str:
    text = " ".join(str(value or "").split())
    if len(text) > limit:
        return text[: limit - 1].rstrip() + "…"
    return text


def _string_list(value: Any, limit: int = 5) -> list[str]:
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list):
        return []
    result: list[str] = []
    for item in value:
        text = _clip(item, 160)
        if text and text not in result:
            result.append(text)
        if len(result) >= limit:
            break
    return result


def _parse_json_object(text: str) -> dict:
    cleaned = text.strip()
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.I)
    cleaned = re.sub(r"\s*```$", "", cleaned)
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("模型没有返回 JSON 对象")
    data = json.loads(cleaned[start : end + 1])
    if not isinstance(data, dict):
        raise ValueError("模型返回的内容不是对象")
    return data


def _sentences(text: str) -> list[str]:
    result: list[str] = []
    for raw in _SENTENCE_SPLIT.split(text or ""):
        sentence = " ".join(raw.split()).strip(" -#*•\t")
        if 22 <= len(sentence) <= 150:
            result.append(sentence)
    return result


def _clean_fragment(value: Any, limit: int = 160) -> str:
    text = " ".join(str(value or "").split())
    text = text.strip("•●▪·-—–*#>「」『』\"';； \t")
    text = _ENUM_PREFIX.sub("", text)
    text = _SECTION_LABEL.sub("", text)
    return _clip(text, limit).strip()


def _looks_like_code(text: str) -> bool:
    value = (text or "").strip()
    if not value:
        return True
    lowered = value.lower()
    if _ASSEMBLY_START.match(lowered):
        return True
    if any(hint in lowered for hint in _CODE_HINTS):
        return True
    if " db " in lowered or " dw " in lowered:
        return True
    if re.search(
        r"\b(?:mov|add|sub|inc|dec|cmp|lea|call|ret|int|push|pop|out|in)\s+[a-z]{2}\b",
        lowered,
    ):
        return True
    if ";" in value and sum(1 for char in value if char.isascii() and char.isalpha()) >= 2:
        return True
    hits = sum(
        1
        for token in (
            "mov ",
            "out dx",
            "in al",
            "push ",
            "pop ",
            "jmp ",
            "jnz ",
            "loop ",
            "dw ",
        )
        if token in lowered
    )
    if hits >= 2:
        return True
    ascii_letters = sum(1 for char in value if char.isascii() and char.isalpha())
    non_space = sum(1 for char in value if not char.isspace())
    if not re.search(r"[一-鿿]", value) and ascii_letters >= 3:
        return True
    return non_space >= 24 and ascii_letters / non_space > 0.55


def _clean_concept(value: Any) -> str:
    text = _clean_fragment(value, 32)
    text = re.split(r"\s+(?=实验\s*[0-9０-９一二三四五六七八九十]|第\s*\d|指导书)", text)[0]
    text = re.sub(r"(?<=[一-鿿])\s+(?=[一-鿿])", "", text)
    text = re.split(r"\s{2,}", text)[0]
    text = re.sub(r"^(?:所谓|其中|以及|并且|然后|因此|所以|但是|如果|通过)", "", text)
    text = re.sub(r"^(?:掌握|熟悉|了解|理解|学会)", "", text)
    text = text.strip("：:，,。；;、「」『』\"' ")
    text = re.sub(r"(?:的)?(?:基本)?(?:概念|定义)$", "", text)
    return text.strip()


def _is_bad_concept(value: str) -> bool:
    text = (value or "").strip()
    if len(text) < 2 or len(text) > 28:
        return True
    if text in _GENERIC_CONCEPTS:
        return True
    if _PAGE_REFERENCE.match(text):
        return True
    if re.fullmatch(r"[0-9\s.、\-—/（）()]+", text):
        return True
    if _looks_like_code(text):
        return True
    if not re.search(r"[一-鿿]", text):
        return True
    if text.count("（") != text.count("）") or text.count("(") != text.count(")"):
        return True
    if re.search(r"[，,；;、：:]", text):
        return True
    if re.search(r"[•●▪]", text):
        return True
    if text.endswith(("的", "了", "和", "与", "及", "或", "是", "为", "在", "从", "到", "也", "并", "而", "则", "实验")):
        return True
    if "…" in text or "读/写格式" in text:
        return True
    if re.search(r"[0-9０-９]+\s*(?:HZ|Hz|hz|MHZ|MHz|ms|MS)\b", text):
        return True
    if re.match(r"^(?:实验|图|表|如图|见图|按图)\s*[0-9０-９一二三四五六七八九十]", text):
        return True
    if re.match(r"^(?:掌握|熟悉|了解|理解|学会)", text):
        return True
    if any(
        token in text
        for token in (
            "可以",
            "能够",
            "如果",
            "若",
            "则",
            "因此",
            "所以",
            "表示",
            "说明",
            "需要",
            "进行",
            "变化",
            "产生",
            "采用",
            "实现",
            "完成",
            "观察",
            "设置",
            "计算",
            "连接",
            "编写",
            "实验指导",
            "有问题",
            "如图",
            "见图",
            "按下",
            "为什么",
            "要求",
            "当",
            "将",
            "自己",
            "复制",
            "下页",
            "实验台",
            "实验系统",
            "实验装置",
            "流程图",
            "主程序",
            "参考程序",
            "写入",
            "先读写",
            "后读写",
            "优先级为",
            "请求",
            "低频率",
            "高频率",
            "音 阶",
            "总结一下",
            "码管上",
        )
    ):
        return True
    if len(re.findall(r"[0-9０-９]", text)) >= 8:
        return True
    return False


def _concepts_from_sentence(sentence: str) -> list[str]:
    text = _clean_fragment(sentence, 200)
    if not text or _looks_like_code(text):
        return []

    found: list[str] = []
    for match in re.finditer(
        r"(?:掌握|熟悉|了解|理解|学会)([^，。；;、]{2,28})", text
    ):
        found.append(match.group(1))

    if not found:
        for pattern in (
            r"^(.{2,26}?)(?:是指|指的是|定义为)",
            r"^(.{2,26}?)(?:包括|分为|由[^，。；;]{2,20}组成)",
            r"^(.{2,26}?)(?:的)?(?:基本)?(?:工作原理|工作方式|功能|作用|结构|特点|方法|步骤|流程|原理)",
        ):
            match = re.match(pattern, text)
            if match:
                found.append(match.group(1))

    concepts: list[str] = []
    for item in found:
        concept = _clean_concept(item)
        if not _is_bad_concept(concept) and concept not in concepts:
            concepts.append(concept)
    return concepts


def _concept_score(sentence: str, concept: str, position: int = 0) -> float:
    score = 0.0
    if re.search(r"掌握|熟悉|了解|理解|学会", sentence):
        score += 5
    if re.search(r"是指|指的是|定义为|称为|叫做|包括|分为|组成", sentence):
        score += 3
    if re.search(r"原理|工作方式|功能|作用|结构|特点|方法|步骤|流程", sentence):
        score += 2
    if 24 <= len(sentence) <= 100:
        score += 1
    if concept and concept in sentence:
        score += 1
    return score - min(position, 6) * 0.15


def _key_points(day_chunks: list[dict], limit: int = 3) -> list[str]:
    candidates: list[tuple[float, int, str]] = []
    seen: set[str] = set()
    order = 0
    for chunk in day_chunks:
        for sentence in _sentences(chunk["content"]):
            cleaned = _clean_fragment(sentence, 150)
            if len(cleaned) < 22 or _looks_like_code(cleaned):
                continue
            signature = re.sub(r"\s+", "", cleaned)[:24]
            if signature in seen:
                continue
            seen.add(signature)
            candidates.append((_concept_score(cleaned, "", 0), order, cleaned))
            order += 1

    if not candidates:
        fallback: list[str] = []
        for chunk in day_chunks[:limit]:
            excerpt = _clean_fragment(chunk["content"], 120)
            if excerpt:
                fallback.append(excerpt)
        return fallback[:limit]

    candidates.sort(key=lambda item: (-item[0], item[1]))
    selected = candidates[:limit]
    selected.sort(key=lambda item: item[1])
    return [item[2] for item in selected]


def _looks_like_heading(text: str) -> bool:
    value = _clean_fragment(text, 40)
    if not (5 <= len(value) <= 26):
        return False
    if _looks_like_code(value):
        return False
    if re.search(r"[。！？；，,：:]", value):
        return False
    if value.count(" ") > 1:
        return False
    if re.match(r"^(?:图|表|如图|见图)\s*[0-9０-９]", value):
        return False
    if re.match(r"^[0-9０-９]+[\s、.]", value):
        return False
    if len(re.findall(r"[0-9０-９]", value)) >= 5:
        return False
    if len(re.findall(r"[一-鿿]", value)) < 3:
        return False
    return True


def _knowledge_points_from_chunks(
    day_chunks: list[dict], limit: int = 4, fallback_topic: str = ""
) -> list[dict]:
    """Extract concrete concepts from a day's source material.

    This is the local fallback used when no model is configured. It favours
    sentences with learning verbs and definition cues, and ignores code blocks.
    """
    candidates: list[dict] = []
    seen: set[str] = set()
    order = 0

    for chunk in day_chunks:
        content = chunk["content"]
        location = chunk.get("location") or ""
        chunk_index = int(chunk.get("chunk_index") or 0)
        sentences = list(_sentences(content))
        bullet_content = re.sub(r"[•●▪]", "。", content)
        if bullet_content != content:
            sentences.extend(_sentences(bullet_content))

        for position, sentence in enumerate(sentences):
            cleaned = _clean_fragment(sentence, 170)
            if len(cleaned) < 16 or _looks_like_code(cleaned):
                continue
            for concept in _concepts_from_sentence(cleaned):
                key = re.sub(r"\W+", "", concept).lower()
                if not key or key in seen:
                    continue
                seen.add(key)
                candidates.append(
                    {
                        "concept": concept,
                        "explanation": _clip(cleaned, 150),
                        "location": location,
                        "score": _concept_score(cleaned, concept, position),
                        "order": order,
                        "chunk_index": chunk_index,
                    }
                )
                order += 1

        for line in re.split(r"[\n\r]+", content):
            heading = _clean_concept(line)
            if not _looks_like_heading(heading):
                continue
            if heading.endswith(("如下表", "如表", "下表", "如下")):
                continue
            if _is_bad_concept(heading):
                continue
            if not any(hint in heading for hint in _CONCEPT_HINTS):
                continue
            key = re.sub(r"\W+", "", heading).lower()
            if not key or key in seen:
                continue
            seen.add(key)
            candidates.append(
                {
                    "concept": heading,
                    "explanation": f"理解「{heading}」在本日内容中的含义与作用。",
                    "location": location,
                    "score": 0.5,
                    "order": order,
                    "chunk_index": chunk_index,
                }
            )
            order += 1

    if not candidates:
        topic = _clean_concept(fallback_topic) if fallback_topic else ""
        if (
            topic
            and 2 <= len(topic) <= 28
            and re.search(r"[一-鿿]", topic)
            and not _looks_like_code(topic)
        ):
            quotes = _key_points(day_chunks, limit=1)
            quote = quotes[0] if quotes else ""
            explanation = (
                _clip(f"结合原文理解「{topic}」：{quote}", 150)
                if quote
                else f"理解「{topic}」在本日内容中的含义与作用。"
            )
            return [
                {
                    "concept": _clip(topic, 26),
                    "explanation": explanation,
                    "location": day_chunks[0].get("location") or "" if day_chunks else "",
                }
            ]
        results: list[dict] = []
        for index, quote in enumerate(_key_points(day_chunks, limit=limit)):
            fallback_chunk = day_chunks[min(index, len(day_chunks) - 1)] if day_chunks else {}
            results.append(
                {
                    "concept": _clip(quote, 24),
                    "explanation": quote,
                    "location": fallback_chunk.get("location") or "",
                }
            )
        return results

    candidates.sort(key=lambda item: (-item["score"], item["order"]))
    chosen: list[dict] = []
    per_chunk: dict[int, int] = {}
    for candidate in candidates:
        chunk_index = candidate["chunk_index"]
        if per_chunk.get(chunk_index, 0) >= 2:
            continue
        chosen.append(candidate)
        per_chunk[chunk_index] = per_chunk.get(chunk_index, 0) + 1
        if len(chosen) >= limit:
            break
    if len(chosen) < limit:
        for candidate in candidates:
            if candidate in chosen:
                continue
            chosen.append(candidate)
            if len(chosen) >= limit:
                break

    chosen.sort(key=lambda item: item["order"])
    return [
        {
            "concept": item["concept"],
            "explanation": item["explanation"],
            "location": item["location"],
        }
        for item in chosen[:limit]
    ]


def _experiment_topic(text: str) -> str:
    for match in _EXPERIMENT_TITLE.finditer(text or ""):
        name = _clean_fragment(match.group(2), 40)
        name = re.split(
            r"实验(?:指导|目的|内容|报告|安排)|指导书|[，,；;。、]",
            name,
        )[0]
        name = name.strip(" ：:、.-—（(【[")
        if (
            3 <= len(name) <= 24
            and not _looks_like_code(name)
            and not _PAGE_REFERENCE.match(name)
            and not any(
                token in name
                for token in ("按图", "如图", "连好", "连接", "线路", "步骤", "有问题")
            )
            and len(re.findall(r"[一-鿿]", name)) >= 2
        ):
            return f"实验{match.group(1)}：{name}"
    return ""


def _location_summary(day_chunks: list[dict], docs: list[dict]) -> str:
    locations: list[str] = []
    for chunk in day_chunks:
        location = (chunk.get("location") or "").strip()
        if location and location not in locations:
            locations.append(location)
    if not locations:
        return "已上传的全部资料"
    if len(locations) <= 3:
        return "、".join(locations)
    return f"{locations[0]} 至 {locations[-1]}"


def _topic_from_chunks(
    day_chunks: list[dict],
    docs: list[dict],
    knowledge_points: list[dict] | None = None,
) -> str:
    for chunk in day_chunks:
        location = (chunk.get("location") or "").strip()
        if "·" in location:
            topic = location.split("·", 1)[1].strip()
            topic = re.sub(r"（续）$", "", topic)
            if 2 <= len(topic) <= 38:
                return topic

    for chunk in day_chunks:
        experiment = _experiment_topic(chunk.get("content") or "")
        if experiment:
            return experiment

    headings: list[str] = []
    for chunk in day_chunks:
        for line in re.split(r"[\n\r]+", chunk.get("content") or ""):
            heading = _clean_fragment(line, 40)
            if not _looks_like_heading(heading):
                continue
            if any(
                token in heading
                for token in ("主程序", "流程图", "参考程序", "实验安排", "实验目的", "实验内容")
            ):
                continue
            if heading.endswith(("如下表", "如表", "下表", "如下")):
                continue
            if any(
                keyword in heading
                for keyword in (
                    "实验",
                    "电路",
                    "系统",
                    "原理",
                    "接口",
                    "定时",
                    "中断",
                    "存储",
                    "数码",
                    "键盘",
                    "软件",
                    "环境",
                    "编程",
                    "结构",
                )
            ):
                headings.append(heading)
    if headings:
        return Counter(headings).most_common(1)[0][0]

    if knowledge_points:
        concepts = [
            item.get("concept", "").strip()
            for item in knowledge_points
            if item.get("concept")
        ][:2]
        if concepts:
            joined = "与".join(concepts)
            return joined if len(joined) <= 30 else concepts[0]

    if len(docs) == 1:
        return _clip(docs[0]["title"], 36)
    titles = [_clip(doc["title"], 18) for doc in docs[:2]]
    return "与".join(f"《{title}》" for title in titles)


def _source_refs(day_chunks: list[dict], docs: list[dict]) -> list[dict]:
    refs: list[dict] = []
    seen: set[tuple[str, str]] = set()
    doc_by_id = {doc["id"]: doc for doc in docs}
    for chunk in day_chunks:
        doc = doc_by_id.get(chunk["document_id"])
        if not doc:
            continue
        key = (doc["id"], chunk.get("location") or "")
        if key in seen:
            continue
        seen.add(key)
        refs.append(
            {
                "document_id": doc["id"],
                "title": doc["title"],
                "file_type": doc["file_type"],
                "location": chunk.get("location") or "",
            }
        )
        if len(refs) >= 4:
            break
    if not refs:
        refs = [
            {
                "document_id": doc["id"],
                "title": doc["title"],
                "file_type": doc["file_type"],
                "location": "相关资料",
            }
            for doc in docs[:4]
        ]
    return refs


def _doc_chunk_map(docs: list[dict], chunks: list[dict]) -> dict[str, list[dict]]:
    mapping: dict[str, list[dict]] = {doc["id"]: [] for doc in docs}
    for chunk in chunks:
        mapping.setdefault(chunk["document_id"], []).append(chunk)
    for group in mapping.values():
        group.sort(key=lambda item: item["chunk_index"])
    return mapping


def _bucket_days(chunks: list[dict], days_count: int) -> list[list[dict]]:
    buckets: list[list[dict]] = [[] for _ in range(days_count)]
    total = len(chunks)
    if total == 0:
        return buckets
    for index in range(days_count):
        start = round(index * total / days_count)
        end = round((index + 1) * total / days_count)
        buckets[index] = chunks[start:max(end, start + (1 if start < total else 0))]
    # Small libraries can leave empty days; fill them with the final chunk for review.
    fallback = chunks[-1]
    for index, bucket in enumerate(buckets):
        if not bucket:
            buckets[index] = [fallback]
    return buckets


def _normalise_date(value: str | None) -> date:
    if not value:
        return date.today()
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise PlanError("开始日期格式应为 YYYY-MM-DD") from exc


def _local_day_payload(
    *,
    index: int,
    days_count: int,
    current_date: date,
    day_chunks: list[dict],
    docs: list[dict],
    total_minutes: int,
    carry_topic: str = "",
) -> tuple[dict, str]:
    """Build one day entirely from local heuristics (no model involved)."""
    doc_titles = {doc["title"] for doc in docs}
    locations = _location_summary(day_chunks, docs)
    rough_topic = _topic_from_chunks(day_chunks, docs)
    if (not rough_topic or rough_topic in doc_titles) and carry_topic:
        rough_topic = carry_topic
    knowledge_points = _knowledge_points_from_chunks(
        day_chunks, fallback_topic=rough_topic
    )
    topic = _topic_from_chunks(day_chunks, docs, knowledge_points)
    if topic in doc_titles and carry_topic:
        topic = carry_topic
    if topic.startswith("实验"):
        carry_topic = topic
    key_points = _key_points(day_chunks)
    concept_names = [item["concept"] for item in knowledge_points[:3]]
    concept_text = _clip("、".join(concept_names), 46) if concept_names else topic
    first_explanation = (
        knowledge_points[0].get("explanation", "") if knowledge_points else ""
    )
    summary = (
        _clip(f"今天聚焦 {concept_text}。{first_explanation}", 160)
        if knowledge_points
        else f"围绕 {locations} 完成阅读、提炼和回顾。"
    )

    if topic in doc_titles and knowledge_points:
        day_title = _clip(knowledge_points[0]["concept"], 32)
    else:
        day_title = topic or f"第 {index + 1} 天学习"

    read_minutes = max(20, min(50, total_minutes))
    objectives = [
        f"能用自己的话解释：{concept_text}",
        "说清这些概念之间的区别与联系，并能在资料中找到依据",
        "完成一次不看资料的复述或自测",
    ]
    if index == days_count - 1:
        objectives.append("回看全部学习卡片，完成一次整体串联")

    tasks = [
        {
            "id": f"d{index + 1}-t1",
            "title": f"弄懂 {_clip(concept_text, 40)}",
            "detail": f"阅读 {locations}，为每个概念写下定义、作用和一处资料依据。",
            "minutes": read_minutes,
            "completed": False,
        },
        {
            "id": f"d{index + 1}-t2",
            "title": "画出概念关系",
            "detail": f"把 {_clip(concept_text, 44)} 放进一张关系图，标出组成、因果或先后关系。",
            "minutes": 15,
            "completed": False,
        },
        {
            "id": f"d{index + 1}-t3",
            "title": "合上资料复述",
            "detail": f"不看原文，用自己的话讲清 {_clip(concept_text, 40)}，并记录 2 个仍不确定的问题。",
            "minutes": 10,
            "completed": False,
        },
    ]

    payload = {
        "day_index": index + 1,
        "date": current_date.isoformat(),
        "weekday": _WEEKDAYS[current_date.weekday()],
        "title": day_title,
        "summary": summary,
        "duration_minutes": sum(task["minutes"] for task in tasks),
        "objectives": objectives,
        "tasks": tasks,
        "knowledge_points": knowledge_points,
        "key_points": key_points,
        "source_refs": _source_refs(day_chunks, docs),
    }
    return payload, carry_topic


def _build_local_plan(
    *,
    docs: list[dict],
    chunks: list[dict],
    days_count: int,
    start: date,
) -> dict:
    mapping = _doc_chunk_map(docs, chunks)
    ordered_chunks: list[dict] = []
    for doc in docs:
        ordered_chunks.extend(mapping.get(doc["id"], []))
    buckets = _bucket_days(ordered_chunks, days_count)

    total_chars = sum(len(chunk["content"]) for chunk in chunks)
    total_minutes = max(20, min(55, round(total_chars / max(1, days_count) / 180)))
    days_payload: list[dict] = []
    carry_topic = ""

    for index, day_chunks in enumerate(buckets):
        payload, carry_topic = _local_day_payload(
            index=index,
            days_count=days_count,
            current_date=start + timedelta(days=index),
            day_chunks=day_chunks,
            docs=docs,
            total_minutes=total_minutes,
            carry_topic=carry_topic,
        )
        days_payload.append(payload)

    if len(docs) == 1:
        plan_title = f"《{_clip(docs[0]['title'], 42)}》{days_count} 天学习计划"
    else:
        plan_title = f"{len(docs)} 份资料的 {days_count} 天学习路径"
    overview = (
        f"根据 {len(docs)} 份资料、约 {total_chars:,} 字内容编排。"
        f"每天完成阅读、整理与回顾三步，预计用时 {min(day['duration_minutes'] for day in days_payload)}"
        f"–{max(day['duration_minutes'] for day in days_payload)} 分钟。"
    )

    return {
        "title": plan_title,
        "overview": overview,
        "start_date": start.isoformat(),
        "days_count": days_count,
        "generated_by": "local",
        "source_doc_ids": [doc["id"] for doc in docs],
        "days": days_payload,
        "version": 1,
    }


def _evenly_spaced_indices(length: int, count: int) -> list[int]:
    if length <= 0 or count <= 0:
        return []
    if count >= length:
        return list(range(length))
    if count == 1:
        return [0]
    return sorted({round(index * (length - 1) / (count - 1)) for index in range(count)})


def _unit_topic(chunks: list[dict], doc_title: str) -> str:
    for chunk in chunks:
        for line in re.split(r"[\n\r]+", chunk.get("content") or ""):
            candidate = _clean_fragment(line, 40)
            if not _looks_like_heading(candidate):
                continue
            if candidate in _GENERIC_CONCEPTS:
                continue
            return candidate
    for chunk in chunks:
        for sentence in _sentences(chunk.get("content") or ""):
            cleaned = _clean_fragment(sentence, 36)
            if cleaned and not _looks_like_code(cleaned):
                return cleaned
    for chunk in chunks:
        excerpt = _clip(" ".join((chunk.get("content") or "").split()), 36)
        if excerpt:
            return excerpt
    return _clip(doc_title, 36)


def _make_outline_unit(number: int, doc: dict, chunks: list[dict]) -> dict:
    first_location = (chunks[0].get("location") or "").strip()
    last_location = (chunks[-1].get("location") or "").strip()
    location = first_location
    if last_location and last_location != first_location:
        location = f"{first_location} ~ {last_location}".strip(" ~")
    return {
        "id": f"u{number}",
        "document_id": doc["id"],
        "document_title": doc["title"],
        "file_type": doc["file_type"],
        "location": location,
        "topic": _unit_topic(chunks, doc["title"]),
        "excerpt": _clip(" ".join((chunks[0].get("content") or "").split()), 60),
        "chunks": chunks,
        "char_count": sum(len(chunk["content"]) for chunk in chunks),
    }


def _build_outline_units(
    docs: list[dict],
    chunks: list[dict],
    *,
    max_chunks: int = 4,
    max_chars: int = 1600,
) -> list[dict]:
    """Group consecutive chunks into small, ordered units for the AI outline."""
    mapping = _doc_chunk_map(docs, chunks)
    units: list[dict] = []
    for doc in docs:
        group = mapping.get(doc["id"], [])
        pending: list[dict] = []
        pending_chars = 0
        for chunk in group:
            pending.append(chunk)
            pending_chars += len(chunk["content"])
            if len(pending) >= max_chunks or pending_chars >= max_chars:
                units.append(_make_outline_unit(len(units) + 1, doc, pending))
                pending = []
                pending_chars = 0
        if pending:
            units.append(_make_outline_unit(len(units) + 1, doc, pending))
    return units


def _select_outline_units(units: list[dict], max_entries: int = 180) -> list[dict]:
    """Sample units fairly across every document so no资料 is dropped from the outline."""
    if len(units) <= max_entries:
        return units

    groups: list[list[dict]] = []
    for unit in units:
        if not groups or groups[-1][0]["document_id"] != unit["document_id"]:
            groups.append([])
        groups[-1].append(unit)

    total = len(units)
    quotas = [max(1, round(max_entries * len(group) / total)) for group in groups]
    while sum(quotas) > max_entries:
        candidates = [index for index, quota in enumerate(quotas) if quota > 1]
        if not candidates:
            break
        quotas[max(candidates, key=lambda index: quotas[index])] -= 1
    while sum(quotas) < max_entries:
        candidates = [
            index for index, group in enumerate(groups) if quotas[index] < len(group)
        ]
        if not candidates:
            break
        quotas[
            max(candidates, key=lambda index: len(groups[index]) - quotas[index])
        ] += 1

    selected: list[dict] = []
    for group, quota in zip(groups, quotas):
        for position in _evenly_spaced_indices(len(group), min(quota, len(group))):
            selected.append(group[position])
    return selected


def _format_outline_catalog(units: list[dict]) -> str:
    return "\n".join(
        f"- [{unit['id']}] 《{_clip(unit['document_title'], 40)}》"
        f" · {unit['location'] or '资料'}"
        f"｜{_clip(unit['topic'], 30)}：{_clip(unit['excerpt'], 60)}"
        for unit in units
    )


def _outline_catalog(
    units: list[dict], max_chars: int = 24000
) -> tuple[list[dict], str]:
    selected = _select_outline_units(units)
    catalog = _format_outline_catalog(selected)
    if len(catalog) <= max_chars or len(selected) <= 8:
        return selected, catalog
    ratio = max_chars / max(1, len(catalog))
    smaller = max(8, int(len(selected) * ratio * 0.92))
    selected = _select_outline_units(units, smaller)
    return selected, _format_outline_catalog(selected)


def _docs_overview(docs: list[dict]) -> str:
    return "\n".join(
        f"{index}. 《{_clip(doc['title'], 42)}》"
        f"（{doc['file_type']}，约 {doc['char_count']:,} 字，{doc['page_count']} 页/张）"
        for index, doc in enumerate(docs, 1)
    )


def _normalise_knowledge_points(value: Any, limit: int = 5) -> list[dict]:
    if isinstance(value, (str, dict)):
        value = [value]
    if not isinstance(value, list):
        return []

    result: list[dict] = []
    seen: set[str] = set()
    for item in value:
        location = ""
        if isinstance(item, str):
            concept = _clean_concept(item)
            explanation = ""
        elif isinstance(item, dict):
            concept = _clean_concept(
                item.get("concept") or item.get("name") or item.get("title")
            )
            explanation = _clean_fragment(
                item.get("explanation")
                or item.get("detail")
                or item.get("description")
                or item.get("summary"),
                180,
            )
            location = _clip(item.get("location") or item.get("source"), 60)
        else:
            continue

        if _is_bad_concept(concept):
            continue
        key = re.sub(r"\W+", "", concept).lower()
        if not key or key in seen:
            continue
        seen.add(key)
        result.append(
            {
                "concept": concept,
                "explanation": explanation,
                "location": location,
            }
        )
        if len(result) >= limit:
            break
    return result


def _resolve_outline_days(
    raw_outline: dict,
    units: list[dict],
    days_count: int,
) -> tuple[list[dict], list[list[dict]]]:
    """Turn the AI outline into day metadata plus concrete unit assignments.

    Every unit ends up assigned to exactly one day. If the model drops or
    invents entries, missing units are placed back by their original reading
    order, so a large library can never lose its later chapters.
    """
    by_id = {unit["id"]: unit for unit in units}
    position = {unit["id"]: index for index, unit in enumerate(units)}
    raw_days = raw_outline.get("days")
    raw_days = raw_days if isinstance(raw_days, list) else []

    assigned: list[list[dict]] = [[] for _ in range(days_count)]
    used: set[str] = set()
    meta: list[dict] = []
    for index in range(days_count):
        raw_day = (
            raw_days[index]
            if index < len(raw_days) and isinstance(raw_days[index], dict)
            else {}
        )
        meta.append(
            {
                "title": _clip(raw_day.get("title"), 70),
                "focus": _clip(raw_day.get("focus") or raw_day.get("summary"), 120),
            }
        )
        entry_ids = raw_day.get("entry_ids")
        if isinstance(entry_ids, str):
            entry_ids = [entry_ids]
        if not isinstance(entry_ids, list):
            continue
        for raw_id in entry_ids:
            key = str(raw_id).strip()
            unit = by_id.get(key)
            if unit is None and key and not key.startswith("u"):
                unit = by_id.get(f"u{key}")
            if unit is None or unit["id"] in used:
                continue
            used.add(unit["id"])
            assigned[index].append(unit)

    total = len(units)
    for unit in units:
        if unit["id"] in used:
            continue
        target = min(
            days_count - 1, int(position[unit["id"]] * days_count / max(1, total))
        )
        assigned[target].append(unit)
        used.add(unit["id"])

    # Even when the model returns fewer days than asked, no day may stay empty.
    for index in range(days_count):
        if assigned[index]:
            continue
        donors = [day for day in range(days_count) if len(assigned[day]) > 1]
        if not donors:
            break
        donor = max(donors, key=lambda day: len(assigned[day]))
        assigned[index].append(assigned[donor].pop())

    for day_units in assigned:
        day_units.sort(key=lambda unit: position[unit["id"]])
    return meta, assigned


def _day_material(
    day_chunks: list[dict], max_chars: int = 16000, per_chunk: int = 800
) -> str:
    if not day_chunks:
        return ""
    max_count = max(4, max_chars // (per_chunk + 24))
    if len(day_chunks) > max_count:
        chosen = [
            day_chunks[index]
            for index in _evenly_spaced_indices(len(day_chunks), max_count)
        ]
    else:
        chosen = day_chunks

    blocks: list[str] = []
    used = 0
    for chunk in chosen:
        content = _clip((chunk.get("content") or "").replace(chr(10), " "), per_chunk)
        piece = f"- {chunk.get('location') or '资料'}：{content}"
        if used + len(piece) > max_chars:
            continue
        blocks.append(piece)
        used += len(piece) + 1
    return "\n".join(blocks)


def _ai_outline(
    config,
    *,
    units: list[dict],
    docs: list[dict],
    days_count: int,
) -> dict:
    selected, catalog = _outline_catalog(units)
    if not catalog:
        raise ValueError("没有可用于编排的资料条目")
    average = math.ceil(len(selected) / max(1, days_count))
    system = (
        "你是一位严谨、擅长课程设计的中文学习教练。"
        "你只根据用户给出的章节条目编排学习路径，不编造条目之外的编号。"
        "必须只输出合法 JSON，不要输出 Markdown 代码围栏、解释或前后缀。"
    )
    human = f"""
请把下面的资料条目编排成一份 {days_count} 天的学习大纲。

【资料概况】
{_docs_overview(docs)}

【章节条目】（按阅读顺序排列，编号必须原样使用）
{catalog}

【编排规则】
1. 必须把每一个条目都分配到某一天，且只分配一次；不能遗漏，也不能重复。
2. 保持条目顺序：编号小的先学、编号大的后学，不要先跳到后面再回头。
3. 每天分到的条目数应大致均衡（平均每天约 {average} 个），可以按内容难度微调，但任何一天都不能为空。
4. 每天的 title 要具体到当天要掌握的主题，例如“TCP 连接建立与释放”，不要写“第 X 天学习”“阅读资料”这类空话。
5. focus 用 30–60 字说明当天的学习重点，以及与前后内容的衔接。
6. 最后一天在覆盖剩余条目的同时，可以加入整体回顾，但必须仍给出当天要学的具体条目。
7. 只能使用上面出现过的条目编号，不要编造。

【输出 JSON】
{{
  "title": "整份计划标题（不超过 40 字）",
  "overview": "计划总览（不超过 160 字）",
  "days": [
    {{
      "day_index": 1,
      "title": "当天主题",
      "focus": "当天学习重点与衔接",
      "entry_ids": ["u1", "u2"]
    }}
  ]
}}
days 必须恰好 {days_count} 项，顺序为第 1 天到第 {days_count} 天。
""".strip()

    text = invoke_text(
        [SystemMessage(content=system), HumanMessage(content=human)], config
    )
    raw_outline = _parse_json_object(text)
    if not isinstance(raw_outline.get("days"), list):
        raise ValueError("大纲 JSON 缺少 days 数组")
    return raw_outline


def _ai_day_detail(
    config,
    *,
    day_index: int,
    days_count: int,
    date_label: str,
    title: str,
    focus: str,
    material: str,
) -> dict:
    system = (
        "你是一位严谨、擅长课程设计的中文学习教练。"
        "你只根据用户提供的当天资料撰写内容，不编造资料之外的知识。"
        "必须只输出合法 JSON，不要输出 Markdown 代码围栏、解释或前后缀。"
    )
    human = f"""
你在为一份 {days_count} 天的学习计划编写第 {day_index} 天（{date_label}）的具体安排。

【当天大纲】
主题：{title or '按资料顺序推进'}
重点：{focus or '完成当天资料的理解与整理'}

【当天资料】
{material}

【写作规则】
1. 只能依据上面的当天资料，不要补充资料之外的知识。
2. knowledge_points 给 3–5 项，每项包含 concept（4–18 字的概念名）、explanation（30–80 字，说明它是什么、有什么用或易错点）、location（原文页码/章节）。
3. tasks 给 3–4 项，每项都要指向具体概念，写清怎么做；分钟数 5–60。
4. objectives 要可检验，例如“能用自己的话解释 X”“能区分 X 与 Y”。
5. key_points 选 1–3 条资料中的关键原句，用于回看原文。
6. title 要具体到概念，不要写“第 X 天学习”“精读资料”。
7. 用中文，语言简洁、具体、可执行。
8. 只输出一个 JSON 对象，不要 Markdown 代码围栏。

【输出 JSON】
{{
  "title": "当天主题",
  "summary": "当天内容简介（不超过 100 字）",
  "knowledge_points": [
    {{
      "concept": "核心概念名称",
      "explanation": "这个概念是什么、有什么用或易错点（30–80 字）",
      "location": "第 X 页 / 第 X 节 / 幻灯片 X"
    }}
  ],
  "objectives": ["能解释……", "能区分……"],
  "tasks": [
    {{"title": "弄懂 X 的概念与作用", "detail": "具体怎么做，要写出概念名", "minutes": 30}}
  ],
  "key_points": ["资料中的原文关键句"]
}}
""".strip()

    text = invoke_text(
        [SystemMessage(content=system), HumanMessage(content=human)], config
    )
    raw_day = _parse_json_object(text)
    days = raw_day.get("days")
    if isinstance(days, list) and days and isinstance(days[0], dict):
        raw_day = days[0]
    if not raw_day.get("title") and not isinstance(
        raw_day.get("knowledge_points"), list
    ):
        raise ValueError("当天计划内容为空")
    return raw_day


def _merge_ai_day(
    raw_day: dict,
    base_day: dict,
    day_chunks: list[dict],
    docs: list[dict],
) -> dict:
    day_number = int(base_day["day_index"])
    title = _clip(raw_day.get("title"), 70) or base_day["title"]
    summary = _clip(raw_day.get("summary"), 220) or base_day["summary"]
    objectives = _string_list(raw_day.get("objectives"), 5) or base_day["objectives"]

    knowledge_points = _normalise_knowledge_points(raw_day.get("knowledge_points"), 5)
    if len(knowledge_points) < 3 and day_chunks:
        existing = {
            re.sub(r"\W+", "", item["concept"]).lower()
            for item in knowledge_points
        }
        for item in _knowledge_points_from_chunks(day_chunks, limit=4):
            key = re.sub(r"\W+", "", item["concept"]).lower()
            if not key or key in existing:
                continue
            knowledge_points.append(dict(item))
            existing.add(key)
            if len(knowledge_points) >= 3:
                break
    if not knowledge_points:
        knowledge_points = list(base_day.get("knowledge_points", []))

    key_points = _string_list(raw_day.get("key_points"), 4) or base_day["key_points"]

    tasks: list[dict] = []
    raw_tasks = raw_day.get("tasks")
    if isinstance(raw_tasks, list):
        for task in raw_tasks[:4]:
            if isinstance(task, str):
                task_title, detail = _clip(task, 60), ""
            elif isinstance(task, dict):
                task_title = _clip(task.get("title"), 60)
                detail = _clip(task.get("detail"), 160)
            else:
                continue
            if not task_title:
                continue
            try:
                minutes = int(task.get("minutes", 20)) if isinstance(task, dict) else 20
            except (TypeError, ValueError):
                minutes = 20
            minutes = max(5, min(minutes, 120))
            tasks.append(
                {
                    "id": f"d{day_number}-t{len(tasks) + 1}",
                    "title": task_title,
                    "detail": detail,
                    "minutes": minutes,
                    "completed": False,
                }
            )
    if not tasks:
        tasks = base_day["tasks"]

    source_refs = _source_refs(day_chunks, docs) if day_chunks else base_day["source_refs"]
    return {
        "day_index": base_day["day_index"],
        "date": base_day["date"],
        "weekday": base_day["weekday"],
        "title": title,
        "summary": summary,
        "duration_minutes": sum(task["minutes"] for task in tasks),
        "objectives": objectives,
        "tasks": tasks,
        "knowledge_points": knowledge_points,
        "key_points": key_points,
        "source_refs": source_refs,
    }


def _ai_plan(base_plan: dict, docs: list[dict], chunks: list[dict]) -> dict | None:
    """Two-stage AI plan: chapter-level outline first, then per-day fill-in.

    The outline sees units sampled fairly from every document, so later
    chapters can no longer be cut off by a fixed prompt budget. Each day is
    then detailed from its own assigned chunks only.
    """
    config = get_ai_config()
    if not config.configured:
        return None

    units = _build_outline_units(docs, chunks)
    if not units:
        return None

    days_count = base_plan["days_count"]
    try:
        raw_outline = _ai_outline(
            config, units=units, docs=docs, days_count=days_count
        )
    except Exception as exc:
        logger.warning("AI outline generation failed, using local plan: %s", exc)
        return None

    day_meta, day_units = _resolve_outline_days(raw_outline, units, days_count)
    total_chars = sum(len(chunk["content"]) for chunk in chunks)
    total_minutes = max(20, min(55, round(total_chars / max(1, days_count) / 180)))

    def build_day(index: int) -> tuple[dict, bool]:
        base_day = base_plan["days"][index]
        day_chunks = [
            chunk for unit in day_units[index] for chunk in unit["chunks"]
        ]
        if not day_chunks:
            return base_day, False

        meta = day_meta[index] if index < len(day_meta) else {"title": "", "focus": ""}
        title = meta["title"] or base_day["title"]
        focus = meta["focus"] or base_day["summary"]
        try:
            raw_day = _ai_day_detail(
                config,
                day_index=index + 1,
                days_count=days_count,
                date_label=base_day["date"],
                title=title,
                focus=focus,
                material=_day_material(day_chunks),
            )
            return _merge_ai_day(raw_day, base_day, day_chunks, docs), True
        except Exception as exc:
            logger.warning("AI day %s generation failed: %s", index + 1, exc)
            fallback, _ = _local_day_payload(
                index=index,
                days_count=days_count,
                current_date=date.fromisoformat(base_day["date"]),
                day_chunks=day_chunks,
                docs=docs,
                total_minutes=total_minutes,
            )
            return fallback, False

    # Day write-ups are independent, so a few run in parallel. Local model
    # endpoints usually serve one request at a time, so they stay sequential.
    workers = 1 if config.is_local_endpoint else 4
    workers = max(1, min(workers, days_count))
    if workers == 1:
        results = [build_day(index) for index in range(days_count)]
    else:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            results = list(pool.map(build_day, range(days_count)))

    days_payload = [payload for payload, _ in results]
    ai_days = sum(1 for _, succeeded in results if succeeded)

    if ai_days == 0:
        logger.warning("Every AI day generation failed, using local plan")
        return None

    return {
        "title": _clip(raw_outline.get("title"), 80) or base_plan["title"],
        "overview": _clip(raw_outline.get("overview"), 260) or base_plan["overview"],
        "start_date": base_plan["start_date"],
        "days_count": days_count,
        "generated_by": "llm",
        "source_doc_ids": base_plan["source_doc_ids"],
        "days": days_payload,
        "version": 1,
    }


def _save_plan(plan: dict, project_id: str) -> dict:
    plan_id = uuid.uuid4().hex
    created_at = now_iso()
    plan["id"] = plan_id
    plan["project_id"] = project_id
    plan["created_at"] = created_at
    with database() as conn:
        conn.execute(
            """
            INSERT INTO plans (
                id, project_id, title, overview, start_date, days_count,
                generated_by, source_doc_ids, plan_json, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                plan_id,
                project_id,
                plan["title"],
                plan["overview"],
                plan["start_date"],
                plan["days_count"],
                plan["generated_by"],
                json.dumps(plan["source_doc_ids"], ensure_ascii=False),
                json.dumps(plan, ensure_ascii=False),
                created_at,
                created_at,
            ),
        )
        conn.execute(
            "UPDATE projects SET updated_at = ? WHERE id = ?",
            (created_at, project_id),
        )
    return plan


def generate_plan(
    *,
    project_id: str,
    days_count: int = 7,
    start_date: str | None = None,
    document_ids: list[str] | None = None,
) -> dict:
    if days_count < 3 or days_count > 30:
        raise PlanError("学习计划天数需在 3 到 30 天之间。")
    docs = get_documents_by_ids(document_ids, project_id)
    if not docs:
        raise PlanError("请先上传至少一份资料，再生成学习计划。")
    docs = sorted(docs, key=lambda item: (item["created_at"], item["id"]))
    chunks = get_chunks([doc["id"] for doc in docs])
    if not chunks:
        raise PlanError("资料中还没有可用的文本，无法生成计划。")

    start = _normalise_date(start_date)
    base_plan = _build_local_plan(
        docs=docs, chunks=chunks, days_count=days_count, start=start
    )
    plan = _ai_plan(base_plan, docs, chunks) or base_plan
    return _save_plan(plan, project_id)


def get_latest_plan(project_id: str) -> dict | None:
    with database() as conn:
        row = conn.execute(
            "SELECT plan_json FROM plans WHERE project_id = ? "
            "ORDER BY updated_at DESC LIMIT 1",
            (project_id,),
        ).fetchone()
    if not row:
        return None
    try:
        plan = json.loads(row["plan_json"])
    except json.JSONDecodeError:
        return None
    return plan if isinstance(plan, dict) else None


def toggle_task(plan_id: str, task_id: str, completed: bool) -> dict:
    with database() as conn:
        row = conn.execute(
            "SELECT plan_json FROM plans WHERE id = ?", (plan_id,)
        ).fetchone()
        if not row:
            raise PlanError("没有找到这份学习计划。")
        plan = json.loads(row["plan_json"])
        found = False
        for day in plan.get("days", []):
            for task in day.get("tasks", []):
                if task.get("id") == task_id:
                    task["completed"] = bool(completed)
                    found = True
                    break
            if found:
                break
        if not found:
            raise PlanError("没有找到这个学习任务。")
        updated_at = now_iso()
        plan["updated_at"] = updated_at
        conn.execute(
            "UPDATE plans SET plan_json = ?, updated_at = ? WHERE id = ?",
            (json.dumps(plan, ensure_ascii=False), updated_at, plan_id),
        )
    return plan


def plan_progress(plan: dict) -> tuple[int, int]:
    tasks = [task for day in plan.get("days", []) for task in day.get("tasks", [])]
    total = len(tasks)
    done = sum(1 for task in tasks if task.get("completed"))
    return done, total
