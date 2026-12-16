"""inspect / extract / apply / translate 流程编排。"""

import json
import logging
import os
import posixpath
import re
from pathlib import Path


from . import epub_io, markup
from .errors import ParamsError, SkillError

LOG = logging.getLogger("epub_translator")

LANGUAGE_RE = re.compile(r"^[A-Za-z]{2,8}(?:-[A-Za-z0-9]{2,8})*$")


def validate_language(value, label):
    value = (value or "").strip()
    if not value:
        raise ParamsError(f"{label} 不能为空")
    if not LANGUAGE_RE.match(value):
        raise ParamsError(f"{label} 格式非法: {value}")
    return value


def _metadata_language(book):
    value = epub_io.metadata_dict(book).get("language", "")
    value = (value or "").strip()
    if not value:
        return ""
    token = re.split(r"[\s,;/]+", value)[0]
    return token.replace("_", "-")


def resolve_source_language(book, source_lang, required=True):
    if source_lang:
        return validate_language(source_lang, "--source-lang")
    metadata_lang = _metadata_language(book)
    if metadata_lang:
        return metadata_lang
    if required:
        raise ParamsError("无法从元数据读取来源语言，请显式传 --source-lang")
    return ""


def _resolve_output_path(source, output_arg, target_lang):
    source_path = Path(source).resolve()
    if output_arg:
        output_path = Path(output_arg).expanduser().resolve()
    else:
        output_path = source_path.with_name(f"{source_path.stem}.{target_lang}.epub")
    if output_path == source_path:
        raise ParamsError("输出路径不能与原文件相同")
    return source_path, output_path


def _check_output_writable(output_path, overwrite):
    if output_path.exists() and not overwrite:
        raise ParamsError(
            f"输出文件已存在，如需覆盖请加 --overwrite: {output_path}"
        )


def _write_json_atomic(path, payload):
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_name(target.name + ".tmp")
    temp.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    os.replace(temp, target)


def _parse_documents(book):
    states = []
    for item in epub_io.content_documents(book):
        data = item.content or b""
        if not data.strip():
            continue
        root, decl, doctype, encoding = markup.parse_xhtml(data)
        body = markup.find_body(root)
        if body is None:
            continue
        doc_display = epub_io.display_path(book, item.get_name())
        segments = markup.extract_document_segments(
            root, doc_display, item.get_name()
        )
        states.append(
            {
                "item": item,
                "root": root,
                "decl": decl,
                "doctype": doctype,
                "encoding": encoding,
                "segments": segments,
                "changed": False,
            }
        )
    return states


def inspect_file(path):
    source = Path(path).resolve()
    book = epub_io.load_book(source)
    states = _parse_documents(book)
    segments = [segment for state in states for segment in state["segments"]]
    return {
        "file": str(source),
        "opf": book._opf_file
        or posixpath.join(book.FOLDER_NAME, "content.opf"),
        "version": book.version or "",
        "documents": sum(1 for _ in epub_io.content_documents(book)),
        "translatable_blocks": len(segments),
        "chars": sum(len(segment["text"]) for segment in segments),
        "metadata": epub_io.metadata_dict(book),
    }


def extract_file(path, target_lang, source_lang=None, output=None):
    target = validate_language(target_lang, "--target-lang")
    source = Path(path).resolve()
    book = epub_io.load_book(source)
    resolved_source = resolve_source_language(book, source_lang, required=True)
    states = _parse_documents(book)
    segments = [
        markup.public_segment(segment)
        for state in states
        for segment in state["segments"]
    ]
    payload = {
        "version": 1,
        "source_file": str(source),
        "source_lang": resolved_source,
        "target_lang": target,
        "segments": segments,
    }
    chars = sum(len(segment["text"]) for segment in segments)
    data = {
        "file": str(source),
        "source_lang": resolved_source,
        "target_lang": target,
        "documents": sum(1 for state in states if state["segments"]),
        "segment_count": len(segments),
        "chars": chars,
    }
    if output:
        output_path = Path(output).expanduser().resolve()
        _write_json_atomic(output_path, payload)
        data["output"] = str(output_path)
    else:
        data["segments"] = segments
    return data


def load_translations(path):
    target = Path(path)
    if not target.is_file():
        raise SkillError(
            f"翻译文件不存在: {target}",
            "translate.segments.invalid",
        )
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise SkillError(
            f"翻译文件格式错误: {exc}",
            "translate.segments.invalid",
        ) from exc
    if not isinstance(data, dict) or not isinstance(data.get("segments"), list):
        raise SkillError(
            "翻译文件缺少 segments 数组",
            "translate.segments.invalid",
        )
    entries = {}
    for item in data["segments"]:
        if not isinstance(item, dict):
            raise SkillError(
                "翻译文件段落项格式错误",
                "translate.segments.invalid",
            )
        segment_id = item.get("id")
        text = item.get("text")
        digest = item.get("source_hash")
        if (
            not isinstance(segment_id, str)
            or not segment_id
            or not isinstance(text, str)
            or not isinstance(digest, str)
            or not digest
        ):
            raise SkillError(
                "翻译文件段落缺少 id、text 或 source_hash",
                "translate.segments.invalid",
            )
        if segment_id in entries:
            raise SkillError(
                f"翻译文件包含重复段落: {segment_id}",
                "translate.segments.invalid",
            )
        if not text.strip():
            raise SkillError(
                f"翻译文本为空: {segment_id}",
                "translate.segments.invalid",
            )
        entries[segment_id] = {"text": text, "source_hash": digest}
    return {
        "target_lang": data.get("target_lang") or "",
        "entries": entries,
    }


def apply_translations_to_states(states, entries, target_lang, bilingual):
    applied = 0
    missing = 0
    degraded = []
    title_maps = {}
    for state in states:
        doc_name = state["item"].get_name()
        for segment in state["segments"]:
            entry = entries.get(segment["id"])
            if entry is None:
                missing += 1
                continue
            if entry["source_hash"] != segment["source_hash"]:
                raise SkillError(
                    f"段落哈希不匹配: {segment['id']}",
                    "translate.segments.invalid",
                )
            text = entry["text"]
            is_degraded = markup.apply_translation_to_block(
                segment["element"],
                text,
                segment["mapping"],
                target_lang,
                bilingual,
            )
            applied += 1
            state["changed"] = True
            if is_degraded:
                degraded.append(segment["id"])
            if segment["tag"] in ("h1", "h2", "h3", "h4", "h5", "h6"):
                original_title = markup.plain_text_of_tokens(segment["text"])
                translated_title = markup.plain_text_of_tokens(text)
                if original_title and translated_title:
                    title_maps.setdefault(doc_name, {})[
                        original_title
                    ] = translated_title
    return applied, missing, degraded, title_maps


def _serialize_changed(states):
    for state in states:
        if not state["changed"]:
            continue
        data = markup.serialize_xhtml(
            state["root"],
            state["decl"],
            state["doctype"],
            state["encoding"],
        )
        state["item"].set_content(data)


def _finish_book(book, target_lang, title_maps, output_path):
    epub_io.set_language(book, target_lang)
    epub_io.update_toc_titles(book, title_maps)
    epub_io.save_book(book, output_path)


def apply_file(
    path,
    translations_path,
    target_lang=None,
    bilingual=False,
    output=None,
    overwrite=False,
    dry_run=False,
):
    translations = load_translations(translations_path)
    resolved_target = target_lang or translations["target_lang"]
    if not resolved_target:
        raise ParamsError("缺少 --target-lang 或 translations 文件中的 target_lang")
    resolved_target = validate_language(resolved_target, "--target-lang")
    source, output_path = _resolve_output_path(path, output, resolved_target)
    if not dry_run:
        _check_output_writable(output_path, overwrite)
    book = epub_io.load_book(source)
    source_lang = resolve_source_language(book, None, required=False)
    states = _parse_documents(book)
    applied, missing, degraded, title_maps = apply_translations_to_states(
        states,
        translations["entries"],
        resolved_target,
        bilingual,
    )
    if not dry_run:
        _serialize_changed(states)
        _finish_book(book, resolved_target, title_maps, output_path)
    return {
        "file": str(source),
        "output": str(output_path),
        "source_lang": source_lang,
        "target_lang": resolved_target,
        "bilingual": bilingual,
        "segments": sum(len(state["segments"]) for state in states),
        "applied": applied,
        "missing": missing,
        "degraded": degraded,
        "dry_run": dry_run,
    }
