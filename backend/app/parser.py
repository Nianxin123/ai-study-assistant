from __future__ import annotations

import math
import re
from dataclasses import dataclass
from pathlib import Path

from docx import Document
from pypdf import PdfReader
from pptx import Presentation

from .config import SUPPORTED_EXTENSIONS


class ParseError(Exception):
    """Raised when a file cannot be turned into usable text."""


@dataclass
class Section:
    location: str
    text: str
    order: int


@dataclass
class ParsedDocument:
    title: str
    file_type: str
    sections: list[Section]
    page_count: int
    char_count: int


def _normalize_text(value: str) -> str:
    value = value.replace("\x00", "").replace("\r\n", "\n").replace("\r", "\n")
    value = value.replace(" ", " ").replace("�", "")
    lines = [line.rstrip() for line in value.split("\n")]
    text = "\n".join(lines)
    text = re.sub(r"\n{4,}", "\n\n\n", text)
    return text.strip()


# Office 在用户没有填写标题时会写入这些默认值，它们不能当作资料标题。
_GENERIC_TITLE_RE = re.compile(
    r"^(?:powerpoint\s*(?:presentation|演示文稿)?|presentation|演示文稿|"
    r"幻灯片|slide|untitled|无标题)\s*\d*$",
    re.IGNORECASE,
)


def _usable_title(raw: str | None, fallback: str) -> str:
    if not raw:
        return fallback
    title = " ".join(str(raw).strip().split())
    if not title:
        return fallback
    title = re.sub(r"^microsoft (word|powerpoint)\s*-\s*", "", title, flags=re.I)
    title = title.strip()
    if not title or _GENERIC_TITLE_RE.match(title):
        return fallback
    return title[:120] or fallback


def _fallback_title(path: Path) -> str:
    stem = path.stem
    stem = re.sub(r"^[0-9a-f]{32}_?", "", stem)
    return stem.strip() or "未命名资料"


def _append_section(sections: list[Section], location: str, pieces: list[str]) -> None:
    text = _normalize_text("\n".join(pieces))
    if not text:
        return
    sections.append(Section(location=location, text=text, order=len(sections)))


def _split_plain_text(
    text: str,
    *,
    location_prefix: str,
    max_chars: int = 3200,
) -> list[Section]:
    """Split text on markdown headings / chapter markers, then cap each section."""
    lines = text.split("\n")
    groups: list[tuple[str, list[str]]] = []
    current_title = ""
    current_lines: list[str] = []

    def flush() -> None:
        if any(line.strip() for line in current_lines):
            groups.append((current_title, current_lines.copy()))

    heading_pattern = re.compile(
        r"^\s*(#{1,6}\s+.+|第[一二三四五六七八九十百0-9]+[章节篇部].*|"
        r"chapter\s+\d+.*|part\s+\d+.*)$",
        re.IGNORECASE,
    )
    for line in lines:
        if heading_pattern.match(line) and len(line.strip()) <= 100:
            flush()
            current_title = line.strip().lstrip("#").strip()
            current_lines = [line]
        else:
            current_lines.append(line)
    flush()

    sections: list[Section] = []
    for group_title, group_lines in groups:
        chunk: list[str] = []
        chunk_len = 0
        part = 1
        for line in group_lines:
            if chunk and chunk_len + len(line) > max_chars:
                location = (
                    f"{group_title} · {part}"
                    if group_title
                    else f"{location_prefix} {len(sections) + 1}"
                )
                _append_section(sections, location, chunk)
                chunk = []
                chunk_len = 0
                part += 1
            chunk.append(line)
            chunk_len += len(line) + 1
        if chunk:
            location = (
                f"{group_title} · {part}" if group_title else f"{location_prefix} {len(sections) + 1}"
            )
            _append_section(sections, location, chunk)
    return sections


def _parse_pdf(path: Path, fallback_title: str) -> ParsedDocument:
    try:
        reader = PdfReader(str(path))
    except Exception as exc:  # pypdf raises a variety of errors
        raise ParseError("PDF 文件无法读取，可能已损坏或受到密码保护。") from exc

    if reader.is_encrypted:
        try:
            reader.decrypt("")
        except Exception as exc:
            raise ParseError("这份 PDF 已加密，暂时无法解析。") from exc

    metadata = reader.metadata or {}
    title = _usable_title(getattr(metadata, "title", None), fallback_title)
    sections: list[Section] = []
    for index, page in enumerate(reader.pages, start=1):
        try:
            raw = page.extract_text() or ""
        except Exception:
            raw = ""
        text = _normalize_text(raw)
        if text:
            _append_section(sections, f"第 {index} 页", [text])

    if not sections:
        raise ParseError("这份 PDF 没有可提取的文字，可能是扫描版或纯图片文件。")

    return ParsedDocument(
        title=title,
        file_type="pdf",
        sections=sections,
        page_count=len(reader.pages),
        char_count=sum(len(section.text) for section in sections),
    )


def _is_heading(paragraph) -> bool:
    style_name = (getattr(paragraph.style, "name", "") or "").strip().lower()
    return (
        style_name == "title"
        or style_name.startswith("heading")
        or style_name.startswith("标题")
        or style_name.startswith("副标题")
        or style_name.startswith("subtitle")
    )


def _parse_docx(path: Path, fallback_title: str) -> ParsedDocument:
    try:
        document = Document(str(path))
    except Exception as exc:
        raise ParseError("Word 文件无法读取，可能已损坏。") from exc

    title = _usable_title(
        getattr(document.core_properties, "title", None), fallback_title
    )

    sections: list[Section] = []
    heading = ""
    heading_no = 0
    buffer: list[str] = []

    def flush() -> None:
        nonlocal buffer, heading, heading_no
        if not any(item.strip() for item in buffer):
            buffer = []
            return
        heading_no += 1
        location = f"第 {heading_no} 节 · {heading}" if heading else f"第 {heading_no} 节"
        for part in _split_plain_text(
            "\n".join(buffer), location_prefix="段落", max_chars=3200
        ) or [Section(location, "", 0)]:
            if not part.text:
                _append_section(sections, location, buffer)
            else:
                # Keep the heading-aware location from this group.
                _append_section(
                    sections,
                    location if part.order == 0 else f"{location}（续）",
                    [part.text],
                )
        buffer = []

    for paragraph in document.paragraphs:
        text = _normalize_text(paragraph.text)
        if not text:
            continue
        if _is_heading(paragraph):
            flush()
            heading = text[:100]
        else:
            buffer.append(text)
    flush()

    if document.tables:
        table_lines: list[str] = []
        for table in document.tables:
            for row in table.rows:
                cells = [_normalize_text(cell.text) for cell in row.cells]
                cells = [cell for cell in cells if cell]
                if cells:
                    table_lines.append(" | ".join(cells))
        if table_lines:
            _append_section(sections, "文档表格", table_lines)

    if not sections:
        raise ParseError("Word 文档中没有提取到可用文字。")

    char_count = sum(len(section.text) for section in sections)
    return ParsedDocument(
        title=title,
        file_type="docx",
        sections=sections,
        page_count=max(1, math.ceil(char_count / 1800)),
        char_count=char_count,
    )


def _shape_texts(shape) -> list[str]:
    texts: list[str] = []
    try:
        if getattr(shape, "has_text_frame", False):
            for paragraph in shape.text_frame.paragraphs:
                text = _normalize_text(paragraph.text)
                if text:
                    texts.append(text)
        if getattr(shape, "has_table", False):
            for row in shape.table.rows:
                cells = [_normalize_text(cell.text) for cell in row.cells]
                cells = [cell for cell in cells if cell]
                if cells:
                    texts.append(" | ".join(cells))
        if hasattr(shape, "shapes"):
            for child in shape.shapes:
                texts.extend(_shape_texts(child))
    except Exception:
        pass
    return texts


def _slide_signature(text: str) -> str:
    return re.sub(r"[\s\W_]+", "", text.lower(), flags=re.UNICODE)


def _parse_pptx(path: Path, fallback_title: str) -> ParsedDocument:
    try:
        presentation = Presentation(str(path))
    except Exception as exc:
        raise ParseError("PowerPoint 文件无法读取，可能已损坏。") from exc

    title = _usable_title(
        getattr(presentation.core_properties, "title", None), fallback_title
    )

    # 很多课件把同一页的动画拆成多张幻灯片，后一页只是在前一页基础上多出几行字。
    # 先收集逐页文本，再把这种“渐进式”页面合并成一条，避免同一段内容被重复索引。
    slides: list[dict] = []
    slide_count = len(presentation.slides)
    for index, slide in enumerate(presentation.slides, start=1):
        texts: list[str] = []
        slide_title = ""
        try:
            if slide.shapes.title is not None:
                slide_title = _normalize_text(slide.shapes.title.text)
        except Exception:
            slide_title = ""
        for shape in slide.shapes:
            texts.extend(_shape_texts(shape))
        # Remove repeated title, preserving reading content.
        deduped: list[str] = []
        seen: set[str] = set()
        for item in texts:
            key = item.strip()
            if not key or key in seen:
                continue
            seen.add(key)
            deduped.append(item)
        if not deduped:
            continue

        text = "\n".join(deduped)
        signature = _slide_signature(text)
        if slides:
            previous = slides[-1]
            previous_signature = _slide_signature(previous["text"])
            if signature and previous_signature and (
                signature == previous_signature
                or signature.startswith(previous_signature)
                or previous_signature.startswith(signature)
            ):
                if len(signature) > len(previous_signature):
                    previous["text"] = text
                previous["end"] = index
                continue
        slides.append(
            {"start": index, "end": index, "title": slide_title, "text": text}
        )

    sections: list[Section] = []
    for item in slides:
        if item["start"] == item["end"]:
            location = f"幻灯片 {item['start']}"
        else:
            location = f"幻灯片 {item['start']}–{item['end']}"
        if item["title"]:
            location += f" · {item['title'][:80]}"
        _append_section(sections, location, [item["text"]])

    if not sections:
        raise ParseError("PowerPoint 中没有提取到可用文字。")

    char_count = sum(len(section.text) for section in sections)
    return ParsedDocument(
        title=title,
        file_type="pptx",
        sections=sections,
        page_count=slide_count,
        char_count=char_count,
    )


def _read_text_file(path: Path) -> str:
    raw = path.read_bytes()
    for encoding in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise ParseError("文本文件编码无法识别，请另存为 UTF-8 后重试。")


def _parse_text(path: Path, fallback_title: str, file_type: str) -> ParsedDocument:
    text = _normalize_text(_read_text_file(path))
    if not text:
        raise ParseError("文件内容为空。")
    sections = _split_plain_text(text, location_prefix="段落")
    if not sections:
        raise ParseError("文件中没有提取到可用文字。")
    char_count = sum(len(section.text) for section in sections)
    return ParsedDocument(
        title=fallback_title,
        file_type=file_type,
        sections=sections,
        page_count=max(1, math.ceil(char_count / 1800)),
        char_count=char_count,
    )


def parse_document(path: Path, original_name: str) -> ParsedDocument:
    suffix = Path(original_name).suffix.lower()
    if suffix not in SUPPORTED_EXTENSIONS:
        raise ParseError(
            f"暂不支持 {suffix or '该'} 格式，请上传 {SUPPORTED_EXTENSIONS_TEXT}。"
        )
    fallback_title = _fallback_title(Path(original_name))
    file_type = SUPPORTED_EXTENSIONS[suffix]
    try:
        if file_type == "pdf":
            return _parse_pdf(path, fallback_title)
        if file_type == "docx":
            return _parse_docx(path, fallback_title)
        if file_type == "pptx":
            return _parse_pptx(path, fallback_title)
        return _parse_text(path, fallback_title, file_type)
    except ParseError:
        raise
    except Exception as exc:
        raise ParseError(f"解析文件时出现错误：{exc}") from exc


SUPPORTED_EXTENSIONS_TEXT = "PDF、Word (.docx)、PowerPoint (.pptx)、TXT 或 Markdown"
