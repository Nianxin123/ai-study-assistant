from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass

_TOKEN_RE = re.compile(r"[a-zA-Z0-9_]+")
_CJK_RE = re.compile(r"[㐀-鿿]+")
_PUNCT_RE = re.compile(r"[\s\W_]+", re.UNICODE)

_CJK_STOPWORDS = {
    "什么",
    "怎么",
    "如何",
    "哪些",
    "哪个",
    "一下",
    "可以",
    "我们",
    "你们",
    "这份",
    "这些",
    "那些",
    "资料",
    "告诉",
    "请问",
    "是否",
    "有没",
    "没有",
    "这个",
    "那个",
    "以及",
    "还有",
    # 问题里的连接词、指代和“第几章”这类提问结构，本身不带主题信息，
    # 否则会被切成 "这是"、"是第" 之类的二元词，误命中无关页面。
    "这是",
    "是第",
    "第几",
    "几章",
    "哪章",
    "几节",
    "第几节",
    "章的",
    "的内",
    "内容",
    "讲一",
    "讲一下",
    "并告",
    "诉我",
    "我这",
    "我是",
    "具体",
    "需要",
    "关于",
    "进行",
    "一种",
}

_SUMMARY_INTENTS = (
    "总结",
    "概括",
    "概述",
    "概览",
    "讲了什么",
    "讲了啥",
    "主要内容",
    "核心内容",
    "梳理",
    "全文",
    "帮我理",
    "整体",
    "要点",
    "归纳",
)


@dataclass
class RetrievedChunk:
    chunk: dict
    score: float


def tokenize(text: str) -> list[str]:
    text = (text or "").lower()
    tokens: list[str] = []
    for word in _TOKEN_RE.findall(text):
        if len(word) >= 2:
            tokens.append(word)
    for run in _CJK_RE.findall(text):
        if len(run) == 1:
            # 单个汉字（“的”“了”“第”……）几乎没有检索价值，保留只会放大噪声。
            continue
        for index in range(len(run) - 1):
            bigram = run[index : index + 2]
            if bigram not in _CJK_STOPWORDS:
                tokens.append(bigram)
        if len(run) <= 8:
            tokens.append(run)
    return tokens


def normalize_for_match(text: str) -> str:
    return _PUNCT_RE.sub("", (text or "").lower())


def _is_summary_question(question: str) -> bool:
    lowered = (question or "").lower()
    return any(intent in lowered for intent in _SUMMARY_INTENTS)


def _representative_chunks(chunks: list[dict], limit: int) -> list[dict]:
    if not chunks or limit <= 0:
        return []
    groups: dict[str, list[dict]] = defaultdict(list)
    for chunk in chunks:
        groups[chunk["document_id"]].append(chunk)
    for group in groups.values():
        group.sort(key=lambda item: item["chunk_index"])

    picked: list[dict] = []
    seen: set[int] = set()

    doc_groups = list(groups.values())
    per_doc = max(1, limit // max(1, len(doc_groups)))
    for group in doc_groups:
        indices = sorted(
            {
                round(index * (len(group) - 1) / max(1, per_doc - 1))
                for index in range(per_doc)
            }
        )
        for index in indices:
            chunk = group[index]
            if id(chunk) not in seen:
                picked.append(chunk)
                seen.add(id(chunk))

    if len(picked) < limit:
        for group in doc_groups:
            for chunk in group:
                if len(picked) >= limit:
                    break
                if id(chunk) not in seen:
                    picked.append(chunk)
                    seen.add(id(chunk))
    return picked[:limit]


def _shingles(text: str, size: int = 3) -> set[str]:
    return {text[index : index + size] for index in range(max(0, len(text) - size + 1))}


def _is_near_duplicate(left: str, right: str) -> bool:
    """连续动画页的内容高度重合，只在末尾多出几行标注，按近重复处理。"""
    if not left or not right:
        return False
    shorter, longer = (left, right) if len(left) <= len(right) else (right, left)
    if len(shorter) >= int(len(longer) * 0.6) and shorter in longer:
        return True
    left_shingles = _shingles(left)
    right_shingles = _shingles(right)
    if not left_shingles or not right_shingles:
        return False
    overlap = len(left_shingles & right_shingles)
    return overlap / len(left_shingles | right_shingles) >= 0.8


def select_context(
    chunks: list[dict],
    question: str,
    *,
    top_k: int = 6,
) -> list[RetrievedChunk]:
    if not chunks:
        return []

    if _is_summary_question(question):
        return [
            RetrievedChunk(chunk=chunk, score=0.0)
            for chunk in _representative_chunks(chunks, max(top_k, 7))
        ]

    tokenized = [tokenize(chunk["content"]) for chunk in chunks]
    doc_freq: Counter = Counter()
    for tokens in tokenized:
        doc_freq.update(set(tokens))

    total = len(chunks)
    avgdl = sum(len(tokens) for tokens in tokenized) / max(1, total)
    query_tokens = tokenize(question)
    query_counts = Counter(query_tokens)
    if not query_counts:
        return [
            RetrievedChunk(chunk=chunk, score=0.0)
            for chunk in _representative_chunks(chunks, top_k)
        ]

    normalized_query = normalize_for_match(question)
    scored: list[tuple[float, dict]] = []
    k1, b = 1.5, 0.75
    for chunk, tokens in zip(chunks, tokenized):
        counts = Counter(tokens)
        dl = len(tokens)
        score = 0.0
        for term, query_weight in query_counts.items():
            tf = counts.get(term, 0)
            if not tf:
                continue
            df = doc_freq.get(term, 0)
            idf = math.log(1 + (total - df + 0.5) / (df + 0.5))
            denom = tf + k1 * (1 - b + b * dl / max(1.0, avgdl))
            score += idf * (tf * (k1 + 1) / denom) * min(2.0, 1 + math.log(query_weight))

        normalized_content = normalize_for_match(chunk["content"])
        if len(normalized_query) >= 3 and normalized_query in normalized_content:
            score += 3.5
        title_norm = normalize_for_match(chunk.get("document_title", ""))
        if title_norm and any(term in title_norm for term in query_counts if len(term) >= 2):
            score += 0.8
        location_norm = normalize_for_match(chunk.get("location", ""))
        if location_norm and any(term in location_norm for term in query_counts if len(term) >= 2):
            score += 0.4
        if score > 0:
            scored.append((score, chunk))

    scored.sort(key=lambda item: item[0], reverse=True)
    if scored:
        threshold = max(0.45, scored[0][0] * 0.22)
        scored = [item for item in scored if item[0] >= threshold]

    picked: list[RetrievedChunk] = []
    seen_content: list[str] = []
    for score, chunk in scored:
        signature = normalize_for_match(chunk["content"])
        if not signature:
            continue
        if any(_is_near_duplicate(signature, seen) for seen in seen_content):
            continue
        seen_content.append(signature)
        picked.append(RetrievedChunk(chunk=chunk, score=score))
        if len(picked) >= top_k:
            break

    if not picked:
        return [
            RetrievedChunk(chunk=chunk, score=0.0)
            for chunk in _representative_chunks(chunks, top_k)
        ]
    return picked


def is_summary_question(question: str) -> bool:
    return _is_summary_question(question)


def make_snippet(text: str, question: str, max_length: int = 380) -> str:
    text = " ".join((text or "").split())
    if len(text) <= max_length:
        return text

    terms = [term for term in tokenize(question) if len(term) >= 2]
    lowered = text.lower()
    anchor = -1
    for term in terms:
        position = lowered.find(term)
        if position >= 0:
            anchor = position
            break
    if anchor < 0:
        return text[:max_length].rstrip() + "…"

    start = max(0, anchor - max_length // 3)
    end = min(len(text), start + max_length)
    prefix = "…" if start > 0 else ""
    suffix = "…" if end < len(text) else ""
    return prefix + text[start:end].strip() + suffix
