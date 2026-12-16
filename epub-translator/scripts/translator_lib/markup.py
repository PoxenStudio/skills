"""XHTML 解析、段落提取、占位符编解码与样式保留。"""

import copy
import hashlib
import html.entities
import re

from lxml import etree

from .epub_io import decode_bytes
from .errors import SkillError

BLOCK_TAGS = {
    "p",
    "div",
    "li",
    "dt",
    "dd",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
    "blockquote",
    "td",
    "th",
    "figcaption",
    "caption",
    "pre",
}
SKIP_BLOCKS = {"pre", "code"}
SKIP_TAGS = {"script", "style", "svg", "math"}
ATOMIC_INLINE = {
    "img",
    "br",
    "hr",
    "code",
    "kbd",
    "samp",
    "wbr",
    "input",
    "object",
    "video",
    "audio",
    "iframe",
    "embed",
    "picture",
    "source",
}

XML_NS = "http://www.w3.org/XML/1998/namespace"
OPS_NS = "http://www.idpf.org/2007/ops"

XML_DECL_RE = re.compile(r"^\s*<\?xml[^>]*\?>", re.I)
DOCTYPE_RE = re.compile(r"<!DOCTYPE[^>]*>", re.I)
TOKEN_RE = re.compile(r"⟦(/?)([be]\d+)⟧")
ENTITY_RE = re.compile(r"&([A-Za-z][A-Za-z0-9]+);")
XML_PREDEFINED = {"amp", "lt", "gt", "quot", "apos"}


def local_name(tag):
    if not isinstance(tag, str):
        return ""
    if tag.startswith("{"):
        return tag.split("}", 1)[1]
    return tag


def _replace_entity(match):
    name = match.group(1)
    if name in XML_PREDEFINED:
        return match.group(0)
    code = html.entities.name2codepoint.get(name)
    if code is None:
        return match.group(0)
    return f"&#{code};"


def parse_xhtml(data):
    text, encoding = decode_bytes(data)
    if text.startswith("\ufeff"):
        text = text[1:]
    decl_match = XML_DECL_RE.search(text)
    decl = decl_match.group(0).strip() if decl_match else ""
    doctype_match = DOCTYPE_RE.search(text)
    doctype = doctype_match.group(0) if doctype_match else ""
    parse_text = text
    if decl_match:
        parse_text = parse_text[: decl_match.start()] + parse_text[decl_match.end() :]
    if doctype:
        parse_text = parse_text.replace(doctype, "", 1)
    parse_text = ENTITY_RE.sub(_replace_entity, parse_text)
    parser = etree.XMLParser(
        recover=True,
        resolve_entities=False,
        huge_tree=True,
        remove_blank_text=False,
    )
    try:
        root = etree.fromstring(parse_text.encode("utf-8"), parser)
    except Exception as exc:
        raise SkillError(f"XHTML 解析失败: {exc}", "epub.invalid") from exc
    if root is None:
        raise SkillError("XHTML 解析失败", "epub.invalid")
    return root, decl, doctype, encoding


def serialize_xhtml(root, decl, doctype, encoding):
    xml_text = etree.tostring(root, encoding="utf-8", xml_declaration=False).decode("utf-8")
    parts = []
    if decl:
        parts.append(decl)
    if doctype:
        parts.append(doctype)
    parts.append(xml_text)
    output = "\n".join(parts)
    try:
        return output.encode(encoding)
    except (LookupError, UnicodeEncodeError):
        if decl:
            new_decl = re.sub(
                r'encoding\s*=\s*["\'][^"\']+["\']',
                'encoding="utf-8"',
                decl,
            )
            output = output.replace(decl, new_decl, 1)
        return output.encode("utf-8")


def find_body(root):
    for el in root.iter():
        if local_name(el.tag) == "body":
            return el
    return None


def _is_pagebreak(el):
    for key, value in el.attrib.items():
        if local_name(key) == "type" and "pagebreak" in (value or "").split():
            return True
    return False


def _contains_block(el):
    for desc in el.iterdescendants():
        if local_name(desc.tag) in BLOCK_TAGS:
            return True
    return False


def iter_leaf_blocks(body):
    def walk(node):
        for child in node:
            name = local_name(child.tag)
            if not name:
                continue
            if name in SKIP_TAGS or name in SKIP_BLOCKS or _is_pagebreak(child):
                continue
            if name in BLOCK_TAGS:
                if _contains_block(child):
                    yield from walk(child)
                else:
                    yield child
            else:
                yield from walk(child)

    yield from walk(body)


def _normalize_space(text):
    return re.sub(r"\s+", " ", text)


def _is_symbol_only(el):
    text = "".join(el.itertext()).strip()
    if not text:
        return True
    return not any(ch.isalpha() for ch in text)


def extract_block(block):
    placeholders = []
    mapping = {}
    counters = {"b": 0, "e": 0}
    parts = []

    def add_token(kind, el):
        prefix = "b" if kind == "pair" else "e"
        token = f"{prefix}{counters[prefix]}"
        counters[prefix] += 1
        mapping[token] = {"kind": kind, "element": el}
        attrs = {}
        if isinstance(el.tag, str):
            attrs = {str(k): str(v) for k, v in el.attrib.items()}
        placeholders.append(
            {
                "token": token,
                "kind": kind,
                "tag": local_name(el.tag),
                "attrs": attrs,
            }
        )
        return token

    def append_text(value):
        if value:
            parts.append(_normalize_space(value))

    def handle_child(child):
        tag = child.tag
        if not isinstance(tag, str):
            token = add_token("atomic", child)
            parts.append(f"⟦{token}⟧")
            return
        name = local_name(tag)
        if name in SKIP_TAGS or name in ATOMIC_INLINE or (
            name in ("a", "sup", "sub") and _is_symbol_only(child)
        ):
            token = add_token("atomic", child)
            parts.append(f"⟦{token}⟧")
            return
        token = add_token("pair", child)
        parts.append(f"⟦{token}⟧")
        if name == "ruby":
            if child.text:
                append_text(child.text)
            for sub in child:
                sub_name = local_name(sub.tag)
                if sub_name in ("rt", "rp"):
                    if sub.tail:
                        append_text(sub.tail)
                    continue
                handle_child(sub)
                if sub.tail:
                    append_text(sub.tail)
        else:
            if child.text:
                append_text(child.text)
            for sub in child:
                handle_child(sub)
                if sub.tail:
                    append_text(sub.tail)
        parts.append(f"⟦/{token}⟧")

    if block.text:
        append_text(block.text)
    for child in block:
        handle_child(child)
        if child.tail:
            append_text(child.tail)
    text = "".join(parts).strip()
    return {
        "element": block,
        "text": text,
        "placeholders": placeholders,
        "mapping": mapping,
        "tag": local_name(block.tag),
    }


def source_hash(text):
    digest = hashlib.sha1(text.encode("utf-8")).hexdigest()
    return f"sha1:{digest}"


def plain_text_of_tokens(text):
    plain = TOKEN_RE.sub("", text)
    return re.sub(r"\s+", " ", plain).strip()


def extract_document_segments(root, doc_display_path, doc_name):
    segments = []
    body = find_body(root)
    if body is None:
        return segments
    for block in iter_leaf_blocks(body):
        info = extract_block(block)
        if not info["text"]:
            continue
        plain = plain_text_of_tokens(info["text"])
        if not plain or not any(ch.isalpha() for ch in plain):
            continue
        index = len(segments)
        info.update(
            {
                "id": f"{doc_display_path}#{index}",
                "doc": doc_display_path,
                "doc_name": doc_name,
                "source_hash": source_hash(info["text"]),
            }
        )
        segments.append(info)
    return segments


def public_segment(segment):
    return {
        "id": segment["id"],
        "doc": segment["doc"],
        "tag": segment["tag"],
        "text": segment["text"],
        "source_hash": segment["source_hash"],
        "placeholders": segment["placeholders"],
    }


def tokenize_translation(text, mapping):
    events = []
    pos = 0
    for match in TOKEN_RE.finditer(text):
        if match.start() > pos:
            events.append(("text", text[pos : match.start()]))
        slash, token = match.group(1), match.group(2)
        info = mapping.get(token)
        if info is None:
            return None
        if info["kind"] == "atomic":
            if slash:
                return None
            events.append(("atomic", token))
        else:
            events.append(("close" if slash else "open", token))
        pos = match.end()
    if pos < len(text):
        events.append(("text", text[pos:]))
    return events


def validate_tokens(text, mapping):
    remaining = TOKEN_RE.sub("", text)
    if "⟦" in remaining or "⟧" in remaining:
        return False
    events = tokenize_translation(text, mapping)
    if events is None:
        return False
    stack = []
    counts = {token: {"open": 0, "close": 0, "atomic": 0} for token in mapping}
    for kind, value in events:
        if kind == "text":
            continue
        info = mapping[value]
        if kind == "atomic":
            if info["kind"] != "atomic":
                return False
            counts[value]["atomic"] += 1
        elif kind == "open":
            if info["kind"] != "pair":
                return False
            counts[value]["open"] += 1
            stack.append(value)
        elif kind == "close":
            if info["kind"] != "pair":
                return False
            if not stack or stack[-1] != value:
                return False
            stack.pop()
            counts[value]["close"] += 1
    if stack:
        return False
    for token, info in mapping.items():
        count = counts[token]
        if info["kind"] == "atomic":
            if count["atomic"] != 1:
                return False
        elif count["open"] != 1 or count["close"] != 1:
            return False
    return True


def clear_content(el):
    for child in list(el):
        el.remove(child)
    el.text = None


def _clone_empty(el):
    clone = copy.deepcopy(el)
    clone.tail = None
    clear_content(clone)
    return clone


def _clone_atomic(el):
    clone = copy.deepcopy(el)
    clone.tail = None
    return clone


def _build_events(container, events, index, stop_token, mapping):
    last = None
    while index < len(events):
        kind, value = events[index]
        if kind == "text":
            if last is None:
                container.text = (container.text or "") + value
            else:
                last.tail = (last.tail or "") + value
            index += 1
        elif kind == "atomic":
            node = _clone_atomic(mapping[value]["element"])
            container.append(node)
            last = node
            index += 1
        elif kind == "open":
            node = _clone_empty(mapping[value]["element"])
            container.append(node)
            last = node
            index = _build_events(node, events, index + 1, value, mapping)
        else:
            if stop_token == value:
                return index + 1
            index += 1
    return index


def _build_translation(container, text, mapping):
    events = tokenize_translation(text, mapping)
    _build_events(container, events, 0, None, mapping)


def _set_lang(el, language):
    el.set("lang", language)
    el.set(f"{{{XML_NS}}}lang", language)


def _new_child(parent, name):
    qname = etree.QName(parent.tag)
    tag = f"{{{qname.namespace}}}{name}" if qname.namespace else name
    return etree.SubElement(parent, tag)


def apply_translation_to_block(block, text, mapping, target_lang, bilingual):
    strict = validate_tokens(text, mapping)
    degraded = not strict
    plain = TOKEN_RE.sub("", text) if degraded else ""

    def fill(container):
        if strict:
            _build_translation(container, text, mapping)
        else:
            container.text = plain

    if not bilingual:
        clear_content(block)
        fill(block)
        return degraded

    if local_name(block.tag) in ("td", "th"):
        _new_child(block, "br")
        span = _new_child(block, "span")
        _set_lang(span, target_lang)
        fill(span)
        return degraded

    clone = copy.deepcopy(block)
    clear_content(clone)
    clone.attrib.pop("id", None)
    clone.attrib.pop(f"{{{XML_NS}}}id", None)
    _set_lang(clone, target_lang)
    clone.tail = block.tail
    fill(clone)
    parent = block.getparent()
    if parent is not None:
        parent.insert(parent.index(block) + 1, clone)
    return degraded
