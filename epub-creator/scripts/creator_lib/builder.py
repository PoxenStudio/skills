"""将 JSON 项目或 Markdown 内容生成 EPUB。"""

import html
import json
import logging
import os
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path

import markdown
from ebooklib import epub
from lxml import html as lxml_html

from .errors import CreatorError, ParamsError

LOG = logging.getLogger("epub_creator")

LANGUAGE_RE = re.compile(r"^[A-Za-z]{2,8}(?:-[A-Za-z0-9]{2,8})*$")
HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
FENCE_RE = re.compile(r"^(`{3,}|~{3,})")
IMAGE_TYPES = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".svg": "image/svg+xml",
}


def _read_text(path, label="文件"):
    target = Path(path)
    if not target.is_file():
        raise CreatorError(f"{label}不存在: {target}", "epub.not_found")
    try:
        return target.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise CreatorError(f"{label}读取失败: {exc}", "epub.invalid") from exc


def detect_image(data, suffix):
    if data.startswith(b"\xff\xd8\xff"):
        return ".jpg", "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png", "image/png"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return ".gif", "image/gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp", "image/webp"
    if data[:500].lstrip().startswith(b"<svg") or b"<svg" in data[:500].lower():
        return ".svg", "image/svg+xml"
    ext = Path(suffix).suffix.lower()
    if ext in IMAGE_TYPES:
        return (".jpg" if ext == ".jpeg" else ext), IMAGE_TYPES[ext]
    raise CreatorError("无法识别封面格式，支持 JPG/PNG/GIF/WEBP/SVG", "epub.invalid")


def _fail(error_cls, message, code="epub.invalid"):
    if error_cls is ParamsError:
        raise error_cls(message)
    raise error_cls(message, code)


def _string_list(value, label, error_cls):
    if value is None:
        return []
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        _fail(error_cls, f"{label} 必须是字符串或字符串数组")
    return [item.strip() for item in value if item.strip()]


def _optional_string(meta, key, label, error_cls):
    value = meta.get(key)
    if value is None:
        return ""
    if not isinstance(value, str):
        _fail(error_cls, f"{label} 必须是字符串")
    return value.strip()


def _validate_language(value, error_cls, label):
    value = (value or "").strip()
    if not value or not LANGUAGE_RE.match(value):
        _fail(error_cls, f"{label} 格式非法: {value or '(空)'}")
    return value


def _resolve_path(base_dir, value):
    path = Path(value).expanduser()
    if not path.is_absolute():
        path = base_dir / path
    return path.resolve()


def _strip_markdown_inline(text):
    text = re.sub(r"!\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"`([^`]*)`", r"\1", text)
    text = re.sub(r"(\*\*|__)(.*?)\1", r"\2", text)
    text = re.sub(r"(\*|_)(.*?)\1", r"\2", text)
    text = re.sub(r"~~(.*?)~~", r"\1", text)
    return re.sub(r"\s+", " ", text).strip()


def split_markdown_chapters(text, level, book_title, language):
    lines = text.splitlines(keepends=True)
    raw_chapters = []
    current_title = None
    current_lines = []
    saw_heading = False

    def flush():
        nonlocal current_title, current_lines
        content = "".join(current_lines)
        if current_title is not None:
            raw_chapters.append((current_title, content))
        elif content.strip():
            if saw_heading:
                preamble_title = "前言" if language.lower().startswith("zh") else "Preface"
            else:
                preamble_title = book_title
            raw_chapters.append((preamble_title, content))
        current_title = None
        current_lines = []

    in_fence = False
    fence_char = ""
    for line in lines:
        stripped = line.lstrip()
        fence_match = FENCE_RE.match(stripped)
        if fence_match:
            marker = fence_match.group(1)
            if not in_fence:
                in_fence = True
                fence_char = marker[0]
            elif marker[0] == fence_char:
                in_fence = False
                fence_char = ""
            current_lines.append(line)
            continue
        if not in_fence:
            match = HEADING_RE.match(line.rstrip("\r\n"))
            if match and len(match.group(1)) == level:
                saw_heading = True
                flush()
                current_title = _strip_markdown_inline(match.group(2)) or book_title
                continue
        current_lines.append(line)
    flush()
    if not raw_chapters:
        raw_chapters.append((book_title, text))
    chapters = []
    for title, content in raw_chapters:
        if not title:
            continue
        if not content.strip():
            continue
        chapters.append(
            {"title": title, "content": content.strip(), "format": "markdown"}
        )
    if not chapters:
        raise CreatorError("Markdown 内容为空", "epub.invalid")
    return chapters


def load_project(project_path, output_override=None, cover_override=None, css_override=None):
    project = Path(project_path).expanduser().resolve()
    if not project.is_file():
        raise CreatorError(f"项目文件不存在: {project}", "epub.not_found")
    try:
        data = json.loads(project.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise CreatorError(f"项目文件格式错误: {exc}", "epub.invalid") from exc
    if not isinstance(data, dict):
        raise CreatorError("项目文件必须是 JSON 对象", "epub.invalid")
    meta = data.get("metadata")
    if not isinstance(meta, dict):
        raise CreatorError("项目文件缺少 metadata 对象", "epub.invalid")
    title = meta.get("title")
    if not isinstance(title, str) or not title.strip():
        raise CreatorError("metadata.title 不能为空", "epub.invalid")
    authors = _string_list(meta.get("authors"), "metadata.authors", CreatorError)
    tags = _string_list(meta.get("tags"), "metadata.tags", CreatorError)
    language = _validate_language(
        meta.get("language") or "zh-CN", CreatorError, "metadata.language"
    )
    identifier = meta.get("identifier")
    if identifier is None:
        identifier = f"urn:uuid:{uuid.uuid4()}"
    if not isinstance(identifier, str) or not identifier.strip():
        raise CreatorError("metadata.identifier 必须是非空字符串", "epub.invalid")
    publisher = _optional_string(meta, "publisher", "metadata.publisher", CreatorError)
    date = _optional_string(meta, "date", "metadata.date", CreatorError)
    description = _optional_string(meta, "description", "metadata.description", CreatorError)

    base = project.parent
    input_files = [project]
    raw_chapters = data.get("chapters")
    if not isinstance(raw_chapters, list) or not raw_chapters:
        raise CreatorError("chapters 必须是非空数组", "epub.invalid")
    chapters = []
    for index, item in enumerate(raw_chapters, start=1):
        if not isinstance(item, dict):
            raise CreatorError(f"第 {index} 章格式错误", "epub.invalid")
        chapter_title = item.get("title")
        if not isinstance(chapter_title, str) or not chapter_title.strip():
            raise CreatorError(f"第 {index} 章缺少 title", "epub.invalid")
        content = item.get("content")
        content_file = item.get("content_file")
        if content is not None and content_file is not None:
            raise CreatorError(f"第 {index} 章不能同时指定 content 和 content_file", "epub.invalid")
        if content is None and content_file is None:
            raise CreatorError(f"第 {index} 章缺少 content 或 content_file", "epub.invalid")
        fmt = item.get("format")
        if fmt is not None:
            fmt = str(fmt).strip().lower()
            if fmt not in ("markdown", "html"):
                raise CreatorError(f"第 {index} 章 format 只支持 markdown 或 html", "epub.invalid")
        if content_file is not None:
            if not isinstance(content_file, str) or not content_file.strip():
                raise CreatorError(f"第 {index} 章 content_file 不能为空", "epub.invalid")
            content_path = _resolve_path(base, content_file)
            input_files.append(content_path)
            content = _read_text(content_path, f"第 {index} 章内容文件")
            if fmt is None:
                suffix = content_path.suffix.lower()
                fmt = "html" if suffix in (".html", ".htm", ".xhtml") else "markdown"
        else:
            if not isinstance(content, str):
                raise CreatorError(f"第 {index} 章 content 必须是字符串", "epub.invalid")
            if fmt is None:
                fmt = "markdown"
        if not content.strip():
            raise CreatorError(f"第 {index} 章内容为空", "epub.invalid")
        chapters.append(
            {"title": chapter_title.strip(), "content": content, "format": fmt}
        )

    cover_value = cover_override if cover_override is not None else data.get("cover")
    cover_path = None
    if cover_value:
        if not isinstance(cover_value, str):
            raise CreatorError("cover 必须是字符串路径", "epub.invalid")
        cover_path = (
            Path(cover_override).expanduser().resolve()
            if cover_override is not None
            else _resolve_path(base, cover_value)
        )
        input_files.append(cover_path)
    css_value = css_override if css_override is not None else data.get("css")
    css_path = None
    if css_value:
        if not isinstance(css_value, str):
            raise CreatorError("css 必须是字符串路径", "epub.invalid")
        css_path = (
            Path(css_override).expanduser().resolve()
            if css_override is not None
            else _resolve_path(base, css_value)
        )
        input_files.append(css_path)
    if output_override is not None:
        output_path = Path(output_override).expanduser().resolve()
    elif data.get("output"):
        if not isinstance(data.get("output"), str):
            raise CreatorError("output 必须是字符串路径", "epub.invalid")
        output_path = _resolve_path(base, data["output"])
    else:
        output_path = None
    return {
        "title": title.strip(),
        "authors": authors,
        "language": language,
        "identifier": identifier.strip(),
        "publisher": publisher,
        "date": date,
        "description": description,
        "tags": tags,
        "chapters": chapters,
        "cover": cover_path,
        "css": css_path,
        "output": output_path,
        "input_files": input_files,
    }


def load_markdown(
    content_path,
    title,
    authors=None,
    language=None,
    publisher=None,
    date=None,
    identifier=None,
    description=None,
    tags=None,
    cover=None,
    css=None,
    split_level=1,
    output=None,
):
    if not title or not title.strip():
        raise ParamsError("--title 不能为空")
    if not output:
        raise ParamsError("--output 不能为空")
    if not 1 <= split_level <= 6:
        raise ParamsError("--split-level 必须在 1 到 6 之间")
    resolved_language = (language or "zh-CN").strip()
    if not LANGUAGE_RE.match(resolved_language):
        raise ParamsError(f"--language 格式非法: {resolved_language}")
    content = Path(content_path).expanduser().resolve()
    if not content.is_file():
        raise CreatorError(f"内容文件不存在: {content}", "epub.not_found")
    text = _read_text(content, "内容文件")
    if not text.strip():
        raise CreatorError("内容文件为空", "epub.invalid")
    resolved_authors = _string_list(authors, "--author", ParamsError)
    resolved_tags = _string_list(tags, "--tag", ParamsError)
    chapters = split_markdown_chapters(
        text, split_level, title.strip(), resolved_language
    )
    resolved_identifier = identifier or f"urn:uuid:{uuid.uuid4()}"
    cover_path = Path(cover).expanduser().resolve() if cover else None
    css_path = Path(css).expanduser().resolve() if css else None
    input_files = [content]
    if cover_path:
        input_files.append(cover_path)
    if css_path:
        input_files.append(css_path)
    return {
        "title": title.strip(),
        "authors": resolved_authors,
        "language": resolved_language,
        "identifier": resolved_identifier.strip(),
        "publisher": (publisher or "").strip(),
        "date": (date or "").strip(),
        "description": (description or "").strip(),
        "tags": resolved_tags,
        "chapters": chapters,
        "cover": cover_path,
        "css": css_path,
        "output": Path(output).expanduser().resolve(),
        "input_files": input_files,
    }


def _html_body_fragment(content):
    if not re.search(r"<html\b|<body\b", content, re.I):
        return content
    try:
        root = lxml_html.fromstring(content)
        body = root.find(".//body")
        if body is None:
            return content
        parts = []
        if body.text:
            parts.append(body.text)
        for child in body:
            parts.append(lxml_html.tostring(child, encoding="unicode"))
            if child.tail:
                parts.append(child.tail)
        return "".join(parts)
    except Exception:
        return content


def render_chapter_body(content, fmt, title):
    if fmt == "markdown":
        body = markdown.markdown(
            content,
            extensions=["extra", "sane_lists"],
            output_format="xhtml",
        )
    else:
        body = _html_body_fragment(content)
    if title and not re.search(r"<h1\b", body, re.I):
        body = f"<h1>{html.escape(title)}</h1>\n{body}"
    return body.strip()


def _save_book(book, output_path):
    output_path.parent.mkdir(parents=True, exist_ok=True)
    temp = output_path.with_name(output_path.name + ".tmp")
    try:
        writer = epub.EpubWriter(
            str(temp), book, {"mtime": datetime.now(timezone.utc)}
        )
        writer.process()
        writer.write()
    except Exception as exc:
        try:
            if temp.exists():
                temp.unlink()
        except OSError:
            pass
        raise CreatorError(f"写入失败: {exc}", "epub.failed") from exc
    os.replace(temp, output_path)


def build_epub(spec, overwrite=False):
    output_path = spec.get("output")
    if output_path is None:
        raise ParamsError("缺少 --output 或项目文件中的 output")
    output_path = Path(output_path).expanduser().resolve()
    for input_file in spec.get("input_files", []):
        if input_file and Path(input_file).resolve() == output_path:
            raise ParamsError("输出路径不能与输入文件相同")
    if output_path.exists() and not overwrite:
        raise ParamsError(
            f"输出文件已存在，如需覆盖请加 --overwrite: {output_path}"
        )

    book = epub.EpubBook()
    book.set_identifier(spec["identifier"])
    book.set_title(spec["title"])
    book.set_language(spec["language"])
    for author in spec["authors"]:
        book.add_metadata("DC", "creator", author)
    if spec["publisher"]:
        book.add_metadata("DC", "publisher", spec["publisher"])
    if spec["date"]:
        book.add_metadata("DC", "date", spec["date"])
    if spec["description"]:
        book.add_metadata("DC", "description", spec["description"])
    for tag in spec["tags"]:
        book.add_metadata("DC", "subject", tag)

    css_item = None
    if spec["css"]:
        css_path = Path(spec["css"])
        if not css_path.is_file():
            raise CreatorError(f"样式文件不存在: {css_path}", "epub.not_found")
        css_item = epub.EpubItem(
            uid="style",
            file_name="style.css",
            media_type="text/css",
            content=css_path.read_bytes(),
        )
        book.add_item(css_item)

    cover_info = None
    cover_page = None
    if spec["cover"]:
        cover_path = Path(spec["cover"])
        if not cover_path.is_file():
            raise CreatorError(f"封面文件不存在: {cover_path}", "epub.not_found")
        cover_data = cover_path.read_bytes()
        ext, media_type = detect_image(cover_data, cover_path.suffix)
        cover_name = f"cover{ext}"
        book.set_cover(cover_name, cover_data, create_page=True)
        cover_info = {
            "href": cover_name,
            "media_type": media_type,
            "size": len(cover_data),
        }
        cover_page = next(
            (item for item in book.items if isinstance(item, epub.EpubCoverHtml)),
            None,
        )

    chapter_items = []
    chapter_titles = []
    for index, chapter in enumerate(spec["chapters"], start=1):
        item = epub.EpubHtml(
            uid=f"chapter-{index:03d}",
            title=chapter["title"],
            file_name=f"chapter-{index:03d}.xhtml",
            lang=spec["language"],
        )
        item.content = render_chapter_body(
            chapter["content"], chapter["format"], chapter["title"]
        )
        if css_item is not None:
            item.links.append(
                {"href": "style.css", "rel": "stylesheet", "type": "text/css"}
            )
        book.add_item(item)
        chapter_items.append(item)
        chapter_titles.append(chapter["title"])

    book.toc = [
        epub.Link(item.get_name(), chapter["title"], item.get_id())
        for item, chapter in zip(chapter_items, spec["chapters"])
    ]
    book.add_item(epub.EpubNcx())
    book.add_item(epub.EpubNav())
    spine = ["nav"]
    if cover_page is not None:
        spine.append(cover_page)
    spine.extend(chapter_items)
    book.spine = spine

    _save_book(book, output_path)
    LOG.debug("生成完成: %s（%s 章）", output_path, len(chapter_items))
    return {
        "output": str(output_path),
        "title": spec["title"],
        "authors": spec["authors"],
        "language": spec["language"],
        "identifier": spec["identifier"],
        "chapters": len(chapter_items),
        "chapter_titles": chapter_titles,
        "cover": cover_info,
        "css": "style.css" if css_item is not None else None,
        "size": output_path.stat().st_size,
    }


def create_from_project(
    project_path,
    output=None,
    cover=None,
    css=None,
    overwrite=False,
):
    spec = load_project(
        project_path,
        output_override=output,
        cover_override=cover,
        css_override=css,
    )
    return build_epub(spec, overwrite=overwrite)


def create_from_markdown(
    content_path,
    title,
    output,
    authors=None,
    language=None,
    publisher=None,
    date=None,
    identifier=None,
    description=None,
    tags=None,
    cover=None,
    css=None,
    split_level=1,
    overwrite=False,
):
    spec = load_markdown(
        content_path,
        title,
        authors=authors,
        language=language,
        publisher=publisher,
        date=date,
        identifier=identifier,
        description=description,
        tags=tags,
        cover=cover,
        css=css,
        split_level=split_level,
        output=output,
    )
    return build_epub(spec, overwrite=overwrite)
