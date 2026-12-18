#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""zlibrary skill 命令行入口：独立访问 Z-Library（搜索 / 下载 / 上传草稿）。"""

import argparse
import json
import logging
import os
import sys
import traceback

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

import zlibrary_client as client_mod  # noqa: E402
from zlibrary_client import Account, ZlibClient, ZlibError  # noqa: E402

DEFAULT_TIMEOUT = 30
DEFAULT_PAGE_LIMIT = 20
LOG = logging.getLogger("zlibrary")


class CliError(Exception):
    def __init__(self, code, message=""):
        super(CliError, self).__init__(message or code)
        self.code = code
        self.message = message or code


class JsonArgumentParser(argparse.ArgumentParser):
    def error(self, message):
        emit({"err": "params.invalid", "msg": str(message)}, 2)


def emit(payload, code=0):
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    raise SystemExit(code)


def _check_int_range(name, value, low, high):
    if value is None:
        return
    if value < low or value > high:
        raise CliError(
            "params.invalid", "%s 必须在 %d 到 %d 之间" % (name, low, high))


def build_parser():
    parser = JsonArgumentParser(
        prog="zlibrary_api.py",
        description="独立 Z-Library 工具：搜索、下载电子书到本地、上传草稿并确认发布")
    parser.add_argument("--verbose", action="store_true",
                        help="向 stderr 输出调试日志（放在子命令之前）")
    parser.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT,
                        help="网络请求超时秒数，5-120，默认 30")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("health", help="测试入口跳转、最终域名与 EAPI 是否可用")
    sub.add_parser("profile", help="查看当前账号信息与下载额度")

    search = sub.add_parser("search", help="搜索 Z-Library")
    search.add_argument("-q", "--query", required=True,
                        help="书名/作者/ISBN 关键词")
    search.add_argument("--page", type=int, default=1,
                        help="页码，1-100，默认 1")
    search.add_argument("--limit", type=int, default=DEFAULT_PAGE_LIMIT,
                        help="每页条数，1-50，默认 20")
    search.add_argument("--language", action="append", default=None,
                        help="语言代码，可重复：zh/en/ja/...")
    search.add_argument("--extension", action="append", default=None,
                        help="格式过滤，可重复：epub/pdf/mobi/...")
    search.add_argument("--year-from", type=int, default=None, help="起始年份")
    search.add_argument("--year-to", type=int, default=None, help="结束年份")
    search.add_argument("--order", choices=("newest", "oldest", "largest", "smallest"),
                        default=None, help="排序")
    search.add_argument("--exact", action="store_true", help="精确匹配")

    download = sub.add_parser("download", help="下载 search 返回的书到本地文件")
    download.add_argument("--book-token", required=True,
                          help="search 返回的 book_token")
    download.add_argument("--output", required=True,
                          help="输出电子书文件路径（父目录不存在时自动创建）")
    download.add_argument("--overwrite", action="store_true",
                          help="输出文件已存在时允许覆盖")
    download.add_argument("--max-mb", type=int, default=512,
                          help="下载大小上限（MB），1-4096，默认 512")

    sub.add_parser("uploads", help="查看当前账号的草稿箱")

    sub.add_parser("uploaded", help="查看当前账号的已上传列表与审核状态")

    upload = sub.add_parser("upload", help="上传本地电子书为 Z-Library 草稿（不发布）")
    upload.add_argument("--file", required=True,
                        help="本地电子书路径（pdf/fb2/epub/lit/mobi/djvu/djv/"
                             "txt/rtf/azw/azw3/cbz）")

    save = sub.add_parser("upload-save", help="修改草稿元数据（只传要改的字段）")
    save.add_argument("--id", required=True, dest="temp_id",
                      help="草稿的临时书目 id（upload 或 uploads 返回）")
    for field, help_text in (
            ("title", "书名"),
            ("author", "作者"),
            ("publisher", "出版社"),
            ("series", "丛书"),
            ("volume", "卷"),
            ("edition", "版本"),
            ("year", "年份"),
            ("pages", "页数"),
            ("language", "语言"),
            ("isbn", "ISBN，逗号分隔"),
            ("categories", "分类，逗号分隔"),
            ("description", "简介")):
        save.add_argument("--" + field, default=None, help=help_text)
    save.add_argument("--adult", action=argparse.BooleanOptionalAction,
                      default=None, help="是否成人内容（--adult / --no-adult）")

    cover = sub.add_parser("upload-cover", help="为草稿上传自定义封面")
    cover.add_argument("--id", required=True, dest="temp_id",
                       help="草稿的临时书目 id")
    cover.add_argument("--file", required=True,
                       help="封面图片路径（jpg/jpeg/png/webp）")

    confirm = sub.add_parser("upload-confirm",
                             help="确认提交发布草稿（公开发布；必须显式传入 --confirm-publish）")
    confirm.add_argument("--id", required=True, dest="temp_id",
                         help="草稿的临时书目 id")
    confirm.add_argument("--content-type", default="book",
                         help="内容类型，默认 book")
    confirm.add_argument("--confirm-publish", action="store_true",
                         help="显式确认要发布；不传会拒绝")

    discard = sub.add_parser("upload-discard", help="放弃并删除草稿")
    discard.add_argument("--id", required=True, dest="temp_id",
                         help="草稿的临时书目 id")
    return parser


def dispatch(args, client):
    command = args.command
    if command == "health":
        return client.health()
    if command == "profile":
        return client.profile()
    if command == "search":
        _check_int_range("page", args.page, 1, 100)
        _check_int_range("limit", args.limit, 1, 50)
        _check_int_range("year_from", args.year_from, 0, 2200)
        _check_int_range("year_to", args.year_to, 0, 2200)
        filters = {}
        if args.language:
            filters["languages"] = list(args.language)
        if args.extension:
            filters["extensions"] = [str(item).lower() for item in args.extension]
        if args.year_from is not None:
            filters["year_from"] = args.year_from
        if args.year_to is not None:
            filters["year_to"] = args.year_to
        if args.order:
            filters["order"] = args.order
        if args.exact:
            filters["exact"] = True
        return client.search(args.query, page=args.page, limit=args.limit,
                             filters=filters)
    if command == "download":
        _check_int_range("max_mb", args.max_mb, 1, 4096)
        output = os.path.abspath(os.path.expanduser(str(args.output)))
        if os.path.exists(output) and not args.overwrite:
            raise CliError(
                "output.exists",
                "输出文件已存在（加 --overwrite 覆盖）: %s" % output)
        return client.download_token(
            args.book_token, output, overwrite=args.overwrite,
            max_bytes=args.max_mb * 1024 * 1024, timeout=args.timeout)
    if command == "uploads":
        drafts = client.fetch_drafts()
        return {"drafts": drafts, "count": len(drafts)}
    if command == "uploaded":
        items = client.fetch_uploaded()
        return {"uploaded": items, "count": len(items)}
    if command == "upload":
        return client.upload_create(args.file)
    if command == "upload-save":
        updates = {}
        for field in ("title", "author", "publisher", "series", "volume",
                      "edition", "year", "pages", "language", "isbn",
                      "categories", "description"):
            value = getattr(args, field)
            if value is not None:
                updates[field] = value
        if args.adult is not None:
            updates["adult"] = bool(args.adult)
        if not updates:
            raise CliError("params.invalid", "至少提供一个要修改的字段")
        return client.upload_save(args.temp_id, updates)
    if command == "upload-cover":
        return client.upload_cover(args.temp_id, args.file)
    if command == "upload-confirm":
        if not args.confirm_publish:
            raise CliError(
                "params.invalid",
                "发布必须显式传入 --confirm-publish")
        return client.upload_confirm(args.temp_id,
                                      content_type=args.content_type)
    if command == "upload-discard":
        return client.upload_discard(args.temp_id)
    raise CliError("params.invalid", "未知命令: %s" % command)


def build_client(env, timeout=DEFAULT_TIMEOUT):
    entry = env.get("ZLIBRARY_ENTRY_URL") or client_mod.DEFAULT_ENTRY
    dns_mode = str(env.get("ZLIBRARY_DNS_MODE", "auto")).strip().lower()
    if dns_mode not in ("auto", "system", "doh"):
        dns_mode = "auto"
    account = Account.from_env(env)
    return ZlibClient(entry, dns_mode=dns_mode, timeout=timeout,
                      account=account)


def main(argv=None, client=None, env=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    if getattr(args, "verbose", False):
        logging.basicConfig(
            stream=sys.stderr, level=logging.DEBUG,
            format="%(levelname)s %(message)s")
    env = os.environ if env is None else env
    try:
        _check_int_range("timeout", args.timeout, 5, 120)
        if client is None:
            client = build_client(env, timeout=args.timeout)
        data = dispatch(args, client)
        emit({"err": "ok", "data": data}, 0)
    except CliError as exc:
        code = 2 if exc.code in ("params.invalid",) else 1
        emit({"err": exc.code, "msg": exc.message}, code)
    except ZlibError as exc:
        code = 2 if str(exc.code).startswith("params.") else 1
        emit({"err": exc.code, "msg": exc.message}, code)
    except SystemExit:
        raise
    except Exception as exc:
        traceback.print_exc(file=sys.stderr)
        emit({"err": "zlibrary.failed", "msg": str(exc)}, 1)


if __name__ == "__main__":
    main()
