"""基于 ebooklib 的 EPUB 读取、写回与元数据辅助。"""

import logging
import os
import posixpath
import re
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import unquote

import ebooklib
from ebooklib import epub

from .errors import SkillError

LOG = logging.getLogger("epub_translator")

DC_NS = epub.NAMESPACES["DC"]
OPF_NS = epub.NAMESPACES["OPF"]

XML_ENCODING_RE = re.compile(rb"<\?xml[^>]*encoding\s*=\s*[\"']([^\"']+)[\"']", re.I)
HTML_CHARSET_RE = re.compile(rb"<meta[^>]+charset\s*=\s*[\"']?\s*([A-Za-z0-9_-]+)", re.I)
LINK_TAG_RE = re.compile(r"<link\b[^>]*>", re.I)
ATTR_PAIR_RE = re.compile(r"([\w:-]+)\s*=\s*[\"']([^\"']*)[\"']")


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


def load_book(path):
    target = Path(path)
    if not target.is_file():
        raise SkillError(f"文件不存在: {target}", "epub.not_found")
    try:
        reader = epub.EpubReader(str(target), options={})
        book = reader.load()
    except Exception as exc:
        raise SkillError(f"EPUB 读取失败: {exc}", "epub.invalid") from exc
    book.FOLDER_NAME = reader.opf_dir or "EPUB"
    book._display_root = reader.opf_dir
    book._opf_file = reader.opf_file
    LOG.debug("读取完成: %s（%s 个条目，OPF %s）", target, len(book.items), reader.opf_file)
    return book


def display_path(book, name):
    folder = getattr(book, "_display_root", None)
    if folder is None:
        folder = getattr(book, "FOLDER_NAME", "") or ""
    return posixpath.join(folder, name) if folder else name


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
    }


def set_language(book, language):
    store = book.metadata.setdefault(DC_NS, {})
    entries = list(store.get("language", []))
    if entries:
        attrs = dict(entries[0][1] or {})
        store["language"] = [(language, attrs)]
    else:
        store["language"] = [(language, None)]
    book.language = language


def content_documents(book):
    for item in book.get_items_of_type(ebooklib.ITEM_DOCUMENT):
        if isinstance(item, epub.EpubNav):
            continue
        yield item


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


def save_book(book, target):
    _freeze_documents(book)
    _preserve_nav_links(book)
    path = Path(target)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp")
    try:
        writer = SkillWriter(str(temp), book, {"mtime": datetime.now(timezone.utc)})
        writer.process()
        writer.write()
    except Exception as exc:
        try:
            if temp.exists():
                temp.unlink()
        except OSError:
            pass
        raise SkillError(f"写入失败: {exc}", "epub.failed") from exc
    os.replace(temp, path)
    LOG.debug("写入完成: %s", path)


def iter_toc(items):
    for entry in items or []:
        if isinstance(entry, tuple):
            section, children = entry
            yield section
            yield from iter_toc(children)
        else:
            yield entry


def update_toc_titles(book, title_maps):
    if not title_maps:
        return 0
    changed = 0
    for item in iter_toc(book.toc):
        href = getattr(item, "href", "") or ""
        href = href.split("#", 1)[0]
        href = unquote(href)
        if not href:
            continue
        key = posixpath.normpath(href)
        mapping = title_maps.get(key)
        if not mapping:
            continue
        title = getattr(item, "title", None)
        if not isinstance(title, str):
            continue
        translated = mapping.get(title.strip())
        if translated and translated != title:
            item.title = translated
            changed += 1
    return changed
