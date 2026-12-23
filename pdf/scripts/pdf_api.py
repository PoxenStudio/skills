#!/usr/bin/env python3
"""Inspect PDF metadata and pages, update metadata, and render pages as images."""

import argparse
import json
import logging
import os
import stat
import sys
import tempfile
from pathlib import Path

import pymupdf

LOG = logging.getLogger("pdf")
MAX_DPI = 1200
METADATA_FIELDS = {
    "title": "title",
    "author": "author",
    "subject": "subject",
    "keywords": "keywords",
    "creator": "creator",
    "producer": "producer",
    "creation_date": "creationDate",
    "mod_date": "modDate",
}


class ParamsError(Exception):
    """A command-line value is invalid."""


class PdfError(Exception):
    def __init__(self, message, code="pdf.failed"):
        super().__init__(message)
        self.code = code


class JsonArgumentParser(argparse.ArgumentParser):
    def error(self, message):
        emit({"err": "params.invalid", "msg": message}, 2)


def emit(payload, code=0):
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    raise SystemExit(code)


def open_pdf(file_path):
    path = Path(file_path).expanduser()
    if not path.is_file():
        raise PdfError(f"文件不存在: {path}", "pdf.not_found")
    try:
        doc = pymupdf.open(path)
    except Exception as exc:
        raise PdfError(f"PDF 打开失败: {exc}", "pdf.invalid") from exc
    if not doc.is_pdf:
        doc.close()
        raise PdfError("输入文件不是 PDF", "pdf.invalid")
    if doc.needs_pass:
        doc.close()
        raise PdfError("PDF 受密码保护；当前命令不支持解密", "pdf.invalid")
    return doc


def normalize_metadata(metadata):
    metadata = metadata or {}
    return {
        "format": metadata.get("format") or "",
        "encryption": metadata.get("encryption"),
        "title": metadata.get("title") or "",
        "author": metadata.get("author") or "",
        "subject": metadata.get("subject") or "",
        "keywords": metadata.get("keywords") or "",
        "creator": metadata.get("creator") or "",
        "producer": metadata.get("producer") or "",
        "creation_date": metadata.get("creationDate") or "",
        "mod_date": metadata.get("modDate") or "",
        "trapped": metadata.get("trapped") or "",
    }


def parse_page_spec(page_spec, page_count):
    if page_spec is None:
        return list(range(1, min(page_count, 10) + 1))
    if not page_spec.strip():
        raise ParamsError("--pages 不能为空")

    pages = []
    seen = set()
    for entry in page_spec.split(","):
        entry = entry.strip()
        if not entry:
            raise ParamsError("--pages 包含空页码")
        if "-" in entry:
            parts = entry.split("-")
            if len(parts) != 2 or not all(part.strip().isdigit() for part in parts):
                raise ParamsError(f"页码范围无效: {entry}")
            start, end = (int(part.strip()) for part in parts)
            if start > end:
                raise ParamsError(f"页码范围必须递增: {entry}")
            selected = range(start, end + 1)
        elif entry.isdigit():
            selected = (int(entry),)
        else:
            raise ParamsError(f"页码无效: {entry}")

        for page_number in selected:
            if page_number < 1 or page_number > page_count:
                raise ParamsError(
                    f"页码超出范围: {page_number}（PDF 共 {page_count} 页）"
                )
            if page_number in seen:
                raise ParamsError(f"页码重复: {page_number}")
            seen.add(page_number)
            pages.append(page_number)
    return pages


def image_info(doc, page):
    images = []
    image_formats = {}
    for info in page.get_image_info(xrefs=True):
        xref = info.get("xref", 0)
        if xref and xref not in image_formats:
            image_formats[xref] = doc.extract_image(xref).get("ext")
        images.append(
            {
                "xref": xref,
                "format": image_formats.get(xref),
                "width": info["width"],
                "height": info["height"],
                "colorspace": info.get("cs-name"),
                "color_components": info.get("colorspace"),
                "bits_per_component": info.get("bpc"),
                "xres": info.get("xres"),
                "yres": info.get("yres"),
                "size_bytes": info.get("size"),
                "bbox": [round(value, 2) for value in info["bbox"]],
            }
        )
    return images


def font_info(page):
    fonts = []
    for font in page.get_fonts(full=True):
        xref, extension, font_type, basefont, resource_name, encoding, referencer = font
        fonts.append(
            {
                "xref": xref,
                "extension": extension,
                "type": font_type,
                "basefont": basefont,
                "resource_name": resource_name,
                "encoding": encoding,
                "referencer": referencer,
            }
        )
    return fonts


def inspect_pdf(file_path, page_spec):
    path = Path(file_path).expanduser().resolve()
    doc = open_pdf(path)
    try:
        page_numbers = parse_page_spec(page_spec, doc.page_count)
        pages = []
        for page_number in page_numbers:
            page = doc.load_page(page_number - 1)
            rect = page.rect
            pages.append(
                {
                    "page": page_number,
                    "width_points": round(rect.width, 2),
                    "height_points": round(rect.height, 2),
                    "rotation": page.rotation,
                    "fonts": font_info(page),
                    "images": image_info(doc, page),
                }
            )
        return {
            "file": str(path),
            "size_bytes": path.stat().st_size,
            "page_count": doc.page_count,
            "pdf_version": (doc.metadata or {}).get("format") or "",
            "encryption": (doc.metadata or {}).get("encryption"),
            "metadata": normalize_metadata(doc.metadata),
            "pages": pages,
        }
    finally:
        doc.close()


def get_metadata(file_path):
    path = Path(file_path).expanduser().resolve()
    doc = open_pdf(path)
    try:
        return {
            "file": str(path),
            "metadata": normalize_metadata(doc.metadata),
        }
    finally:
        doc.close()


def metadata_output_path(source, output):
    source_path = Path(source).expanduser().resolve()
    if output:
        target = Path(output).expanduser().resolve()
    else:
        target = source_path.with_name(f"{source_path.stem}_updated.pdf")
    if not target.parent.is_dir():
        raise ParamsError(f"输出目录不存在: {target.parent}")
    if target.exists() and target.is_dir():
        raise ParamsError(f"输出路径是目录: {target}")
    return source_path, target


def save_pdf_atomically(doc, target, source):
    file_descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{target.stem}.", suffix=".pdf", dir=target.parent
    )
    os.close(file_descriptor)
    try:
        doc.save(temporary_name)
        permission_source = target if target.exists() else source
        os.chmod(
            temporary_name,
            stat.S_IMODE(permission_source.stat().st_mode),
        )
    except Exception:
        Path(temporary_name).unlink(missing_ok=True)
        raise
    return Path(temporary_name)


def set_metadata(args):
    source, target = metadata_output_path(args.file, args.output)
    changed = {}
    for argument, metadata_key in METADATA_FIELDS.items():
        value = getattr(args, argument)
        if value is not None:
            changed[metadata_key] = value
    if not changed:
        raise ParamsError("metadata set 至少需要提供一个元数据字段")

    doc = open_pdf(source)
    temporary_path = None
    try:
        metadata = dict(doc.metadata or {})
        metadata.update(changed)
        doc.set_metadata(metadata)
        temporary_path = save_pdf_atomically(doc, target, source)
    except Exception as exc:
        if isinstance(exc, PdfError):
            raise
        raise PdfError(f"PDF 元数据写入失败: {exc}") from exc
    finally:
        doc.close()

    try:
        os.replace(temporary_path, target)
    except OSError as exc:
        temporary_path.unlink(missing_ok=True)
        raise PdfError(f"输出文件写入失败: {exc}") from exc

    result_doc = open_pdf(target)
    try:
        return {
            "file": str(source),
            "updated": list(changed),
            "output": str(target),
            "metadata": normalize_metadata(result_doc.metadata),
        }
    finally:
        result_doc.close()


def export_pages(args):
    source = Path(args.file).expanduser().resolve()
    output_dir = Path(args.output_dir).expanduser().resolve() if args.output_dir else (
        source.parent / f"{source.stem}_pages"
    )
    if not 1 <= args.dpi <= MAX_DPI:
        raise ParamsError(f"--dpi 必须在 1 到 {MAX_DPI} 之间")

    doc = open_pdf(source)
    try:
        page_numbers = parse_page_spec(args.pages, doc.page_count)
        if not output_dir.exists():
            try:
                output_dir.mkdir(parents=True)
            except OSError as exc:
                raise PdfError(f"无法创建输出目录: {exc}") from exc
        if not output_dir.is_dir():
            raise ParamsError(f"输出路径不是目录: {output_dir}")
        extension = "jpg" if args.format == "jpeg" else "png"
        files = []
        for page_number in page_numbers:
            page = doc.load_page(page_number - 1)
            pixmap = page.get_pixmap(
                dpi=args.dpi,
                colorspace=pymupdf.csRGB,
                alpha=False,
            )
            image_path = output_dir / f"page-{page_number:04d}.{extension}"
            pixmap.save(image_path)
            files.append(
                {
                    "page": page_number,
                    "file": str(image_path),
                    "width": pixmap.width,
                    "height": pixmap.height,
                }
            )
        return {
            "file": str(source),
            "output_dir": str(output_dir),
            "format": args.format,
            "dpi": args.dpi,
            "exported": len(files),
            "files": files,
        }
    except OSError as exc:
        raise PdfError(f"页面图片写入失败: {exc}") from exc
    finally:
        doc.close()


def build_parser():
    parser = JsonArgumentParser(description="PDF 元数据、页面信息与图片导出")
    parser.add_argument("--verbose", action="store_true", help="向 stderr 输出调试日志")
    groups = parser.add_subparsers(dest="group", required=True)

    info = groups.add_parser("info", help="读取 PDF 和页面基本信息")
    info.add_argument("--file", required=True, help="PDF 文件路径")
    info.add_argument("--pages", help="页码列表或范围，如 1,3-5；默认前 10 页")

    metadata = groups.add_parser("metadata", help="PDF 元数据读写")
    metadata_sub = metadata.add_subparsers(dest="action", required=True)
    metadata_get = metadata_sub.add_parser("get", help="读取元数据")
    metadata_get.add_argument("--file", required=True, help="PDF 文件路径")
    metadata_set_parser = metadata_sub.add_parser("set", help="写入元数据")
    metadata_set_parser.add_argument("--file", required=True, help="PDF 文件路径")
    metadata_set_parser.add_argument("--title", help="标题")
    metadata_set_parser.add_argument("--author", help="作者")
    metadata_set_parser.add_argument("--subject", help="主题")
    metadata_set_parser.add_argument("--keywords", help="关键词")
    metadata_set_parser.add_argument("--creator", help="创建应用")
    metadata_set_parser.add_argument("--producer", help="PDF 生成程序")
    metadata_set_parser.add_argument("--creation-date", dest="creation_date", help="创建日期")
    metadata_set_parser.add_argument("--mod-date", dest="mod_date", help="修改日期")
    metadata_set_parser.add_argument(
        "--output", help="输出路径；默认为同目录下的 <文件名>_updated.pdf"
    )

    pages = groups.add_parser("pages", help="导出页面图片")
    pages_sub = pages.add_subparsers(dest="action", required=True)
    export = pages_sub.add_parser("export", help="将指定页渲染为图片")
    export.add_argument("--file", required=True, help="PDF 文件路径")
    export.add_argument("--pages", help="页码列表或范围，如 1,3-5；默认前 10 页")
    export.add_argument(
        "--format", choices=("png", "jpeg"), default="png", help="图片格式，默认 png"
    )
    export.add_argument("--dpi", type=int, default=150, help=f"渲染 DPI，默认 150，最大 {MAX_DPI}")
    export.add_argument("--output-dir", help="输出目录，默认 <PDF 文件名>_pages")
    return parser


def main():
    args = build_parser().parse_args()
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.WARNING,
        format="[%(levelname)s] %(message)s",
        stream=sys.stderr,
    )
    try:
        if args.group == "info":
            emit({"err": "ok", "data": inspect_pdf(args.file, args.pages)})
        if args.group == "metadata" and args.action == "get":
            emit({"err": "ok", "data": get_metadata(args.file)})
        if args.group == "metadata" and args.action == "set":
            emit({"err": "ok", "data": set_metadata(args)})
        if args.group == "pages" and args.action == "export":
            emit({"err": "ok", "data": export_pages(args)})
        raise ParamsError("未知命令")
    except ParamsError as exc:
        emit({"err": "params.invalid", "msg": str(exc)}, 2)
    except PdfError as exc:
        emit({"err": exc.code, "msg": str(exc)}, 1)
    except Exception as exc:
        LOG.exception("未处理的错误")
        emit({"err": "pdf.failed", "msg": str(exc)}, 1)


if __name__ == "__main__":
    main()
