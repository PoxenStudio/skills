#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""WeLib skill JSON CLI."""

import argparse
import json
import os
import sys
import traceback

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

import welib_client as client_mod  # noqa: E402
from welib_client import Account, WelibClient, WelibError, normalize_md5  # noqa: E402

DEFAULT_TIMEOUT = 30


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


def check_int(name, value, low, high):
    if value is not None and not low <= value <= high:
        raise CliError("params.invalid", "%s must be between %d and %d" % (name, low, high))


def build_parser():
    parser = JsonArgumentParser(prog="welib_api.py",
                                description="WeLib search and download")
    parser.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("health")
    sub.add_parser("login")
    sub.add_parser("profile")

    search = sub.add_parser("search")
    search.add_argument("-q", "--query", default="")
    search.add_argument("--title", default="")
    search.add_argument("--author", default="")
    search.add_argument("--isbn", default="")
    search.add_argument("--md5", default="")
    search.add_argument("--page", type=int, default=1)
    search.add_argument("--limit", type=int, default=20)
    search.add_argument("--language", action="append", default=None)
    search.add_argument("--extension", action="append", default=None)
    search.add_argument("--year-from", type=int, default=None)
    search.add_argument("--year-to", type=int, default=None)
    search.add_argument("--order", choices=("newest", "oldest", "largest", "smallest"),
                        default=None)

    download = sub.add_parser("download")
    download.add_argument("--book-token", required=True)
    download.add_argument("--output", required=True)
    download.add_argument("--overwrite", action="store_true")
    download.add_argument("--max-mb", type=int, default=512)
    return parser


def dispatch(args, client):
    if args.command == "health":
        return client.health()
    if args.command == "login":
        return client.login()
    if args.command == "profile":
        return client.profile()
    if args.command == "search":
        check_int("page", args.page, 1, 100)
        check_int("limit", args.limit, 1, 50)
        check_int("year_from", args.year_from, 0, 2200)
        check_int("year_to", args.year_to, 0, 2200)
        md5 = normalize_md5(args.md5) if args.md5 else ""
        return client.search(
            query=args.query, title=args.title, author=args.author,
            isbn=args.isbn, md5=md5, page=args.page, limit=args.limit,
            languages=args.language,
            extensions=[item.lower() for item in args.extension] if args.extension else None,
            year_from=args.year_from, year_to=args.year_to, order=args.order)
    if args.command == "download":
        check_int("max_mb", args.max_mb, 1, 4096)
        output = os.path.abspath(os.path.expanduser(args.output))
        if os.path.exists(output) and not args.overwrite:
            raise CliError("output.exists", "output file exists; use --overwrite")
        return client.download_token(
            args.book_token, output, overwrite=args.overwrite,
            max_bytes=args.max_mb * 1024 * 1024, timeout=args.timeout)
    raise CliError("params.invalid", "unknown command")


def build_client(env, timeout=DEFAULT_TIMEOUT):
    entry = env.get("WELIB_ENTRY_URL") or client_mod.DEFAULT_ENTRY
    return WelibClient(entry, timeout=timeout, account=Account.from_env(env))


def main(argv=None, client=None, env=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    env = os.environ if env is None else env
    try:
        check_int("timeout", args.timeout, 5, 120)
        if client is None:
            client = build_client(env, timeout=args.timeout)
        emit({"err": "ok", "data": dispatch(args, client)}, 0)
    except CliError as exc:
        emit({"err": exc.code, "msg": exc.message}, 2 if exc.code == "params.invalid" else 1)
    except WelibError as exc:
        emit({"err": exc.code, "msg": exc.message}, 2 if exc.code.startswith("params.") else 1)
    except SystemExit:
        raise
    except Exception as exc:
        traceback.print_exc(file=sys.stderr)
        emit({"err": "welib.failed", "msg": str(exc)}, 1)


if __name__ == "__main__":
    main()
