from __future__ import annotations

import json
import logging
import math
import re
import uuid
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage

from .config import get_ai_config
from .db import database, now_iso
from .documents import get_chunks, get_documents_by_ids
from .llm import invoke_text
from .planner import (
    _clean_fragment,
    _concepts_from_sentence,
    _parse_json_object,
    get_latest_plan,
)
from .retrieval import make_snippet, normalize_for_match

logger = logging.getLogger(__name__)

MAX_NODES = 42
MAX_EDGES = 110
MAX_DEGREE = 10

NODE_TYPES = ("概念", "技术", "方法", "应用")

_SENTENCE_UNIT = re.compile(r"[\n\r]+|(?<=[。！？!?；;])\s*")
_NUMBER_PREFIX = re.compile(
    r"^(?:"
    r"[0-9０-９]{1,2}(?:\.[0-9０-９]{1,2})+"
    r"|[一二三四五六七八九十]{1,3}"
    r"|[0-9０-９]{1,2}"
    r")(?:\s*[、.．)）:：\-—]\s*|\s+)"
)
_CHAPTER_PREFIX = re.compile(
    r"^第\s*[0-9０-９一二三四五六七八九十]+\s*[章节讲课天]\s*[、.．:：\-—]?\s*"
)
_GENERIC_SUFFIX = re.compile(
    r"的(?:基本)?(?:概念|定义|理论|原理|基础|概述|简介|介绍|核心概念|基础语法|"
    r"典型应用|应用场景|格式|特点|选择|四个组成部分|组成部分|作用|区别)$"
)
_GENERIC_PREFIX = re.compile(
    r"^(?:什么是|为何|为什么|如何|怎样|掌握|理解|熟悉|了解|学会|认识|走进|深入学习)"
)
_ENTITY_RE = re.compile(
    r"([一-鿿A-Za-z0-9·\-/]{2,18})\s*[（(]\s*([A-Za-z][A-Za-z0-9 .+/&_-]{1,40})\s*[)）]"
)
_LIST_RE = re.compile(r"[（(]([^（）()]{3,70})[)）]")
_CJK_RUN = re.compile(r"[一-鿿]{2,}")
_ENGLISH_TOKEN = re.compile(r"\b[A-Za-z][A-Za-z0-9._+-]{1,24}\b")
_SENTENCE_PUNCT = re.compile(r"[。！？；;，,：:、]")

_GENERIC_NAMES = {
    "内容",
    "信息",
    "问题",
    "情况",
    "结果",
    "过程",
    "方法",
    "功能",
    "作用",
    "特点",
    "区别",
    "联系",
    "类型",
    "部分",
    "方式",
    "时候",
    "今天",
    "现在",
    "下面",
    "上面",
    "其中",
    "相关",
    "主要",
    "重要",
    "常见",
    "基本",
    "简单",
    "具体",
    "实际",
    "一般",
    "一些",
    "这个",
    "那个",
    "这些",
    "那些",
    "我们",
    "你们",
    "自己",
    "可以",
    "能够",
    "没有",
    "不是",
    "就是",
    "已经",
    "需要",
    "进行",
    "使用",
    "通过",
    "以及",
    "还有",
    "所以",
    "因为",
    "但是",
    "如果",
    "然后",
    "由于",
    "因此",
    "同时",
    "开始",
    "完成",
    "目标",
    "学习",
    "练习",
    "案例",
    "提示",
    "注意",
    "说明",
    "要求",
    "步骤",
    "示例",
    "要点",
    "回顾",
    "总结",
    "小结",
    "作业",
    "预习",
    "参考",
    "答案",
    "第天",
    "今日",
    "今日学习",
    "学习目标",
    "知识",
    "图谱",
    "数据",
    "系统",
    "技术",
    "应用",
    "理论",
    "结构",
    "原理",
    "语法",
    "操作",
    "流程",
    # 课件里高频但过于零碎的通用词，留给“物理层”“TCP”这类真正的知识点。
    "字节",
    "版本",
    "发送",
    "接收",
    "发送方",
    "接收方",
    "用户",
    "客户",
    "服务器",
    "标志",
    "填充",
    "序号",
    "首部",
    "源地址",
    "目的地址",
    "源端口",
    "目的端口",
    "基本概念",
    "概念",
    "原理",
    "理论",
    "定义",
    "概述",
    "简介",
    "基础",
    "核心概念",
    "组成部分",
    "工作",
    "分别",
    "重新",
    "继续",
    "产生",
    "发生",
    "出现",
    "存在",
    "采用",
    "具有",
    "表示",
    "包括",
    "包含",
    "属于",
    "用于",
    "基于",
    "支持",
    "提供",
    "使得",
    "目的端",
    "源端",
    "自动",
    "假定",
    "完毕",
    "以及",
    "因此",
    "从而",
    "并且",
    "或者",
    "如果",
    "但是",
    "由于",
    "例如",
    "比如",
    "此时",
    "这时",
    "之后",
    "之前",
    "以上",
    "以下",
    "之间",
    "方面",
    "角度",
}

_CODE_START = re.compile(
    r"^(?:MATCH|CREATE|MERGE|RETURN|DELETE|DETACH|SET|REMOVE|WITH|WHERE|CALL|SHOW|"
    r"DROP|SELECT|INSERT|UPDATE|FROM|ORDER|LIMIT|SKIP|OPTIONAL|UNWIND|FOREACH|UNION|"
    r"LOAD|USING|ON|AS|docker|pip|python|java|neo4j\.bat|netstat|tasklist|taskkill|"
    r"cd |curl|winget|version:|services:|ports:|environment:|volumes:|image:)\b",
    re.IGNORECASE,
)

_TECH_TOKENS = {
    "neo4j",
    "cypher",
    "auradb",
    "nebulagraph",
    "tigergraph",
    "janusgraph",
    "docker",
    "python",
    "sql",
    "jdk",
    "bolt",
    "http",
    "https",
    "api",
    "json",
    "html",
    "css",
    "vue",
    "fastapi",
    "sqlite",
    "langchain",
    "bm25",
    "faiss",
    "chroma",
    "llm",
    "rag",
    "ocr",
    "ner",
    "browser",
    "desktop",
    "docker-compose",
    "graphdatabase",
    # 计算机网络等常见课程的协议 / 技术名词
    "tcp",
    "udp",
    "ip",
    "http",
    "ftp",
    "dns",
    "smtp",
    "pop3",
    "imap",
    "dhcp",
    "arp",
    "icmp",
    "nat",
    "vpn",
    "tls",
    "ssl",
    "mac",
    "lan",
    "wan",
    "wlan",
    "wifi",
    "ethernet",
    "bgp",
    "ospf",
    "rip",
    "qos",
    "rtp",
    "sip",
    "ttl",
    "mtu",
    "cidr",
    "url",
    "uri",
    "xml",
    "p2p",
    "cdn",
    "osi",
    "iso",
    "ieee",
}

_TECH_DISPLAY = {
    "neo4j": "Neo4j",
    "cypher": "Cypher",
    "auradb": "AuraDB",
    "nebulagraph": "NebulaGraph",
    "tigergraph": "TigerGraph",
    "janusgraph": "JanusGraph",
    "docker": "Docker",
    "python": "Python",
    "sql": "SQL",
    "jdk": "JDK",
    "bolt": "Bolt",
    "http": "HTTP",
    "https": "HTTPS",
    "api": "API",
    "json": "JSON",
    "html": "HTML",
    "css": "CSS",
    "vue": "Vue",
    "fastapi": "FastAPI",
    "sqlite": "SQLite",
    "langchain": "LangChain",
    "bm25": "BM25",
    "faiss": "FAISS",
    "chroma": "Chroma",
    "llm": "LLM",
    "rag": "RAG",
    "ocr": "OCR",
    "ner": "NER",
    "browser": "Browser",
    "desktop": "Desktop",
    "docker-compose": "Docker Compose",
    "graphdatabase": "GraphDatabase",
    "tcp": "TCP",
    "udp": "UDP",
    "ip": "IP",
    "http": "HTTP",
    "ftp": "FTP",
    "dns": "DNS",
    "smtp": "SMTP",
    "pop3": "POP3",
    "imap": "IMAP",
    "dhcp": "DHCP",
    "arp": "ARP",
    "icmp": "ICMP",
    "nat": "NAT",
    "vpn": "VPN",
    "tls": "TLS",
    "ssl": "SSL",
    "mac": "MAC",
    "lan": "LAN",
    "wan": "WAN",
    "wlan": "WLAN",
    "wifi": "Wi-Fi",
    "ethernet": "Ethernet",
    "bgp": "BGP",
    "ospf": "OSPF",
    "rip": "RIP",
    "qos": "QoS",
    "rtp": "RTP",
    "sip": "SIP",
    "ttl": "TTL",
    "mtu": "MTU",
    "cidr": "CIDR",
    "url": "URL",
    "uri": "URI",
    "xml": "XML",
    "p2p": "P2P",
    "cdn": "CDN",
    "osi": "OSI",
    "iso": "ISO",
    "ieee": "IEEE",
}

_TECH_SUFFIXES = (
    "数据库",
    "引擎",
    "框架",
    "语言",
    "驱动",
    "工具",
    "平台",
    "协议",
    "端口",
    "版本",
    "服务",
    "系统",
    "接口",
    "插件",
    "容器",
)

_METHOD_HINTS = (
    "方法",
    "算法",
    "模型",
    "识别",
    "抽取",
    "检索",
    "匹配",
    "推理",
    "分类",
    "聚类",
    "分词",
    "排序",
    "聚合",
    "查询",
    "约束",
    "索引",
    "验证",
    "安装",
    "配置",
    "部署",
    "操作",
    "流程",
    "步骤",
    "增删改查",
    "拆解",
)

_APPLICATION_HINTS = (
    "应用",
    "场景",
    "搜索",
    "问答",
    "助手",
    "风控",
    "诊断",
    "推荐",
    "分析",
    "管理",
    "监控",
    "预测",
    "增强",
    "医疗",
    "金融",
    "教育",
    "电商",
)

_PAIR_RELATION_RULES: tuple[tuple[re.Pattern[str], str, float], ...] = (
    (re.compile(r"包括|包含|分为|由.{0,12}组成"), "包含", 1.35),
    (re.compile(r"基于|依赖|依靠|建立在|基础之上"), "基于", 1.3),
    (re.compile(r"用于|应用于|用来|适合|适用于"), "用于", 1.2),
    (re.compile(r"使用|采用|借助|通过"), "使用", 1.15),
    (re.compile(r"对比|相比|区别|不同于|vs\.?|versus", re.IGNORECASE), "对比", 1.2),
    (re.compile(r"提出|发明"), "提出", 1.2),
    (re.compile(r"支持"), "支持", 1.05),
    (re.compile(r"属于|是一种|是一个|是一类"), "属于", 1.25),
)
_NEGATED_RELATION = re.compile(
    r"没有|不属于|不是|并非|并未|未能|无需|不能|不会|不含|不包括|不包含|"
    r"不采用|不使用|不支持|不通过|不需要"
)
_TYPE_TAIL = re.compile(
    r"^(?:协议|技术|方法|系统|模型|层|机制|标准|服务|算法|体系结构|网络|设备)"
)

_HEADING_STOP = {
    "今日学习目标",
    "学习目标",
    "课堂练习",
    "参考答案",
    "专项案例",
    "要点回顾",
    "课后作业",
    "预习内容",
    "语法提醒",
    "安装方式",
    "对比维度",
    "常见安装问题排查表",
    "常用查询速查表",
    "本节小结",
}

_CJK_START_STOP = set(
    "的了在是有和与也就都而及或把被对从到向给按用将更为不没这那其之每各某本"
    "如何当如若则并但因所此上下里时前后可我能会要应请你他她它们一二三四五六七八九十次"
)
_CJK_END_STOP = set(
    "的了着过吗呢吧啊们种些个次条张页字天年月日点部分在是有和与也就都而及或把被"
    "对从到向给按用将更为不没这那其之每各某本如何当如若则并但因所此上下里时前后"
    "可我能会要应请你他她它们一二三四五六七八九十次"
)


class GraphError(ValueError):
    pass


@dataclass
class Candidate:
    name: str
    summary: str = ""
    location: str = ""
    score: float = 0.0
    weight: int = 0
    node_type: str = ""
    sources: list[dict] = field(default_factory=list)


def _clip(value: Any, limit: int) -> str:
    text = " ".join(str(value or "").split())
    if len(text) > limit:
        return text[: limit - 1].rstrip() + "…"
    return text


def _clean_name(value: Any) -> str:
    text = " ".join(str(value or "").split())
    text = text.strip("•●▪·-—–*#>「」『』\"'“”‘’;；，,。.、:： ")
    text = _CHAPTER_PREFIX.sub("", text)
    text = _NUMBER_PREFIX.sub("", text)
    text = _GENERIC_PREFIX.sub("", text)
    text = re.sub(r"^以.{1,10}为单位的", "", text)
    # 去掉英文释义括号，保留中文主名：知识图谱（Knowledge Graph） → 知识图谱
    text = re.sub(r"[（(][A-Za-z][^（）()]{0,50}[）)]", "", text)
    text = text.strip("•●▪·-—–*#>「」『』\"'“”‘’;；，,。.、:： ")
    for _ in range(2):
        text = _GENERIC_SUFFIX.sub("", text).strip("：:，,。；;、 ")
    if re.search(r"[一-鿿]\s+[一-鿿]", text):
        text = re.sub(r"\s+(?=[一-鿿])|(?<=[一-鿿])\s+", "", text)
    text = re.sub(r"\s{2,}", " ", text).strip()
    return _clip(text, 28)


def _name_key(name: str) -> str:
    return re.sub(r"\W+", "", (name or "").lower())


def _is_code_line(line: str) -> bool:
    value = (line or "").strip()
    if not value:
        return True
    if value.startswith(("//", "/*", "*/", "<!--", "#")):
        return True
    if _CODE_START.match(value):
        return True
    if value.count("{") + value.count("}") >= 2:
        return True
    letters = sum(1 for char in value if char.isascii() and char.isalpha())
    non_space = sum(1 for char in value if not char.isspace())
    if non_space >= 20 and letters / non_space > 0.55:
        return True
    return False


def _valid_name(name: str) -> bool:
    if not name or len(name) < 2 or len(name) > 28:
        return False
    if name in _GENERIC_NAMES:
        return False
    if re.fullmatch(r"[0-9０-９\s.、\-—/（）()]+", name):
        return False
    if _SENTENCE_PUNCT.search(name):
        return False
    if "…" in name or "→" in name:
        return False
    if name.startswith(("如图", "见图", "下表", "如表", "第 ", "第")):
        if name.startswith("第") and re.match(r"^第\s*[0-9一二三四五六七八九十]", name):
            return False
    if not re.search(r"[一-鿿]", name) and name.lower() not in _TECH_TOKENS:
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9._+-]{1,24}(?:\s+[A-Za-z][A-Za-z0-9._+-]{1,24})?", name):
            return False
        # 示意图里的 R1 / H2 / AP1 一类编号不是知识点。
        if re.fullmatch(r"[A-Za-z]{1,3}\d*", name) and not re.fullmatch(
            r"(?:IPv[46]|[245]G|Wi-?Fi\d*)", name, re.IGNORECASE
        ):
            return False
    if name.endswith(("的", "了", "和", "与", "及", "或", "是", "为", "在", "从", "到", "也", "并", "而", "则")):
        return False
    return True


def _classify_type(name: str) -> str:
    lowered = name.lower()
    compact = re.sub(r"\s+", "", lowered)
    if name.endswith("层"):
        return "概念"
    if compact in _TECH_TOKENS or any(token in compact for token in ("neo4j", "cypher", "docker", "python")):
        return "技术"
    if any(token in compact for token in _TECH_TOKENS if len(token) >= 4):
        return "技术"
    if name.endswith(_TECH_SUFFIXES):
        return "技术"
    if any(hint in name for hint in _APPLICATION_HINTS):
        return "应用"
    if any(hint in name for hint in _METHOD_HINTS):
        return "方法"
    return "概念"


def _best_sentence(name: str, chunks: list[dict], limit: int = 140) -> str:
    key = normalize_for_match(name)
    if not key:
        return ""
    best = ""
    best_score = -1.0
    for chunk in chunks:
        for unit in _SENTENCE_UNIT.split(chunk.get("content") or ""):
            sentence = " ".join(unit.split()).strip(" -#*•\t")
            if len(sentence) < 14 or len(sentence) > 260:
                continue
            if key not in normalize_for_match(sentence):
                continue
            score = 0.0
            if re.search(r"是指|指的是|定义为|是一种|包括|分为|用于|基于|属于", sentence):
                score += 3
            if 24 <= len(sentence) <= 110:
                score += 1.5
            if sentence.find(name) >= 0:
                score += 1
            if score > best_score:
                best_score = score
                best = sentence
    return _clip(best, limit)


def _make_sources(
    name: str,
    chunks: list[dict],
    doc_by_id: dict[str, dict],
    *,
    location_hint: str = "",
    limit: int = 2,
) -> list[dict]:
    key = normalize_for_match(name)
    if not key:
        return []
    scored: list[tuple[float, dict]] = []
    seen_docs: set[str] = set()
    for chunk in chunks:
        doc = doc_by_id.get(chunk["document_id"])
        if not doc:
            continue
        content_key = normalize_for_match(chunk.get("content") or "")
        title_key = normalize_for_match(doc.get("title") or "")
        location_key = normalize_for_match(chunk.get("location") or "")
        hits = content_key.count(key)
        if not hits and not (title_key and key in title_key):
            continue
        score = hits * 1.0
        if title_key and key in title_key:
            score += 2.5
        if location_hint and normalize_for_match(location_hint) == location_key:
            score += 3.0
        if len(content_key) <= 900:
            score += 0.5
        scored.append((score, chunk))

    scored.sort(key=lambda item: item[0], reverse=True)
    sources: list[dict] = []
    for _, chunk in scored:
        doc = doc_by_id.get(chunk["document_id"])
        if not doc or doc["id"] in seen_docs:
            continue
        seen_docs.add(doc["id"])
        sources.append(
            {
                "document_id": doc["id"],
                "document_title": doc["title"],
                "file_type": doc["file_type"],
                "location": chunk.get("location") or "",
                "snippet": make_snippet(chunk.get("content") or "", name, 260),
                "content": _clip(chunk.get("content") or "", 620),
            }
        )
        if len(sources) >= limit:
            break

    if not sources and location_hint:
        for chunk in chunks:
            if normalize_for_match(chunk.get("location") or "") != normalize_for_match(location_hint):
                continue
            doc = doc_by_id.get(chunk["document_id"])
            if not doc:
                continue
            sources.append(
                {
                    "document_id": doc["id"],
                    "document_title": doc["title"],
                    "file_type": doc["file_type"],
                    "location": chunk.get("location") or "",
                    "snippet": make_snippet(chunk.get("content") or "", name, 260),
                    "content": _clip(chunk.get("content") or "", 620),
                }
            )
            break
    return sources


def _collection_name(docs: list[dict]) -> str:
    if not docs:
        return ""
    first = docs[0].get("title") or ""
    prefix = re.split(r"第\s*[0-9０-９]+\s*版", first)[0]
    prefix = re.split(r"[-—–_]", prefix)[0]
    name = _clean_name(prefix)
    return name if _valid_name(name) else ""


def _document_node_name(doc: dict, collection: str) -> str:
    title = doc.get("title") or ""
    tail = re.split(r"[-—–_]", title)[-1]
    name = _clean_name(tail)
    if _valid_name(name):
        return name
    if collection and tail and len(collection) + len(tail) <= 16:
        return f"{collection}{_clean_name(tail) or tail[:6]}"
    return ""


def _document_title_candidates(docs: list[dict]) -> list[Candidate]:
    """把每一章 / 每份资料的标题变成骨架节点，避免图谱全是零碎共现词。"""
    result: list[Candidate] = []
    collection = _collection_name(docs)
    if collection:
        result.append(Candidate(name=collection, score=15.0))
    seen: set[str] = set()
    for doc in docs:
        name = _document_node_name(doc, collection)
        if not name:
            continue
        key = _name_key(name)
        if not key or key in seen:
            continue
        seen.add(key)
        result.append(Candidate(name=name, score=13.0))
    return result


def _structure_edges(docs: list[dict]) -> list[dict]:
    collection = _collection_name(docs)
    if not collection:
        return []
    result: list[dict] = []
    for candidate in _document_title_candidates(docs):
        if candidate.name == collection:
            continue
        result.append(
            {
                "source": collection,
                "target": candidate.name,
                "relation": "包含",
                "evidence": f"资料按章节组织：{candidate.name}",
                "weight": 2.8,
            }
        )
    return result


def _chapter_index_from_text(text: str) -> int | None:
    match = re.search(r"第\s*([0-9０-９]+)\s*章", text or "")
    if match:
        return int(match.group(1))
    match = re.search(r"(?<![0-9０-９])([0-9０-９]{1,2})[.．][0-9０-９]{1,2}", text or "")
    if match:
        return int(match.group(1))
    return None


def _plan_structure_edges(plan: dict | None, docs: list[dict]) -> list[dict]:
    """把每天的知识点挂到所在章节下面，形成“学科—章—知识点”的骨架。"""
    if not plan or not plan.get("days"):
        return []
    collection = _collection_name(docs)
    chapter_by_index: dict[int, str] = {}
    chapter_by_doc_id: dict[str, str] = {}
    for doc in docs:
        name = _document_node_name(doc, collection)
        if not name:
            continue
        chapter_by_doc_id[doc["id"]] = name
        index = _chapter_index_from_text(doc.get("title") or "")
        if index is not None:
            chapter_by_index.setdefault(index, name)

    result: list[dict] = []
    for day in plan.get("days") or []:
        refs = day.get("source_refs") or []
        fallback_chapter = ""
        for ref in refs:
            chapter = chapter_by_doc_id.get(ref.get("document_id") or "")
            if chapter:
                fallback_chapter = chapter
                break
        for point in day.get("knowledge_points") or []:
            name = _clean_name(point.get("concept"))
            if not _valid_name(name):
                continue
            index = _chapter_index_from_text(point.get("location") or "")
            chapter = chapter_by_index.get(index or -1, "")
            chapter = chapter or fallback_chapter
            if not chapter or _name_key(chapter) == _name_key(name):
                continue
            result.append(
                {
                    "source": chapter,
                    "target": name,
                    "relation": "包含",
                    "evidence": f"{day.get('title') or ''} · {point.get('location') or ''}".strip(" ·"),
                    "weight": 1.8,
                }
            )
    return result


def _plan_candidates(plan: dict | None) -> list[Candidate]:
    if not plan:
        return []
    days = plan.get("days") or []
    if not days:
        return []
    score = 12.0 if plan.get("generated_by") == "llm" else 9.5
    # 每天只取前几个知识点，避免长计划把整张图填满、挤掉章节骨架。
    per_day = 2 if len(days) >= 10 else 3
    result: list[Candidate] = []
    for day in days:
        for point in (day.get("knowledge_points") or [])[:per_day]:
            name = _clean_name(point.get("concept"))
            if not _valid_name(name):
                continue
            result.append(
                Candidate(
                    name=name,
                    summary=_clean_fragment(point.get("explanation"), 160),
                    location=_clip(point.get("location"), 60),
                    score=score,
                )
            )
    return result


def _heading_candidates(chunks: list[dict]) -> list[Candidate]:
    result: list[Candidate] = []
    for chunk in chunks:
        location = chunk.get("location") or ""
        content = chunk.get("content") or ""
        for raw in re.split(r"[\n\r]+", content):
            line = " ".join(raw.split()).strip(" -#*•\t")
            if not line or len(line) > 60 or _is_code_line(line):
                continue

            for match in _ENTITY_RE.finditer(line):
                name = _clean_name(match.group(1))
                if _valid_name(name):
                    result.append(
                        Candidate(
                            name=name,
                            summary=_clip(f"{name}是资料中明确定义的概念（{match.group(2).strip()}）。", 120),
                            location=location,
                            score=8.0,
                        )
                    )

            for match in _LIST_RE.finditer(line):
                inner = match.group(1)
                parts = [
                    _clean_name(part)
                    for part in re.split(r"[、,，/]", inner)
                ]
                parts = [part for part in parts if _valid_name(part)]
                if len(parts) >= 2 and all(len(part) <= 16 for part in parts):
                    for part in parts[:5]:
                        result.append(
                            Candidate(
                                name=part,
                                location=location,
                                score=6.8,
                            )
                        )

            heading = _clean_name(line)
            if not _valid_name(heading) or heading in _HEADING_STOP:
                continue
            if line.endswith(("？", "?")):
                continue
            if line.count(" ") > 2:
                continue
            if len(line) > 30:
                continue
            bonus = 5.2
            if re.match(r"^[0-9０-９]+(?:\.[0-9０-９]+)+", line):
                bonus = 8.2
            if re.search(r"定义|概念|原理|语法|流程|方法|技术|系统|模型|算法|协议|数据库|引擎|框架|应用|场景", heading):
                bonus += 0.5
            result.append(
                Candidate(name=heading, location=location, score=bonus)
            )
    return result


def _prose_text(content: str, limit: int = 2400) -> str:
    lines: list[str] = []
    used = 0
    for raw in re.split(r"[\n\r]+", content or ""):
        line = raw.strip()
        if not line or _is_code_line(line):
            continue
        lines.append(line)
        used += len(line)
        if used >= limit:
            break
    return "\n".join(lines)


def _ngram_candidates(chunks: list[dict], taken_names: set[str]) -> list[Candidate]:
    counts: Counter[str] = Counter()
    chunk_sets: dict[str, set[int]] = defaultdict(set)
    total_chars = 0
    for chunk_index, chunk in enumerate(chunks):
        text = _prose_text(chunk.get("content") or "")
        total_chars += len(text)
        for run in _CJK_RUN.findall(text):
            length = len(run)
            for size in range(2, min(6, length) + 1):
                for start in range(0, length - size + 1):
                    piece = run[start : start + size]
                    if piece[0] in _CJK_START_STOP or piece[-1] in _CJK_END_STOP:
                        continue
                    if piece in _GENERIC_NAMES:
                        continue
                    counts[piece] += 1
                    chunk_sets[piece].add(chunk_index)

    min_count = max(2, min(8, round(total_chars / 20000)))
    candidates = [
        (piece, count)
        for piece, count in counts.items()
        if count >= min_count and 2 <= len(piece) <= 8
    ]
    candidates.sort(key=lambda item: (-len(item[0]), -item[1]))

    kept: list[tuple[str, int]] = []
    taken = {normalize_for_match(name) for name in taken_names}
    for piece, count in candidates:
        if normalize_for_match(piece) in taken:
            continue
        if any(
            piece in longer and counts[longer] >= max(min_count, int(count * 0.58))
            for longer, _ in kept
        ):
            continue
        if any(piece in name and len(name) > len(piece) for name in taken):
            continue
        # “知识图谱基础”这类标题尾巴，已经有“知识图谱”节点时不再重复收录。
        if any(
            name in piece and len(name) >= 4 and len(piece) - len(name) <= 5
            for name in taken
        ):
            continue
        kept.append((piece, count))

    result: list[Candidate] = []
    for piece, count in kept:
        coverage = len(chunk_sets.get(piece, ()))
        score = min(
            11.0,
            4.5 + math.log1p(count) * 1.2 + coverage * 0.15 + min(len(piece), 6) * 0.2,
        )
        result.append(Candidate(name=piece, score=score, weight=count))
    result.sort(key=lambda item: item.score, reverse=True)
    return result[:18]


def _tech_candidates(chunks: list[dict]) -> list[Candidate]:
    counts: Counter[str] = Counter()
    display: dict[str, str] = {}
    first_chunk: dict[str, str] = {}
    for chunk in chunks:
        text = _prose_text(chunk.get("content") or "", limit=1800)
        for token in _ENGLISH_TOKEN.findall(text):
            bare = token.strip("._+-")
            if not bare:
                continue
            lowered = bare.lower()
            if lowered in _COMMON_ENGLISH:
                continue
            known = lowered in _TECH_TOKENS
            if not known and not (
                any(char.isupper() for char in bare[1:]) or bare.isupper()
            ):
                continue
            if not known and len(bare) < 3:
                continue
            # R1、AP2、H3 这类课件示意图里的设备编号不是知识点。
            if re.search(r"\d", bare) and not re.fullmatch(
                r"(?:IPv[46]|[245]G|802\.11\w*|Wi-?Fi\d*)", bare, re.IGNORECASE
            ):
                continue
            counts[lowered] += 1
            display.setdefault(lowered, _TECH_DISPLAY.get(lowered, bare))
            first_chunk.setdefault(lowered, chunk.get("location") or "")
    result: list[Candidate] = []
    for token, count in counts.items():
        if token not in _TECH_TOKENS and count < 2:
            continue
        name = display.get(token, token)
        if not _valid_name(name):
            continue
        result.append(
            Candidate(
                name=name,
                location=first_chunk.get(token, ""),
                score=(
                    8.6 + min(count, 12) * 0.12
                    if token in _TECH_TOKENS
                    else 6.2 + min(count, 12) * 0.12
                ),
                weight=count,
            )
        )
    result.sort(key=lambda item: item.score, reverse=True)
    return result[:14]


_COMMON_ENGLISH = {
    "the",
    "and",
    "for",
    "with",
    "that",
    "this",
    "from",
    "into",
    "when",
    "what",
    "which",
    "where",
    "while",
    "your",
    "you",
    "are",
    "was",
    "were",
    "will",
    "can",
    "not",
    "but",
    "all",
    "any",
    "our",
    "out",
    "use",
    "used",
    "using",
    "name",
    "type",
    "label",
    "property",
    "value",
    "node",
    "edge",
    "data",
    "database",
    "true",
    "false",
    "null",
    "http",
    "https",
    "www",
    "com",
    "html",
    "json",
    "is",
    "of",
    "to",
    "in",
    "on",
    "at",
    "by",
    "or",
    "as",
    "be",
    "it",
    "an",
    "a",
}


def _merge_candidates(candidates: list[Candidate]) -> list[Candidate]:
    merged: dict[str, Candidate] = {}
    for candidate in sorted(candidates, key=lambda item: item.score, reverse=True):
        key = _name_key(candidate.name)
        if not key:
            continue
        if key in merged:
            current = merged[key]
            if len(candidate.summary) > len(current.summary):
                current.summary = candidate.summary
            if not current.location and candidate.location:
                current.location = candidate.location
            if not current.node_type and candidate.node_type:
                current.node_type = candidate.node_type
            continue
        merged[key] = Candidate(
            name=candidate.name,
            summary=candidate.summary,
            location=candidate.location,
            score=candidate.score,
            weight=candidate.weight,
            node_type=candidate.node_type,
        )
    return list(merged.values())


def _fallback_summary(name: str, chunks: list[dict]) -> str:
    sentence = _best_sentence(name, chunks)
    if sentence:
        return sentence
    return f"资料中与「{name}」相关的知识点。"


def _local_nodes(
    *,
    plan: dict | None,
    chunks: list[dict],
    doc_by_id: dict[str, dict],
) -> list[Candidate]:
    candidates = _document_title_candidates(list(doc_by_id.values()))
    candidates.extend(_plan_candidates(plan))
    heading = _heading_candidates(chunks)
    candidates.extend(heading)

    # 从定义、包含、掌握类句子里补充概念。
    for chunk in chunks:
        for unit in _SENTENCE_UNIT.split(chunk.get("content") or ""):
            sentence = " ".join(unit.split()).strip(" -#*•\t")
            if len(sentence) < 12 or len(sentence) > 220 or _is_code_line(sentence):
                continue
            for concept in _concepts_from_sentence(sentence):
                name = _clean_name(concept)
                if _valid_name(name):
                    candidates.append(
                        Candidate(
                            name=name,
                            summary=_clip(sentence, 150),
                            location=chunk.get("location") or "",
                            score=5.8,
                        )
                    )

    taken_names = {item.name for item in candidates}
    candidates.extend(_ngram_candidates(chunks, taken_names))
    candidates.extend(_tech_candidates(chunks))
    merged = _merge_candidates(candidates)

    ranked = sorted(merged, key=lambda item: item.score, reverse=True)
    chosen: list[Candidate] = []
    for candidate in ranked:
        if not _valid_name(candidate.name):
            continue
        chosen.append(candidate)
        if len(chosen) >= MAX_NODES:
            break

    if len(chosen) < 4:
        for doc in doc_by_id.values():
            name = _clean_name(doc.get("title"))
            if _valid_name(name) and all(_name_key(name) != _name_key(c.name) for c in chosen):
                chosen.append(Candidate(name=name, score=1.0))
            if len(chosen) >= 8:
                break

    for candidate in chosen:
        if not candidate.summary:
            candidate.summary = _fallback_summary(candidate.name, chunks)
        candidate.sources = _make_sources(
            candidate.name,
            chunks,
            doc_by_id,
            location_hint=candidate.location,
        )
    return chosen


def _detect_pair_relation(
    text: str,
    pos_a: int,
    len_a: int,
    pos_b: int,
    len_b: int,
) -> tuple[str, float] | None:
    """Judge the relation using only the words between this pair of nodes.

    A sentence can mention three or four concepts, but a keyword like “属于”
    often only applies to two of them. Looking at the whole sentence creates
    edges such as “网络层 属于 TCP”; looking at the bridge keeps the direction
    and the verb attached to the actual pair.
    """
    bridge = text[pos_a + len_a : pos_b]
    if len(bridge) > 90 or _NEGATED_RELATION.search(bridge):
        return None
    tail = text[pos_b + len_b : pos_b + len_b + 12]
    cleaned = bridge.strip(" \t，,。；;：:、（）()【】[]“”\"'·-")

    if re.match(r"^由", cleaned) and tail.strip().startswith("组成"):
        return "包含", 1.3
    for pattern, label, weight in _PAIR_RELATION_RULES:
        if pattern.search(bridge):
            return label, weight
    if (
        re.match(r"^是", cleaned)
        and len(cleaned) <= 16
        and _TYPE_TAIL.match(tail.strip())
    ):
        return "属于", 1.25
    if re.match(r"^(?:的)?(?:提供|支持)", tail.strip()):
        return "提供", 1.05
    if re.match(r"^(?:首先|然后|接着|之后)", cleaned):
        return "顺序", 0.95
    if re.search(r"的区别|的区别是|相比|不同", tail):
        return "对比", 1.1
    return None


def _infer_edges(
    nodes: list[dict],
    chunks: list[dict],
    plan: dict | None,
    *,
    base_edges: list[dict] | None = None,
) -> list[dict]:
    by_key = {_name_key(node["name"]): node for node in nodes}
    node_keys = list(by_key)
    edges: dict[tuple[str, str], dict] = {}

    def add_edge(
        first: str,
        second: str,
        relation: str,
        evidence: str,
        weight: float,
        *,
        priority: int = 1,
        directed: bool = True,
    ) -> None:
        if first == second:
            return
        # 同一对知识点只保留一条边，方向取证据最强的那次出现。
        key = tuple(sorted((first, second)))
        current = edges.get(key)
        if current is None:
            edges[key] = {
                "source_key": first,
                "target_key": second,
                "relation": relation,
                "evidence": _clip(evidence, 160),
                "weight": weight,
                "priority": priority,
            }
            return
        current["weight"] += weight * 0.55
        if priority > current["priority"] or (
            priority == current["priority"] and len(evidence) < len(current["evidence"])
        ):
            current["relation"] = relation
            current["evidence"] = _clip(evidence, 160)
            current["source_key"] = first
            current["target_key"] = second
            current["priority"] = priority

    for node in nodes:
        node["_key"] = _name_key(node["name"])

    for chunk in chunks:
        for unit in _SENTENCE_UNIT.split(chunk.get("content") or ""):
            text = " ".join((unit or "").split()).strip(" -#*•\t")
            if len(text) < 6 or len(text) > 260 or _is_code_line(text):
                continue
            present: list[tuple[int, str]] = []
            for key in node_keys:
                node = by_key[key]
                name = node["name"]
                position = text.find(name)
                if position < 0:
                    continue
                if len(name) == 2 and not re.search(
                    r"是指|指的是|定义为|包括|包含|分为|用于|基于|属于|是|为|与|和|对比|区别",
                    text,
                ):
                    continue
                present.append((position, key))
            if len(present) < 2 or len(present) > 6:
                continue
            present.sort()
            for index, (position_a, key_a) in enumerate(present):
                for position_b, key_b in present[index + 1 :]:
                    name_a = by_key[key_a]["name"]
                    name_b = by_key[key_b]["name"]
                    if name_a in name_b or name_b in name_a:
                        continue
                    detected = _detect_pair_relation(
                        text,
                        position_a,
                        len(name_a),
                        position_b,
                        len(name_b),
                    )
                    if detected is None:
                        continue
                    relation, base = detected
                    specificity = 0.55 + 0.11 * min(len(name_a), len(name_b), 6)
                    proximity = 1.0 if position_b - position_a <= 70 else 0.8
                    add_edge(
                        key_a,
                        key_b,
                        relation,
                        text,
                        base * specificity * proximity,
                        priority=2,
                        directed=True,
                    )

    if plan:
        day_groups: list[list[str]] = []
        for day in plan.get("days") or []:
            keys: list[str] = []
            for point in day.get("knowledge_points") or []:
                key = _name_key(_clean_name(point.get("concept")))
                if key in by_key and key not in keys:
                    keys.append(key)
            if len(keys) >= 2:
                day_groups.append(keys)
        for keys in day_groups:
            title = ""
            for day in plan.get("days") or []:
                if any(
                    _name_key(_clean_name(point.get("concept"))) == keys[0]
                    for point in day.get("knowledge_points") or []
                ):
                    title = day.get("title") or ""
                    break
            for first, second in zip(keys, keys[1:]):
                if any(
                    first in pair and second in pair
                    for pair in edges
                ):
                    continue
                add_edge(
                    first,
                    second,
                    "同主题",
                    title or "出现在同一学习日",
                    0.32,
                    priority=0,
                    directed=False,
                )

    for edge in (base_edges or []):
        source_key = _name_key(edge.get("source", ""))
        target_key = _name_key(edge.get("target", ""))
        if source_key not in by_key or target_key not in by_key or source_key == target_key:
            continue
        relation = _clean_fragment(edge.get("relation"), 10) or "相关"
        if len(relation) > 8:
            relation = relation[:8]
        add_edge(
            source_key,
            target_key,
            relation,
            edge.get("evidence") or "",
            float(edge.get("weight") or 1.8),
            priority=3,
            directed=True,
        )

    ordered = sorted(
        edges.values(),
        key=lambda item: (item["priority"], item["weight"]),
        reverse=True,
    )
    degree: Counter[str] = Counter()
    selected: list[dict] = []
    for edge in ordered:
        if edge["relation"] == "相关" and edge["weight"] < 1.0:
            continue
        first = edge["source_key"]
        second = edge["target_key"]
        if degree[first] >= MAX_DEGREE or degree[second] >= MAX_DEGREE:
            continue
        selected.append(edge)
        degree[first] += 1
        degree[second] += 1
        if len(selected) >= MAX_EDGES:
            break

    # 让孤立的点也回到网里：优先连到同一份资料、同一页附近的高连接节点。
    def page_of(node: dict) -> int | None:
        for source in node.get("sources") or []:
            match = re.search(r"(\d+)", source.get("location") or "")
            if match:
                return int(match.group(1))
        return None

    hubs = [key for key, _ in degree.most_common()]
    connected = {key for key in degree if degree[key]}
    for key in node_keys:
        if key in connected:
            continue
        node = by_key[key]
        candidates: list[str] = []
        doc_ids = {source.get("document_id") for source in node.get("sources") or []}
        node_page = page_of(node)
        for other in node_keys:
            if other == key or not degree[other]:
                continue
            other_doc_ids = {
                source.get("document_id")
                for source in by_key[other].get("sources") or []
            }
            if doc_ids & other_doc_ids:
                candidates.append(other)
        if not candidates:
            candidates = [hub for hub in hubs if hub != key][:3]
        if not candidates:
            continue

        def closeness(item: str) -> tuple[int, int, int]:
            other = by_key[item]
            other_doc_ids = {
                source.get("document_id")
                for source in other.get("sources") or []
            }
            other_page = page_of(other)
            same_doc = 1 if doc_ids & other_doc_ids else 0
            if node_page is not None and other_page is not None:
                distance = abs(node_page - other_page)
            else:
                distance = 9999
            return (same_doc, -distance, degree[item])

        target = max(candidates, key=closeness)
        selected.append(
            {
                "source_key": key,
                "target_key": target,
                "relation": "同主题",
                "evidence": "来自同一份学习资料",
                "weight": 0.3,
                "priority": 0,
            }
        )
        degree[key] += 1
        degree[target] += 1
    return selected


def _edge_dicts(edges: list[dict], nodes: list[dict]) -> list[dict]:
    index = {node["_key"]: node["id"] for node in nodes}
    result: list[dict] = []
    for edge in edges:
        source = index.get(edge["source_key"])
        target = index.get(edge["target_key"])
        if not source or not target:
            continue
        result.append(
            {
                "id": f"e{len(result) + 1}",
                "source": source,
                "target": target,
                "relation": edge["relation"],
                "evidence": edge.get("evidence") or "",
                "weight": round(float(edge.get("weight") or 1.0), 2),
            }
        )
    return result


def _assemble_graph(
    *,
    nodes: list[Candidate],
    edges: list[dict],
    docs: list[dict],
    title: str = "",
    overview: str = "",
    generated_by: str = "local",
) -> dict:
    if edges:
        linked = {
            key
            for edge in edges
            for key in (edge.get("source_key"), edge.get("target_key"))
            if key
        }
        trimmed = [
            candidate
            for candidate in nodes
            if _name_key(candidate.name) in linked or candidate.score >= 9.5
        ]
        if len(trimmed) >= 4:
            nodes = trimmed

    node_payload: list[dict] = []
    for index, candidate in enumerate(nodes):
        node_type = candidate.node_type or _classify_type(candidate.name)
        node_payload.append(
            {
                "id": f"n{index + 1}",
                "name": candidate.name,
                "type": node_type,
                "summary": _clip(candidate.summary, 180),
                "sources": candidate.sources[:2],
                "_key": _name_key(candidate.name),
            }
        )

    edge_payload = _edge_dicts(edges, node_payload)
    if not title:
        if len(docs) == 1:
            title = f"《{_clip(docs[0]['title'], 40)}》知识图谱"
        else:
            title = f"{len(docs)} 份资料的知识图谱"
    total_chars = sum(int(doc.get("char_count") or 0) for doc in docs)
    if not overview:
        overview = (
            f"从 {len(docs)} 份资料、约 {total_chars:,} 字中抽出 "
            f"{len(node_payload)} 个知识点与 {len(edge_payload)} 条关系。"
            "连线来自资料中的定义、包含、应用与共现线索，可点击知识点查看原文。"
        )

    degree: Counter[str] = Counter()
    for edge in edge_payload:
        degree[edge["source"]] += 1
        degree[edge["target"]] += 1
    for node in node_payload:
        node["degree"] = degree.get(node["id"], 0)
        node.pop("_key", None)

    return {
        "title": title,
        "overview": overview,
        "generated_by": generated_by,
        "source_doc_ids": [doc["id"] for doc in docs],
        "nodes": node_payload,
        "edges": edge_payload,
        "stats": {
            "nodes": len(node_payload),
            "edges": len(edge_payload),
            "documents": len(docs),
            "chars": total_chars,
        },
        "version": 1,
    }


def _build_local_graph(
    *,
    project_id: str,
    docs: list[dict],
    chunks: list[dict],
) -> dict:
    doc_by_id = {doc["id"]: doc for doc in docs}
    plan = get_latest_plan(project_id)
    candidates = _local_nodes(plan=plan, chunks=chunks, doc_by_id=doc_by_id)
    if not candidates:
        raise GraphError("资料中暂时没有可识别的知识点，请换一份内容更完整的资料。")
    provisional = [
        {"name": item.name, "sources": item.sources} for item in candidates
    ]
    for index, item in enumerate(provisional, 1):
        item["id"] = f"n{index}"
    edges = _infer_edges(
        provisional,
        chunks,
        plan,
        base_edges=_structure_edges(docs) + _plan_structure_edges(plan, docs),
    )
    return _assemble_graph(
        nodes=candidates,
        edges=edges,
        docs=docs,
        generated_by="local",
    )


def _sample_material(docs: list[dict], chunks: list[dict], *, limit_chars: int = 18000) -> str:
    groups: dict[str, list[dict]] = defaultdict(list)
    for chunk in chunks:
        groups[chunk["document_id"]].append(chunk)
    for group in groups.values():
        group.sort(key=lambda item: item["chunk_index"])

    blocks: list[str] = []
    used = 0
    per_doc = max(3, min(10, limit_chars // max(1, len(docs)) // 700))
    for doc in docs:
        group = groups.get(doc["id"], [])
        if not group:
            continue
        if len(group) <= per_doc:
            picked = group
        else:
            picked = [
                group[round(index * (len(group) - 1) / max(1, per_doc - 1))]
                for index in range(per_doc)
            ]
        for chunk in picked:
            content = _clip((chunk.get("content") or "").replace("\n", " "), 900)
            piece = f"- 《{_clip(doc['title'], 34)}》·{chunk.get('location') or '正文'}：{content}"
            if used + len(piece) > limit_chars:
                break
            blocks.append(piece)
            used += len(piece) + 1
        if used >= limit_chars:
            break
    return "\n".join(blocks)


def _merge_ai_graph(
    base_graph: dict,
    raw: dict,
    docs: list[dict],
    chunks: list[dict],
) -> dict | None:
    """在本地骨架上叠加 AI 补充的节点与关系，保证主干稳定、细节由模型增强。"""
    base_nodes = base_graph.get("nodes") or []
    if not base_nodes:
        return None
    doc_by_id = {doc["id"]: doc for doc in docs}
    candidates: list[Candidate] = []
    by_key: dict[str, Candidate] = {}
    for node in base_nodes:
        name = _clean_name(node.get("name"))
        if not name:
            continue
        candidate = Candidate(
            name=name,
            summary=node.get("summary") or "",
            score=14.0,
            node_type=node.get("type") or "",
            sources=node.get("sources") or [],
        )
        candidates.append(candidate)
        by_key[_name_key(name)] = candidate

    extra_payload: dict[str, dict] = {}
    for item in raw.get("nodes") or []:
        if not isinstance(item, dict):
            continue
        name = _clean_name(item.get("name") or item.get("concept"))
        if not _valid_name(name):
            continue
        key = _name_key(name)
        node_type = str(item.get("type") or "").strip()
        if node_type not in NODE_TYPES:
            node_type = ""
        summary = _clean_fragment(
            item.get("summary") or item.get("explanation"), 180
        )
        current = by_key.get(key)
        if current is not None:
            if summary and (
                len(summary) > len(current.summary)
                or current.summary.startswith("资料中与")
            ):
                current.summary = summary
            if node_type:
                current.node_type = node_type
            continue
        if key not in extra_payload:
            extra_payload[key] = {
                "name": name,
                "summary": summary,
                "type": node_type,
                "location": _clip(item.get("location"), 60),
            }

    def resolve(value: Any) -> str | None:
        key = _name_key(_clean_name(value))
        if key in by_key or key in extra_payload:
            return key
        return None

    ai_edges: list[tuple[str, str, str, str]] = []
    extra_hits: Counter[str] = Counter()
    for item in raw.get("edges") or []:
        if not isinstance(item, dict):
            continue
        source_key = resolve(item.get("source"))
        target_key = resolve(item.get("target"))
        if not source_key or not target_key or source_key == target_key:
            continue
        relation = _clean_fragment(item.get("relation"), 12) or "相关"
        if len(relation) > 8:
            relation = relation[:8]
        evidence = _clean_fragment(item.get("evidence"), 140)
        # Keep AI edges anchored to the quoted material. Without this check a
        # model can attach unrelated concepts with a plausible-looking verb.
        evidence_key = normalize_for_match(evidence)
        if not evidence or (
            source_key not in evidence_key and target_key not in evidence_key
        ):
            continue
        ai_edges.append((source_key, target_key, relation, evidence))
        if source_key not in by_key:
            extra_hits[source_key] += 1
        if target_key not in by_key:
            extra_hits[target_key] += 1

    # 只吸收与已有节点真正相连的少量新概念，避免模型把图谱带偏。
    selected_extras = [
        key for key, _ in extra_hits.most_common() if key in extra_payload
    ][:6]
    for key in selected_extras:
        payload = extra_payload[key]
        candidate = Candidate(
            name=payload["name"],
            summary=payload["summary"],
            location=payload["location"],
            score=9.0,
            node_type=payload["type"],
        )
        candidate.sources = _make_sources(
            candidate.name,
            chunks,
            doc_by_id,
            location_hint=candidate.location,
        )
        if not candidate.summary:
            candidate.summary = _fallback_summary(candidate.name, chunks)
        by_key[key] = candidate
        candidates.append(candidate)

    if not ai_edges and not selected_extras:
        return None

    id_to_key = {
        node["id"]: _name_key(node.get("name"))
        for node in base_nodes
        if node.get("id")
    }
    edge_map: dict[tuple[str, str], dict] = {}
    for edge in base_graph.get("edges") or []:
        source_key = id_to_key.get(edge.get("source"))
        target_key = id_to_key.get(edge.get("target"))
        if not source_key or not target_key or source_key == target_key:
            continue
        edge_map[tuple(sorted((source_key, target_key)))] = {
            "source_key": source_key,
            "target_key": target_key,
            "relation": edge.get("relation") or "相关",
            "evidence": edge.get("evidence") or "",
            "weight": float(edge.get("weight") or 1.0),
            "priority": 3,
        }

    for source_key, target_key, relation, evidence in ai_edges:
        if source_key not in by_key or target_key not in by_key:
            continue
        pair = tuple(sorted((source_key, target_key)))
        existing = edge_map.get(pair)
        edge_map[pair] = {
            "source_key": source_key,
            "target_key": target_key,
            "relation": relation,
            "evidence": evidence or (existing or {}).get("evidence", ""),
            "weight": max(2.0, (existing or {}).get("weight", 0.0)),
            "priority": 4,
        }

    edges = list(edge_map.values())
    if len(edges) < 3:
        return None
    return _assemble_graph(
        nodes=candidates,
        edges=edges,
        docs=docs,
        title=_clip(raw.get("title"), 60) or base_graph.get("title", ""),
        overview=_clip(raw.get("overview"), 200) or base_graph.get("overview", ""),
        generated_by="llm",
    )


def _ai_graph(
    *,
    docs: list[dict],
    chunks: list[dict],
    plan: dict | None,
    base_graph: dict | None = None,
) -> dict | None:
    config = get_ai_config()
    if not config.configured:
        return None
    material = _sample_material(docs, chunks)
    if not material:
        return None

    plan_hint = ""
    if plan:
        lines: list[str] = []
        for day in (plan.get("days") or [])[:20]:
            for point in (day.get("knowledge_points") or [])[:4]:
                concept = _clean_name(point.get("concept"))
                if concept:
                    lines.append(f"- {concept}：{_clip(point.get('explanation'), 70)}")
        if lines:
            plan_hint = "\n".join(lines[:32])

    base_hint = ""
    if base_graph:
        base_hint = "、".join(
            str(node.get("name") or "")
            for node in base_graph.get("nodes") or []
            if node.get("name")
        )

    system = (
        "你是一位知识图谱构建专家，擅长从中文学习资料中抽取概念与关系。"
        "你只能依据用户给出的资料片段，不编造资料之外的实体。"
        "必须只输出合法 JSON，不要输出 Markdown 代码围栏、解释或前后缀。"
    )
    human = f"""
请根据下面的资料片段，构建一张帮助学习者理解的知识图谱。

【资料概况】
{chr(10).join(f"- 《{_clip(doc['title'], 40)}》（约 {doc['char_count']:,} 字）" for doc in docs)}

【已有的学习计划知识点】
{plan_hint or "（暂无）"}

【本地抽取出的图谱节点（优先复用，不要改名）】
{base_hint or "（暂无）"}

【资料片段】
{material}

【构建规则】
1. 输出 20–36 个真正重要的知识点。上面“本地抽取出的图谱节点”请优先原样复用，只补充 4–8 个确实缺失的重要节点，不要添加细枝末节。
2. 节点 name 控制在 2–16 字，必须是名词或名词短语；不要使用整句话、页码、代码片段。
3. type 只能取：概念、技术、方法、应用。
4. summary 用 25–70 字说明它是什么、有什么用或容易混淆之处，只能依据资料。
5. location 填该知识点最直接的出处，例如“第 4 页”“第 2 节”“幻灯片 6”。
6. 建立 12–45 条关系。relation 用 2–6 字的中文动词或介词，例如：包含、属于、基于、用于、提出、对比、前置。
7. source 与 target 必须与某个节点的 name 完全一致；优先把新节点连到已有节点上。
8. 关系必须有资料依据，evidence 摘录一句能支撑该关系的原文（不超过 80 字）。
9. 不要输出重复节点，也不要把同一个概念拆成多个同义节点。
10. 章节骨架（如物理层、网络层、运输层、应用层）必须保留，并让具体知识点挂在对应章节下。

【输出 JSON】
{{
  "title": "整张知识图谱的标题（不超过 36 字）",
  "overview": "图谱总览（不超过 120 字）",
  "nodes": [
    {{"name": "知识点名称", "type": "概念", "summary": "25–70 字说明", "location": "第 X 页"}}
  ],
  "edges": [
    {{"source": "知识点 A", "target": "知识点 B", "relation": "包含", "evidence": "原文依据"}}
  ]
}}
""".strip()

    try:
        text = invoke_text(
            [SystemMessage(content=system), HumanMessage(content=human)], config
        )
        raw = _parse_json_object(text)
    except Exception as exc:
        logger.warning("Knowledge graph AI extraction failed: %s", exc)
        return None

    if base_graph:
        return _merge_ai_graph(base_graph, raw, docs, chunks)

    raw_nodes = raw.get("nodes")
    if not isinstance(raw_nodes, list):
        return None

    candidates: list[Candidate] = []
    for item in raw_nodes[:40]:
        if not isinstance(item, dict):
            continue
        name = _clean_name(item.get("name") or item.get("concept"))
        if not _valid_name(name):
            continue
        node_type = str(item.get("type") or "").strip()
        if node_type not in NODE_TYPES:
            node_type = ""
        candidates.append(
            Candidate(
                name=name,
                summary=_clean_fragment(
                    item.get("summary") or item.get("explanation"), 180
                ),
                location=_clip(item.get("location"), 60),
                score=10.0,
                weight=1,
                node_type=node_type,
            )
        )
    candidates = _merge_candidates(candidates)
    if len(candidates) < 5:
        logger.warning("AI graph returned too few usable nodes")
        return None

    doc_by_id = {doc["id"]: doc for doc in docs}
    for candidate in candidates:
        candidate.sources = _make_sources(
            candidate.name,
            chunks,
            doc_by_id,
            location_hint=candidate.location,
        )
        if not candidate.summary:
            candidate.summary = _fallback_summary(candidate.name, chunks)

    raw_edges: list[dict] = []
    for item in raw.get("edges") or []:
        if not isinstance(item, dict):
            continue
        raw_edges.append(item)

    provisional = [
        {"name": item.name, "sources": item.sources} for item in candidates
    ]
    for index, item in enumerate(provisional, 1):
        item["id"] = f"n{index}"
    edges = _infer_edges(
        provisional,
        chunks,
        plan,
        base_edges=(
            _structure_edges(docs)
            + _plan_structure_edges(plan, docs)
            + raw_edges
        ),
    )
    if len(edges) < 3:
        logger.warning("AI graph returned too few usable edges")
        return None

    return _assemble_graph(
        nodes=candidates,
        edges=edges,
        docs=docs,
        title=_clip(raw.get("title"), 60),
        overview=_clip(raw.get("overview"), 200),
        generated_by="llm",
    )


def _save_graph(graph: dict, project_id: str) -> dict:
    graph_id = uuid.uuid4().hex
    created_at = now_iso()
    graph["id"] = graph_id
    graph["project_id"] = project_id
    graph["created_at"] = created_at
    with database() as conn:
        conn.execute(
            "DELETE FROM knowledge_graphs WHERE project_id = ?", (project_id,)
        )
        conn.execute(
            """
            INSERT INTO knowledge_graphs (
                id, project_id, title, generated_by, source_doc_ids,
                graph_json, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                graph_id,
                project_id,
                graph["title"],
                graph["generated_by"],
                json.dumps(graph["source_doc_ids"], ensure_ascii=False),
                json.dumps(graph, ensure_ascii=False),
                created_at,
                created_at,
            ),
        )
        conn.execute(
            "UPDATE projects SET updated_at = ? WHERE id = ?",
            (created_at, project_id),
        )
    return graph


def generate_graph(
    *,
    project_id: str,
    document_ids: list[str] | None = None,
) -> dict:
    docs = get_documents_by_ids(document_ids, project_id)
    if not docs:
        raise GraphError("请先上传至少一份资料，再生成知识图谱。")
    docs = sorted(docs, key=lambda item: (item["created_at"], item["id"]))
    chunks = get_chunks([doc["id"] for doc in docs])
    if not chunks:
        raise GraphError("资料中还没有可用文本，无法构建知识图谱。")

    plan = get_latest_plan(project_id)
    graph = _build_local_graph(project_id=project_id, docs=docs, chunks=chunks)
    if get_ai_config().configured:
        enhanced = _ai_graph(
            docs=docs,
            chunks=chunks,
            plan=plan,
            base_graph=graph,
        )
        if enhanced is not None:
            graph = enhanced
    return _save_graph(graph, project_id)


def get_graph_state(project_id: str) -> dict:
    with database() as conn:
        row = conn.execute(
            "SELECT graph_json FROM knowledge_graphs WHERE project_id = ? "
            "ORDER BY updated_at DESC LIMIT 1",
            (project_id,),
        ).fetchone()
        current_ids = {
            item["id"]
            for item in conn.execute(
                "SELECT id FROM documents WHERE project_id = ?", (project_id,)
            ).fetchall()
        }
    if not row:
        return {"graph": None, "stale": False}
    try:
        graph = json.loads(row["graph_json"])
    except json.JSONDecodeError:
        return {"graph": None, "stale": False}
    if not isinstance(graph, dict):
        return {"graph": None, "stale": False}

    source_ids = set(graph.get("source_doc_ids") or [])
    stale = bool(current_ids) and source_ids != current_ids
    return {"graph": graph, "stale": stale}
