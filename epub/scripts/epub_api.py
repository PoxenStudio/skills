#!/usr/bin/env python3
"""基于 ebooklib 的 EPUB 元数据读写、正文查找替换与封面替换。"""

import argparse
import json
import logging
import os
import posixpath
import re
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote, unquote

import ebooklib
from ebooklib import epub

LOG = logging.getLogger("epub")

DC_NS = epub.NAMESPACES["DC"]
OPF_NS = epub.NAMESPACES["OPF"]
CONTENT_TYPES = {"application/xhtml+xml", "text/html", "application/x-dtbook+xml"}
REF_TYPES = CONTENT_TYPES | {"image/svg+xml"}
IMAGE_TYPES = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".svg": "image/svg+xml",
}

TAG_RE = re.compile(r"<[^>]*>")
TAG_NAME_RE = re.compile(r"<\s*/?\s*([A-Za-z][\w:.-]*)")
SKIP_TAGS = {"script", "style"}
ATTR_RE = re.compile(
    r'(?P<prefix>\b(?:[\w.-]+:)?(?:src|href)\s*=\s*)'
    r'(?P<quote>["\'])(?P<value>[^"\']*)(?P=quote)',
    re.I,
)
XML_ENCODING_RE = re.compile(rb"<\?xml[^>]*encoding\s*=\s*[\"']([^\"']+)[\"']", re.I)
HTML_CHARSET_RE = re.compile(rb"<meta[^>]+charset\s*=\s*[\"']?\s*([A-Za-z0-9_-]+)", re.I)
LINK_TAG_RE = re.compile(r"<link\b[^>]*>", re.I)
ATTR_PAIR_RE = re.compile(r"([\w:-]+)\s*=\s*[\"']([^\"']*)[\"']")
MYBOOKS_SOCIAL = "mybooks/social.json"
MYBOOKS_EXTENSION = "mybooks/extension.json"
EXTENSION_LABELS = {"annotations": "批注", "bottles": "漂流瓶"}


class ParamsError(Exception):
    """命令行参数不合法。"""


class EpubError(Exception):
    def __init__(self, message, code="epub.failed"):
        super().__init__(message)
        self.code = code


def decode_bytes(data):
    if isinstance(data, str):
        return data, "utf-8"
    encoding = "utf-8"
    match = XML_ENCODING_RE.search(data[:300]) or HTML_CHARSET_RE.search(data[:2000])
    if match:
        encoding = match.group(1).decode("ascii", "ignore") or encoding
    try:
        return data.decode(encoding), encoding
    except (LookupError, UnicodeDecodeError):
        return data.decode("utf-8", errors="replace"), "utf-8"


def encode_text(text, encoding):
    try:
        return text.encode(encoding)
    except (LookupError, UnicodeEncodeError):
        return text.encode("utf-8")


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
    ext = suffix.lower()
    if ext in IMAGE_TYPES:
        return (".jpg" if ext == ".jpeg" else ext), IMAGE_TYPES[ext]
    raise ParamsError("无法识别封面格式，支持 JPG/PNG/GIF/WEBP/SVG")


def iter_text_segments(html):
    pos = 0
    skip = 0
    for match in TAG_RE.finditer(html):
        if skip == 0 and match.start() > pos:
            yield html[pos:match.start()]
        tag = match.group(0)
        name_match = TAG_NAME_RE.match(tag)
        if name_match:
            name = name_match.group(1).lower()
            if name in SKIP_TAGS:
                if tag.lstrip().startswith("</"):
                    skip = max(0, skip - 1)
                elif not tag.rstrip().endswith("/>"):
                    skip += 1
        pos = match.end()
    if skip == 0 and pos < len(html):
        yield html[pos:]


def make_snippet(segment, index, length, radius=30):
    start = max(0, index - radius)
    end = min(len(segment), index + length + radius)
    snippet = re.sub(r"\s+", " ", segment[start:end]).strip()
    if start > 0:
        snippet = "…" + snippet
    if end < len(segment):
        snippet += "…"
    return snippet


def rewrite_refs(text, doc_path, old_path, new_path):
    doc_dir = posixpath.dirname(doc_path)

    def replace(match):
        value = match.group("value")
        if not value or value.startswith(("data:", "http:", "https:", "#")):
            return match.group(0)
        clean = unquote(value.split("#", 1)[0].split("?", 1)[0])
        if not clean:
            return match.group(0)
        if clean.startswith("/"):
            target = posixpath.normpath(clean.lstrip("/"))
        else:
            target = posixpath.normpath(posixpath.join(doc_dir, clean))
        if target != old_path:
            return match.group(0)
        if clean.startswith("/"):
            new_rel = "/" + new_path
        else:
            new_rel = posixpath.relpath(new_path, doc_dir) if doc_dir else new_path
        return (
            f"{match.group('prefix')}{match.group('quote')}"
            f"{quote(new_rel, safe='/:@')}{match.group('quote')}"
        )

    return ATTR_RE.sub(replace, text)


def display_path(book, name):
    folder = getattr(book, "_display_root", None)
    if folder is None:
        folder = getattr(book, "FOLDER_NAME", "") or ""
    return posixpath.join(folder, name) if folder else name


def load_book(path):
    target = Path(path)
    if not target.is_file():
        raise EpubError(f"文件不存在: {target}", "epub.not_found")
    try:
        reader = epub.EpubReader(str(target), options={})
        book = reader.load()
    except Exception as exc:
        raise EpubError(f"EPUB 读取失败: {exc}", "epub.invalid") from exc
    book.FOLDER_NAME = reader.opf_dir or "EPUB"
    book._display_root = reader.opf_dir
    book._opf_file = reader.opf_file
    book._source_path = target
    LOG.debug("读取完成: %s（%s 个条目，OPF %s）", target, len(book.items), reader.opf_file)
    return book


def _member_json(archive, name):
    try:
        raw = archive.read(name)
    except KeyError:
        return None
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def _count_items(value):
    if isinstance(value, list):
        return len(value)
    if isinstance(value, dict):
        for key in ("items", "annotations", "bottles"):
            if isinstance(value.get(key), list):
                return len(value[key])
    return 0


def _to_int(value):
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def detect_extensions(path):
    try:
        with zipfile.ZipFile(path) as archive:
            social = _member_json(archive, MYBOOKS_SOCIAL)
            extension = _member_json(archive, MYBOOKS_EXTENSION)
    except (zipfile.BadZipFile, OSError) as exc:
        LOG.debug("读取扩展失败: %s（%s）", path, exc)
        return []
    if social is None and extension is None:
        return []
    counts = {"annotations": 0, "bottles": 0}
    stats = extension.get("stats") if isinstance(extension, dict) else None
    if isinstance(stats, dict):
        for key in counts:
            counts[key] = _to_int(stats.get(key))
    if social is not None:
        for key in counts:
            if key in social:
                counts[key] = _count_items(social.get(key))
    hints = [
        {"name": key, "label": EXTENSION_LABELS[key], "count": counts[key]}
        for key in ("annotations", "bottles")
        if counts[key] > 0
    ]
    LOG.debug("扩展检测: %s -> %s", path, hints)
    return hints


def _dc_entries(book, tag):
    try:
        return list(book.get_metadata("DC", tag))
    except KeyError:
        return []


def _opf_entries(book, name):
    try:
        return list(book.get_metadata("OPF", name))
    except KeyError:
        return []


def _first(book, tag):
    for value, _ in _dc_entries(book, tag):
        if value and value.strip():
            return value.strip()
    return ""


def _dc_values(book, tag):
    return [value.strip() for value, _ in _dc_entries(book, tag) if value and value.strip()]


def content_documents(book):
    for item in book.get_items_of_type(ebooklib.ITEM_DOCUMENT):
        if isinstance(item, epub.EpubNav):
            continue
        yield item


def _image_from_page(book, page, page_name=None):
    text, _ = decode_bytes(page.content or b"")
    match = re.search(
        r"<(?:img|image)\b[^>]*?\b(?:xlink:)?(?:src|href)\s*=\s*[\"']([^\"']+)[\"']",
        text,
        re.I,
    )
    if not match:
        return None
    source = unquote(match.group(1).split("#", 1)[0])
    if source.startswith(("data:", "http:", "https:")):
        return None
    base = page_name or page.get_name()
    target = posixpath.normpath(posixpath.join(posixpath.dirname(base), source))
    return book.get_item_with_href(target)


def find_cover_item(book):
    for item in book.get_items():
        if isinstance(item, epub.EpubCover):
            return item
    for _, attrs in _opf_entries(book, "cover"):
        item = book.get_item_with_id((attrs or {}).get("content") or "")
        if item is None:
            continue
        if (item.media_type or "").startswith("image/"):
            return item
        image = _image_from_page(book, item)
        if image is not None:
            return image
    for entry in book.guide:
        if (entry.get("type") or "").lower() != "cover":
            continue
        href = posixpath.normpath(unquote((entry.get("href") or "").split("#", 1)[0]))
        if not href:
            continue
        item = book.get_item_with_href(href)
        if item is None:
            continue
        image = _image_from_page(book, item, href)
        if image is not None:
            return image
    for item in book.get_items():
        ident = (item.id or "").lower()
        name = item.get_name().lower()
        if (item.media_type or "").startswith("image/") and ("cover" in ident or "cover" in name):
            return item
    return None


def cover_info(book):
    item = find_cover_item(book)
    if item is None:
        return None
    return {
        "href": display_path(book, item.get_name()),
        "media_type": item.media_type or "",
        "size": len(item.content or b""),
    }


def metadata_dict(book):
    identifiers = []
    for value, attrs in _dc_entries(book, "identifier"):
        identifiers.append(
            {"id": (attrs or {}).get("id") or "", "value": (value or "").strip()}
        )
    modified = ""
    for value, attrs in _opf_entries(book, None):
        if (attrs or {}).get("property") == "dcterms:modified":
            modified = (value or "").strip()
    titles = _dc_values(book, "title")
    return {
        "title": titles[0] if titles else "",
        "titles": titles,
        "authors": _dc_values(book, "creator"),
        "publisher": _first(book, "publisher"),
        "language": _first(book, "language"),
        "date": _first(book, "date"),
        "identifier": book.uid or (identifiers[0]["value"] if identifiers else ""),
        "identifiers": identifiers,
        "description": _first(book, "description"),
        "tags": _dc_values(book, "subject"),
        "modified": modified,
        "version": book.version or "",
        "cover": cover_info(book),
        "extensions": detect_extensions(getattr(book, "_source_path", "")),
    }


def _used_ids(book):
    ids = set()
    for namespace in book.metadata.values():
        for entries in namespace.values():
            for _, attrs in entries:
                if attrs and attrs.get("id"):
                    ids.add(attrs["id"])
    for item in book.items:
        if item.id:
            ids.add(item.id)
    return ids


def _remove_refines(book, ids):
    targets = {"#" + value for value in ids if value}
    if not targets:
        return
    namespace = book.metadata.get(OPF_NS)
    if not namespace:
        return
    for tag, entries in list(namespace.items()):
        kept = [entry for entry in entries if (entry[1] or {}).get("refines") not in targets]
        if kept:
            namespace[tag] = kept
        else:
            namespace.pop(tag, None)


def set_single(book, tag, value):
    store = book.metadata.setdefault(DC_NS, {})
    entries = list(store.get(tag, []))
    if entries:
        attrs = dict(entries[0][1] or {})
        _remove_refines(book, [(extra[1] or {}).get("id") for extra in entries[1:]])
        store[tag] = [(value, attrs)]
    else:
        store[tag] = [(value, None)]


def set_authors(book, authors):
    store = book.metadata.setdefault(DC_NS, {})
    existing = list(store.get("creator", []))
    _remove_refines(book, [(attrs or {}).get("id") for _, attrs in existing])
    store["creator"] = []
    used = _used_ids(book)
    for index, name in enumerate(authors):
        base = "creator" if index == 0 else f"creator-{index + 1}"
        uid = base
        counter = 2
        while uid in used:
            uid = f"{base}-{counter}"
            counter += 1
        used.add(uid)
        store["creator"].append((name, {"id": uid}))


def set_tags(book, tags):
    store = book.metadata.setdefault(DC_NS, {})
    existing = list(store.get("subject", []))
    _remove_refines(book, [(attrs or {}).get("id") for _, attrs in existing])
    store["subject"] = [(tag, None) for tag in tags]


def set_identifier(book, value):
    store = book.metadata.setdefault(DC_NS, {})
    entries = list(store.get("identifier", []))
    uid = book.IDENTIFIER_ID
    index = None
    for position, (_, attrs) in enumerate(entries):
        if (attrs or {}).get("id") == uid:
            index = position
            break
    if index is None:
        if entries:
            attrs = dict(entries[0][1] or {})
            attrs["id"] = uid
            entries[0] = (value, attrs)
        else:
            entries.append((value, {"id": uid}))
    else:
        attrs = dict(entries[index][1] or {})
        entries[index] = (value, attrs)
    store["identifier"] = entries
    book.uid = value


def search_text(book, query, ignore_case, max_snippets):
    needle = query.lower() if ignore_case else query
    matches = []
    total = 0
    for item in content_documents(book):
        text, _ = decode_bytes(item.content or b"")
        count = 0
        snippets = []
        for segment in iter_text_segments(text):
            haystack = segment.lower() if ignore_case else segment
            start = 0
            while True:
                index = haystack.find(needle, start)
                if index < 0:
                    break
                count += 1
                if len(snippets) < max_snippets:
                    snippets.append(make_snippet(segment, index, len(query)))
                start = index + len(needle)
        if count:
            total += count
            matches.append(
                {
                    "file": display_path(book, item.get_name()),
                    "count": count,
                    "snippets": snippets,
                }
            )
    return total, matches


def replace_text(html, pattern, replacement, use_regex):
    parts = []
    pos = 0
    skip = 0
    count = 0
    repl = replacement if use_regex else (lambda _match: replacement)
    for match in TAG_RE.finditer(html):
        if skip == 0 and match.start() > pos:
            piece, changes = pattern.subn(repl, html[pos:match.start()])
            parts.append(piece)
            count += changes
        else:
            parts.append(html[pos:match.start()])
        tag = match.group(0)
        parts.append(tag)
        name_match = TAG_NAME_RE.match(tag)
        if name_match and name_match.group(1).lower() in SKIP_TAGS:
            if tag.lstrip().startswith("</"):
                skip = max(0, skip - 1)
            elif not tag.rstrip().endswith("/>"):
                skip += 1
        pos = match.end()
    if pos < len(html):
        if skip == 0:
            piece, changes = pattern.subn(repl, html[pos:])
            parts.append(piece)
            count += changes
        else:
            parts.append(html[pos:])
    return "".join(parts), count


def run_replace(book, args, source):
    flags = re.IGNORECASE if args.ignore_case else 0
    pattern = re.compile(args.query if args.regex else re.escape(args.query), flags)
    matches = []
    total = 0
    for item in content_documents(book):
        text, encoding = decode_bytes(item.content or b"")
        updated, count = replace_text(text, pattern, args.replacement, args.regex)
        if not count:
            continue
        total += count
        matches.append({"file": display_path(book, item.get_name()), "count": count})
        if not args.dry_run:
            item.set_content(encode_text(updated, encoding))
    output = None
    if not args.dry_run and total:
        target = args.output or source
        save_book(book, target)
        output = str(Path(target).resolve())
    return total, matches, output


def run_metadata_set(book, args, source):
    updated = []
    if args.title is not None:
        if not args.title.strip():
            raise ParamsError("--title 不能为空")
        set_single(book, "title", args.title)
        book.title = args.title
        updated.append("title")
    if args.author:
        authors = [name for name in args.author if name.strip()]
        if not authors:
            raise ParamsError("--author 不能为空")
        set_authors(book, authors)
        updated.append("authors")
    if args.publisher is not None:
        set_single(book, "publisher", args.publisher)
        updated.append("publisher")
    if args.language is not None:
        set_single(book, "language", args.language)
        book.language = args.language
        updated.append("language")
    if args.date is not None:
        set_single(book, "date", args.date)
        updated.append("date")
    if args.identifier is not None:
        set_identifier(book, args.identifier)
        updated.append("identifier")
    if args.description is not None:
        set_single(book, "description", args.description)
        updated.append("description")
    if args.tag:
        set_tags(book, args.tag)
        updated.append("tags")
    if not updated:
        raise ParamsError("未指定要修改的元数据字段")
    save_book(book, args.output or source)
    return updated


def _freeze_documents(book):
    for item in book.get_items_of_type(ebooklib.ITEM_DOCUMENT):
        if isinstance(item, epub.EpubNav):
            continue
        item.get_content = lambda default=None, _item=item: _item.content or b""


def _preserve_nav_links(book):
    for item in book.get_items():
        if not isinstance(item, epub.EpubNav):
            continue
        text, _ = decode_bytes(item.content or b"")
        links = []
        for tag in LINK_TAG_RE.findall(text):
            attrs = dict(ATTR_PAIR_RE.findall(tag))
            if attrs.get("rel") == "stylesheet" and attrs.get("href"):
                links.append(
                    {
                        "href": attrs["href"],
                        "rel": "stylesheet",
                        "type": attrs.get("type", "text/css"),
                    }
                )
        if links and not item.links:
            item.links = links


class SkillWriter(epub.EpubWriter):
    def _write_opf_spine(self, root, ncx_id):
        super()._write_opf_spine(root, ncx_id)
        if not ncx_id:
            spine = root.find("spine")
            if spine is not None:
                spine.attrib.pop("toc", None)

    def _entry_name(self, name):
        if not self.book.FOLDER_NAME:
            return posixpath.normpath(name)
        return posixpath.normpath(posixpath.join(self.book.FOLDER_NAME, name))

    def _write_items(self):
        for item in self.book.get_items():
            if isinstance(item, epub.EpubNcx):
                self.out.writestr(self._entry_name(item.file_name), self._get_ncx())
            elif isinstance(item, epub.EpubNav):
                self.out.writestr(self._entry_name(item.file_name), self._get_nav(item))
            elif item.manifest:
                self.out.writestr(self._entry_name(item.file_name), item.get_content())
            else:
                self.out.writestr(item.file_name, item.get_content())


def save_book(book, target):
    _freeze_documents(book)
    _preserve_nav_links(book)
    path = Path(target)
    temp = path.with_name(path.name + ".tmp")
    try:
        writer = SkillWriter(str(temp), book, {"mtime": datetime.now(timezone.utc)})
        writer.process()
        writer.write()
    except Exception as exc:
        raise EpubError(f"写入失败: {exc}") from exc
    os.replace(temp, path)
    LOG.debug("写入完成: %s", path)


def _same_image_ext(left, right):
    return left == right or {left, right} == {".jpg", ".jpeg"}


def _unique_name(book, preferred, ext, exclude=None):
    base = posixpath.splitext(preferred)[0]
    candidate = base + ext
    names = {item.get_name() for item in book.items if item is not exclude}
    if candidate not in names:
        return candidate
    index = 2
    while f"{base}-{index}{ext}" in names:
        index += 1
    return f"{base}-{index}{ext}"


def _rewrite_cover_refs(book, old_name, new_name):
    for item in book.get_items():
        if isinstance(item, epub.EpubNav):
            continue
        if (item.media_type or "").lower() not in REF_TYPES:
            continue
        text, encoding = decode_bytes(item.content or b"")
        updated = rewrite_refs(text, item.get_name(), old_name, new_name)
        if updated != text:
            LOG.debug("更新封面引用: %s", item.get_name())
            item.set_content(encode_text(updated, encoding))


def _convert_to_cover(book, item):
    if isinstance(item, epub.EpubCover):
        return item
    cover = epub.EpubCover(uid=item.id, file_name=item.get_name())
    cover.media_type = item.media_type
    cover.content = item.content
    cover.book = book
    book.items[book.items.index(item)] = cover
    return cover


def replace_cover(book, image_path):
    source = Path(image_path)
    if not source.is_file():
        raise EpubError(f"封面文件不存在: {source}", "epub.not_found")
    data = source.read_bytes()
    ext, media_type = detect_image(data, source.suffix)
    item = find_cover_item(book)
    if item is not None:
        old_name = item.get_name()
        old_ext = posixpath.splitext(old_name)[1].lower()
        if not _same_image_ext(old_ext, ext):
            new_name = _unique_name(book, old_name, ext, exclude=item)
            _rewrite_cover_refs(book, old_name, new_name)
            item.file_name = new_name
        item.set_content(data)
        item.media_type = media_type
        cover = _convert_to_cover(book, item)
        LOG.debug("替换封面: %s -> %s", old_name, cover.get_name())
        return {
            "href": display_path(book, cover.get_name()),
            "media_type": media_type,
            "size": len(data),
            "added": False,
        }
    name = _unique_name(book, "cover" + ext, ext)
    cover = epub.EpubCover(uid=_unique_id(book, "cover-image"), file_name=name)
    cover.media_type = media_type
    cover.content = data
    book.add_item(cover)
    LOG.debug("新增封面: %s", name)
    return {
        "href": display_path(book, name),
        "media_type": media_type,
        "size": len(data),
        "added": True,
    }


def _unique_id(book, base):
    used = _used_ids(book)
    if base not in used:
        return base
    index = 2
    while f"{base}-{index}" in used:
        index += 1
    return f"{base}-{index}"


def build_parser():
    parser = argparse.ArgumentParser(description="EPUB 元数据、正文与封面处理")
    parser.add_argument("--verbose", action="store_true", help="输出调试日志")
    groups = parser.add_subparsers(dest="group", required=True)

    metadata = groups.add_parser("metadata", help="元数据读写")
    metadata_sub = metadata.add_subparsers(dest="action", required=True)

    metadata_get = metadata_sub.add_parser("get", help="读取元数据")
    metadata_get.add_argument("--file", required=True, help="EPUB 文件路径")

    metadata_set = metadata_sub.add_parser("set", help="写入元数据")
    metadata_set.add_argument("--file", required=True, help="EPUB 文件路径")
    metadata_set.add_argument("--title", help="书名")
    metadata_set.add_argument("--author", action="append", default=[], help="作者，可重复")
    metadata_set.add_argument("--publisher", help="出版社")
    metadata_set.add_argument("--language", help="语言，如 zh-CN")
    metadata_set.add_argument("--date", help="出版日期，如 2008-01-01")
    metadata_set.add_argument("--identifier", help="唯一标识，如 urn:isbn:9787536692930")
    metadata_set.add_argument("--description", help="内容简介")
    metadata_set.add_argument("--tag", action="append", default=[], help="标签，可重复")
    metadata_set.add_argument("--output", help="另存为新文件，默认原地修改")

    text = groups.add_parser("text", help="正文查找与替换")
    text_sub = text.add_subparsers(dest="action", required=True)

    text_search = text_sub.add_parser("search", help="查找正文")
    text_search.add_argument("--file", required=True, help="EPUB 文件路径")
    text_search.add_argument("--query", required=True, help="查找文本")
    text_search.add_argument("--ignore-case", action="store_true", help="忽略大小写")
    text_search.add_argument("--max-snippets", type=int, default=3, help="每个文件返回的上下文条数")

    text_replace = text_sub.add_parser("replace", help="替换正文")
    text_replace.add_argument("--file", required=True, help="EPUB 文件路径")
    text_replace.add_argument("--query", required=True, help="待替换文本")
    text_replace.add_argument("--with", dest="replacement", required=True, help="替换后的文本")
    text_replace.add_argument("--regex", action="store_true", help="把 --query 当作正则")
    text_replace.add_argument("--ignore-case", action="store_true", help="忽略大小写")
    text_replace.add_argument("--dry-run", action="store_true", help="只统计，不写入")
    text_replace.add_argument("--output", help="另存为新文件，默认原地修改")

    cover = groups.add_parser("cover", help="封面操作")
    cover_sub = cover.add_subparsers(dest="action", required=True)
    cover_set = cover_sub.add_parser("set", help="替换封面")
    cover_set.add_argument("--file", required=True, help="EPUB 文件路径")
    cover_set.add_argument("--image", required=True, help="新封面图片路径")
    cover_set.add_argument("--output", help="另存为新文件，默认原地修改")

    return parser


def emit(payload, code=0):
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    raise SystemExit(code)


def main():
    args = build_parser().parse_args()
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.WARNING,
        format="[%(levelname)s] %(message)s",
        stream=sys.stderr,
    )
    try:
        if args.group == "metadata" and args.action == "get":
            book = load_book(args.file)
            emit(
                {
                    "err": "ok",
                    "data": {
                        "file": str(Path(args.file).resolve()),
                        "opf": book._opf_file or posixpath.join(book.FOLDER_NAME, "content.opf"),
                        "documents": sum(1 for _ in content_documents(book)),
                        "metadata": metadata_dict(book),
                    },
                }
            )
        if args.group == "metadata" and args.action == "set":
            source = str(Path(args.file).resolve())
            book = load_book(args.file)
            updated = run_metadata_set(book, args, source)
            target = args.output or args.file
            saved = load_book(target)
            emit(
                {
                    "err": "ok",
                    "data": {
                        "file": str(Path(args.file).resolve()),
                        "updated": updated,
                        "output": str(Path(target).resolve()),
                        "metadata": metadata_dict(saved),
                    },
                }
            )
        if args.group == "text" and args.action == "search":
            if not args.query:
                raise ParamsError("--query 不能为空")
            book = load_book(args.file)
            total, matches = search_text(
                book, args.query, args.ignore_case, max(1, args.max_snippets)
            )
            emit(
                {
                    "err": "ok",
                    "data": {
                        "file": str(Path(args.file).resolve()),
                        "query": args.query,
                        "ignore_case": args.ignore_case,
                        "matched_files": len(matches),
                        "match_count": total,
                        "matches": matches,
                    },
                }
            )
        if args.group == "text" and args.action == "replace":
            if not args.query:
                raise ParamsError("--query 不能为空")
            source = str(Path(args.file).resolve())
            book = load_book(args.file)
            total, matches, output = run_replace(book, args, source)
            data = {
                "file": str(Path(args.file).resolve()),
                "query": args.query,
                "replacement": args.replacement,
                "dry_run": args.dry_run,
                "matched_files": len(matches),
                "replaced": total,
                "matches": matches,
            }
            if output:
                data["output"] = output
            emit({"err": "ok", "data": data})
        if args.group == "cover" and args.action == "set":
            book = load_book(args.file)
            info = replace_cover(book, args.image)
            target = args.output or str(Path(args.file).resolve())
            save_book(book, target)
            emit(
                {
                    "err": "ok",
                    "data": {
                        "file": str(Path(args.file).resolve()),
                        "cover": info,
                        "output": str(Path(target).resolve()),
                    },
                }
            )
        raise ParamsError("未知命令")
    except ParamsError as exc:
        emit({"err": "params.invalid", "msg": str(exc)}, 2)
    except EpubError as exc:
        emit({"err": exc.code, "msg": str(exc)}, 1)
    except Exception as exc:
        LOG.exception("未处理的错误")
        emit({"err": "epub.failed", "msg": str(exc)}, 1)


if __name__ == "__main__":
    main()
