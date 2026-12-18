#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""zlibrary skill 的命令行入口：通过 MyBooks 的 zlibrary 外置工具
搜索/下载入库 Z-Library，以及上传本地电子书为草稿并确认发布。

环境变量：
    MYBOOKS_HOST        MyBooks 服务地址（如 http://127.0.0.1:8082）
    MYBOOKS_USER        管理员账号
    MYBOOKS_PASSWORD    管理员密码
    MYBOOKS_SSL_VERIFY  可选，false 时不校验自签名证书
    MYBOOKS_ALLOW_INSECURE_HTTP  可选，true 时允许向非内网地址发明文 http

Stdout 只输出一个 JSON 对象；调试日志走 stderr。
"""

import argparse
import ipaddress
import json
import logging
import os
import sys
import traceback
import urllib.parse

import requests

TOOL_PREFIX = "/api/toolbox/tool/zlibrary"
REQUIRED_ENV_VARS = ("MYBOOKS_HOST", "MYBOOKS_USER", "MYBOOKS_PASSWORD")
UPLOAD_EXTENSIONS = {
    "pdf", "fb2", "epub", "lit", "mobi", "djvu", "djv",
    "txt", "rtf", "azw", "azw3", "cbz",
}
COVER_EXTENSIONS = {"jpg", "jpeg", "png", "webp"}
LOG = logging.getLogger("zlibrary")


class CliError(Exception):
    def __init__(self, code, message=""):
        super(CliError, self).__init__(message or code)
        self.code = code
        self.message = message or code


class JsonArgumentParser(argparse.ArgumentParser):
    """参数错误也按统一 JSON 信封输出，退出码 2。"""

    def error(self, message):
        emit({"err": "params.invalid", "msg": str(message)}, 2)


def emit(payload, code=0):
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    raise SystemExit(code)


def validate_host(host):
    raw = str(host or "").strip()
    parsed = urllib.parse.urlparse(raw)
    if (parsed.scheme not in ("http", "https") or not parsed.hostname
            or parsed.username or parsed.password):
        raise CliError(
            "params.invalid",
            "MYBOOKS_HOST 必须形如 http(s)://host[:port]，且不能内嵌账号密码")
    allow_http = str(
        os.environ.get("MYBOOKS_ALLOW_INSECURE_HTTP", "false")
    ).strip().lower() in ("true", "1", "yes")
    if parsed.scheme == "http" and not allow_http:
        name = parsed.hostname
        try:
            ip = ipaddress.ip_address(name)
            local = ip.is_loopback or ip.is_private or ip.is_link_local
        except ValueError:
            local = name == "localhost" or name.endswith(".local")
        if not local:
            raise CliError(
                "params.invalid",
                "拒绝向非内网地址发送明文 http 凭据；请改用 https，"
                "或显式设置 MYBOOKS_ALLOW_INSECURE_HTTP=true")
    return "%s://%s%s" % (
        parsed.scheme, parsed.netloc, parsed.path.rstrip("/"))


def _env_verify_ssl(env):
    value = str(env.get("MYBOOKS_SSL_VERIFY", "true")).strip().lower()
    return value not in ("false", "0", "no", "off")


class MyBooksClient(object):
    """MyBooks REST 客户端：自动登录并在 user.need_login 时重登录一次。"""

    def __init__(self, host, username, password, verify_ssl=True, timeout=60):
        self.host = validate_host(host)
        self.username = username
        self.password = password
        self.verify_ssl = verify_ssl
        self.timeout = timeout
        self.session_cookies = {}

    def sign_in(self):
        url = self.host + "/api/user/sign_in"
        try:
            resp = requests.post(
                url,
                data={"username": self.username, "password": self.password},
                timeout=min(self.timeout, 30),
                verify=self.verify_ssl,
                allow_redirects=False,
            )
            resp.raise_for_status()
            result = resp.json()
        except requests.RequestException as exc:
            raise CliError(
                "httprequest.mybooks.login_failed",
                "登录 %s 失败: %s" % (self.host, _short_error(exc)))
        except ValueError:
            raise CliError(
                "httprequest.mybooks.login_failed",
                "登录 %s 返回的不是合法 JSON" % self.host)
        if not isinstance(result, dict) or result.get("err") != "ok":
            raise CliError(
                "httprequest.mybooks.login_failed",
                "登录失败: %s" % _safe_server_message(result))
        self.session_cookies.update(resp.cookies.get_dict())

    def _request(self, method, path, *, json_body=None, data=None,
                 files=None, timeout=None):
        url = self.host + path
        kwargs = {
            "cookies": self.session_cookies,
            "timeout": timeout or self.timeout,
            "verify": self.verify_ssl,
        }
        if json_body is not None:
            kwargs["json"] = json_body
        if data is not None:
            kwargs["data"] = data
        if files is not None:
            kwargs["files"] = files
        try:
            resp = requests.request(method, url, **kwargs)
        except requests.RequestException as exc:
            raise CliError(
                "httprequest.mybooks.failed",
                "%s %s 失败: %s" % (method, path, _short_error(exc)))
        try:
            payload = resp.json()
        except ValueError:
            raise CliError(
                "httprequest.mybooks.failed",
                "%s %s 返回非 JSON（HTTP %d）" % (
                    method, path, resp.status_code))
        if not isinstance(payload, dict):
            raise CliError(
                "httprequest.mybooks.failed",
                "%s %s 返回结构异常" % (method, path))
        return payload

    def call(self, method, path, **kwargs):
        result = self._request(method, TOOL_PREFIX + path, **kwargs)
        if result.get("err") == "user.need_login":
            self.sign_in()
            result = self._request(method, TOOL_PREFIX + path, **kwargs)
        return result


def _short_error(exc):
    text = str(exc or "")
    return text[:300]


def _safe_server_message(payload):
    if not isinstance(payload, dict):
        return "未知错误"
    code = payload.get("err") or "unknown"
    msg = payload.get("msg") or ""
    return ("%s: %s" % (code, msg)) if msg else str(code)


def _check_int_range(name, value, low, high):
    if value is None:
        return
    if value < low or value > high:
        raise CliError(
            "params.invalid", "%s 必须在 %d 到 %d 之间" % (name, low, high))


def _check_local_file(path, allowed_exts, label):
    raw = str(path or "").strip()
    if not raw or not os.path.isfile(raw):
        raise CliError("params.invalid", "%s不存在: %s" % (label, raw))
    ext = os.path.splitext(raw)[1].lower().lstrip(".")
    if ext not in allowed_exts:
        raise CliError(
            "params.invalid",
            "%s扩展名 .%s 不支持；允许：%s" % (
                label, ext or "?", ", ".join(sorted(allowed_exts))))
    LOG.info("local %s: %s", label, raw)
    return raw


def build_parser():
    parser = JsonArgumentParser(
        prog="zlibrary_api.py",
        description="MyBooks zlibrary 外置工具客户端：搜索/下载入库/上传 Z-Library")
    parser.add_argument(
        "--verbose", action="store_true",
        help="向 stderr 输出调试日志（放在子命令之前）")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("config", help="读取 zlibrary 工具配置（账号密钥已由服务端掩码）")
    sub.add_parser("health", help="探测入口与最终域名、EAPI 是否可用")
    sub.add_parser("accounts", help="列出号池账号状态与剩余额度（掩码）")

    search = sub.add_parser("search", help="搜索 Z-Library")
    search.add_argument("-q", "--query", required=True, help="书名/作者/ISBN 关键词")
    search.add_argument("--page", type=int, default=1, help="页码，1-100，默认 1")
    search.add_argument("--language", action="append", default=None,
                        help="语言代码，可重复：zh/en/ja/...（服务端映射为英文名）")
    search.add_argument("--extension", action="append", default=None,
                        help="格式过滤，可重复：epub/pdf/mobi/...")
    search.add_argument("--year-from", type=int, default=None, help="起始年份")
    search.add_argument("--year-to", type=int, default=None, help="结束年份")
    search.add_argument("--order", choices=("newest", "oldest", "largest", "smallest"),
                        default=None, help="排序")
    search.add_argument("--exact", action="store_true", help="精确匹配")

    download = sub.add_parser("download", help="下载搜索结果并自动入库（异步任务）")
    download.add_argument("--book-token", required=True,
                          help="search 返回的 book_token")
    download.add_argument("--account-id", default=None,
                          help="指定号池账号 id（默认按轮换规则自动选）")

    sub.add_parser("progress", help="查看下载/入库任务进度")

    cancel = sub.add_parser("cancel", help="取消指定下载任务")
    cancel.add_argument("--job-id", required=True, help="download 返回的 job_id")

    sub.add_parser("uploads", help="列出当前进程内的 Z-Library 上传草稿")

    upload = sub.add_parser("upload", help="上传本地电子书为 Z-Library 草稿（不发布）")
    upload.add_argument("--file", required=True,
                        help="用户明确给出的电子书路径（pdf/fb2/epub/lit/mobi/"
                             "djvu/djv/txt/rtf/azw/azw3/cbz）")
    upload.add_argument("--account-id", default=None,
                        help="指定号池账号 id（上传不消耗下载额度）")

    save = sub.add_parser("upload-save", help="修改上传草稿的元数据（仅传入要改的字段）")
    save.add_argument("--token", required=True, help="upload 返回的草稿 token")
    for field, help_text in (
            ("title", "书名（草稿最终不能为空）"),
            ("author", "作者（草稿最终不能为空）"),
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

    cover = sub.add_parser("upload-cover", help="为上传草稿上传自定义封面")
    cover.add_argument("--token", required=True, help="upload 返回的草稿 token")
    cover.add_argument("--file", required=True,
                       help="用户明确给出的封面图片路径（jpg/jpeg/png/webp）")

    confirm = sub.add_parser(
        "upload-confirm",
        help="确认提交发布草稿（公开发布；必须同时传入两个确认开关）")
    confirm.add_argument("--token", required=True, help="upload 返回的草稿 token")
    confirm.add_argument("--confirm-publish", action="store_true",
                         help="显式确认要发布；不传则拒绝")
    confirm.add_argument("--rights-confirmed", action="store_true",
                         help="确认你有权分发这本书（公版或自有版权）；不传则拒绝")

    discard = sub.add_parser("upload-discard", help="放弃并删除上传草稿")
    discard.add_argument("--token", required=True, help="upload 返回的草稿 token")
    return parser


def dispatch(args, client):
    command = args.command
    if command == "config":
        return client.call("GET", "/config")
    if command == "health":
        return client.call("GET", "/health")
    if command == "accounts":
        return client.call("GET", "/accounts")
    if command == "progress":
        return client.call("GET", "/progress")
    if command == "uploads":
        return client.call("GET", "/upload")

    if command == "search":
        _check_int_range("page", args.page, 1, 100)
        _check_int_range("year_from", args.year_from, 0, 2200)
        _check_int_range("year_to", args.year_to, 0, 2200)
        body = {"q": args.query, "page": args.page}
        if args.language:
            body["languages"] = list(args.language)
        if args.extension:
            body["extensions"] = [str(item).lower() for item in args.extension]
        if args.year_from is not None:
            body["year_from"] = args.year_from
        if args.year_to is not None:
            body["year_to"] = args.year_to
        if args.order:
            body["order"] = args.order
        if args.exact:
            body["exact"] = True
        return client.call("POST", "/search", json_body=body)

    if command == "download":
        body = {"book_token": args.book_token}
        if args.account_id:
            body["account_id"] = args.account_id
        return client.call("POST", "/download", json_body=body)

    if command == "cancel":
        return client.call("POST", "/cancel", json_body={"job_id": args.job_id})

    if command == "upload":
        path = _check_local_file(args.file, UPLOAD_EXTENSIONS, "电子书文件")
        data = {"account_id": args.account_id} if args.account_id else None
        with open(path, "rb") as handle:
            files = {"file": (os.path.basename(path), handle)}
            return client.call("POST", "/upload", files=files, data=data,
                               timeout=300)

    if command == "upload-save":
        body = {"action": "save", "token": args.token}
        for field in ("title", "author", "publisher", "series", "volume",
                      "edition", "year", "pages", "language", "isbn",
                      "categories", "description"):
            value = getattr(args, field)
            if value is not None:
                body[field] = value
        if args.adult is not None:
            body["adult"] = bool(args.adult)
        return client.call("POST", "/upload", json_body=body)

    if command == "upload-cover":
        path = _check_local_file(args.file, COVER_EXTENSIONS, "封面图片")
        data = {"action": "cover", "token": args.token}
        with open(path, "rb") as handle:
            files = {"cover": (os.path.basename(path), handle)}
            return client.call("POST", "/upload", files=files, data=data,
                               timeout=120)

    if command == "upload-confirm":
        if not args.confirm_publish:
            raise CliError(
                "params.invalid",
                "发布必须显式传入 --confirm-publish（不传只代表你还没决定发布）")
        if not args.rights_confirmed:
            raise CliError(
                "params.invalid",
                "发布必须传入 --rights-confirmed，确认你有权分发这本书")
        return client.call("POST", "/upload", json_body={
            "action": "confirm",
            "token": args.token,
            "confirm": True,
            "rights_confirmed": True,
        })

    if command == "upload-discard":
        return client.call("POST", "/upload", json_body={
            "action": "discard", "token": args.token})

    raise CliError("params.invalid", "未知命令: %s" % command)


def emit_backend_result(result):
    if not isinstance(result, dict):
        emit({"err": "httprequest.mybooks.failed", "msg": "服务端返回结构异常"}, 1)
    err = result.get("err") or "httprequest.mybooks.failed"
    if err != "ok":
        payload = {"err": err}
        if result.get("msg"):
            payload["msg"] = str(result["msg"])
        code = 2 if str(err).startswith("params.") else 1
        emit(payload, code)
    payload = {"err": "ok"}
    if result.get("msg"):
        payload["msg"] = str(result["msg"])
    payload["data"] = result.get("data", {})
    emit(payload, 0)


def main(argv=None, client=None, env=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    if getattr(args, "verbose", False):
        logging.basicConfig(
            stream=sys.stderr, level=logging.DEBUG,
            format="%(levelname)s %(message)s")
    env = os.environ if env is None else env
    try:
        if client is None:
            missing = [name for name in REQUIRED_ENV_VARS
                       if not str(env.get(name) or "").strip()]
            if missing:
                raise CliError(
                    "params.invalid",
                    "缺少环境变量：%s（需要 MYBOOKS_HOST、MYBOOKS_USER、"
                    "MYBOOKS_PASSWORD）" % ", ".join(missing))
            client = MyBooksClient(
                env.get("MYBOOKS_HOST", ""),
                env.get("MYBOOKS_USER", ""),
                env.get("MYBOOKS_PASSWORD", ""),
                verify_ssl=_env_verify_ssl(env),
            )
        client.sign_in()
        result = dispatch(args, client)
        emit_backend_result(result)
    except CliError as exc:
        code = 2 if exc.code in ("params.invalid",) else 1
        emit({"err": exc.code, "msg": exc.message}, code)
    except SystemExit:
        raise
    except Exception as exc:
        traceback.print_exc(file=sys.stderr)
        emit({"err": "zlibrary.failed", "msg": str(exc)}, 1)


if __name__ == "__main__":
    main()
