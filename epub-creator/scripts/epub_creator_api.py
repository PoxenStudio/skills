#!/usr/bin/env python3
"""EPUB 生成 skill 的命令行入口。"""

import argparse
import json
import logging
import sys

from creator_lib import builder
from creator_lib.errors import CreatorError, ParamsError

LOG = logging.getLogger("epub_creator")


class JsonArgumentParser(argparse.ArgumentParser):
    def error(self, message):
        print(
            json.dumps(
                {"err": "params.invalid", "msg": message},
                ensure_ascii=False,
                indent=2,
            )
        )
        raise SystemExit(2)


def emit(payload, code=0):
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    raise SystemExit(code)


def build_parser():
    parser = JsonArgumentParser(description="将指定内容生成 EPUB 电子书")
    parser.add_argument("--verbose", action="store_true", help="输出调试日志到 stderr")
    groups = parser.add_subparsers(
        dest="command",
        required=True,
        parser_class=JsonArgumentParser,
    )

    create = groups.add_parser(
        "create",
        help="从 JSON 项目文件或 Markdown 文件生成 EPUB",
    )
    source = create.add_mutually_exclusive_group(required=True)
    source.add_argument("--project", help="JSON 项目文件路径")
    source.add_argument("--content", help="Markdown 内容文件路径")
    create.add_argument("--title", help="书名，Markdown 模式必填")
    create.add_argument("--author", action="append", default=[], help="作者，可重复")
    create.add_argument("--language", help="语言，默认 zh-CN")
    create.add_argument("--publisher", help="出版社")
    create.add_argument("--date", help="出版日期")
    create.add_argument("--identifier", help="唯一标识，默认生成 urn:uuid")
    create.add_argument("--description", help="内容简介")
    create.add_argument("--tag", action="append", default=[], help="标签，可重复")
    create.add_argument("--cover", help="封面图片路径，支持 JPG/PNG/GIF/WEBP/SVG")
    create.add_argument("--css", help="自定义 CSS 文件路径")
    create.add_argument(
        "--split-level",
        type=int,
        default=None,
        help="Markdown 分章标题级别，默认 1",
    )
    create.add_argument("--output", help="输出 EPUB 路径")
    create.add_argument("--overwrite", action="store_true", help="允许覆盖已存在的输出文件")
    return parser


def _run_create(args):
    if args.project:
        unsupported = []
        if args.title is not None:
            unsupported.append("--title")
        if args.author:
            unsupported.append("--author")
        if args.language is not None:
            unsupported.append("--language")
        if args.publisher is not None:
            unsupported.append("--publisher")
        if args.date is not None:
            unsupported.append("--date")
        if args.identifier is not None:
            unsupported.append("--identifier")
        if args.description is not None:
            unsupported.append("--description")
        if args.tag:
            unsupported.append("--tag")
        if args.split_level is not None:
            unsupported.append("--split-level")
        if unsupported:
            raise ParamsError(
                f"项目模式不支持参数: {', '.join(unsupported)}"
            )
        return builder.create_from_project(
            args.project,
            output=args.output,
            cover=args.cover,
            css=args.css,
            overwrite=args.overwrite,
        )
    if not args.output:
        raise ParamsError("Markdown 模式必须提供 --output")
    split_level = 1 if args.split_level is None else args.split_level
    return builder.create_from_markdown(
        args.content,
        args.title,
        args.output,
        authors=args.author,
        language=args.language,
        publisher=args.publisher,
        date=args.date,
        identifier=args.identifier,
        description=args.description,
        tags=args.tag,
        cover=args.cover,
        css=args.css,
        split_level=split_level,
        overwrite=args.overwrite,
    )


def main():
    args = build_parser().parse_args()
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.WARNING,
        format="[%(levelname)s] %(message)s",
        stream=sys.stderr,
    )
    try:
        if args.command == "create":
            data = _run_create(args)
        else:
            raise ParamsError("未知命令")
        emit({"err": "ok", "data": data})
    except ParamsError as exc:
        emit({"err": "params.invalid", "msg": str(exc)}, 2)
    except CreatorError as exc:
        emit({"err": exc.code, "msg": str(exc)}, 1)
    except Exception as exc:
        LOG.exception("未处理的错误")
        emit({"err": "epub.failed", "msg": str(exc)}, 1)


if __name__ == "__main__":
    main()
