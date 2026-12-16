#!/usr/bin/env python3
"""EPUB 翻译 skill 的命令行入口。"""

import argparse
import json
import logging
import sys

from translator_lib import pipeline
from translator_lib.errors import ParamsError, SkillError

LOG = logging.getLogger("epub_translator")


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
    parser = JsonArgumentParser(description="EPUB 翻译：提取段落与回填译文")
    parser.add_argument("--verbose", action="store_true", help="输出调试日志到 stderr")
    groups = parser.add_subparsers(
        dest="command",
        required=True,
        parser_class=JsonArgumentParser,
    )

    inspect_parser = groups.add_parser("inspect", help="查看 EPUB 元数据和可翻译内容概况")
    inspect_parser.add_argument("--file", required=True, help="EPUB 文件路径")

    extract_parser = groups.add_parser("extract", help="提取可翻译段落，输出 segments JSON")
    extract_parser.add_argument("--file", required=True, help="EPUB 文件路径")
    extract_parser.add_argument("--target-lang", required=True, help="目标语言，如 zh-CN")
    extract_parser.add_argument("--source-lang", help="来源语言；缺省读元数据")
    extract_parser.add_argument("--output", help="segments 文件输出路径；不传时输出到 stdout")

    apply_parser = groups.add_parser("apply", help="把翻译结果回填到 EPUB 并写回")
    apply_parser.add_argument("--file", required=True, help="EPUB 文件路径")
    apply_parser.add_argument("--translations", required=True, help="translations JSON 路径")
    apply_parser.add_argument("--target-lang", help="目标语言；缺省读 translations 文件")
    apply_parser.add_argument(
        "--bilingual",
        action="store_true",
        help="段落级双语共存，默认只输出译文",
    )
    apply_parser.add_argument("--output", help="输出路径，默认 <原文件名>.<目标语言>.epub")
    apply_parser.add_argument("--overwrite", action="store_true", help="允许覆盖已存在的输出文件")
    apply_parser.add_argument("--dry-run", action="store_true", help="只校验匹配情况，不写文件")

    return parser


def main():
    args = build_parser().parse_args()
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.WARNING,
        format="[%(levelname)s] %(message)s",
        stream=sys.stderr,
    )
    try:
        if args.command == "inspect":
            data = pipeline.inspect_file(args.file)
        elif args.command == "extract":
            data = pipeline.extract_file(
                args.file,
                args.target_lang,
                source_lang=args.source_lang,
                output=args.output,
            )
        elif args.command == "apply":
            data = pipeline.apply_file(
                args.file,
                args.translations,
                target_lang=args.target_lang,
                bilingual=args.bilingual,
                output=args.output,
                overwrite=args.overwrite,
                dry_run=args.dry_run,
            )
        else:
            raise ParamsError("未知命令")
        emit({"err": "ok", "data": data})
    except ParamsError as exc:
        emit({"err": "params.invalid", "msg": str(exc)}, 2)
    except SkillError as exc:
        emit({"err": exc.code, "msg": str(exc)}, 1)
    except Exception as exc:
        LOG.exception("未处理的错误")
        emit({"err": "translate.failed", "msg": str(exc)}, 1)


if __name__ == "__main__":
    main()
