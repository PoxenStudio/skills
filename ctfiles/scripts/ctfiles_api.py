#!/usr/bin/env python3
"""查询并下载城通网盘分享文件。"""

import argparse
import base64
import hashlib
import json
import logging
import os
import re
import struct
import sys
import tempfile
import time
import traceback
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlparse, urlunparse

import requests

API_BASE = "https://api.ctfile.com"
CAPTCHA_REFERER = (
    "https://h5.ctfile.com/captcha/altcha.html"
    "?action=share_passcode&lang=zh-hans&theme=light&source=urlweb"
    "&api=https://api.ctfile.com"
)
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)
DEFAULT_TIMEOUT = 30
LOG = logging.getLogger("ctfiles")


class CtFilesError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


class JsonArgumentParser(argparse.ArgumentParser):
    def error(self, message):
        emit({"err": "params.invalid", "msg": message}, 2)


def emit(payload, code=0):
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    raise SystemExit(code)


def parse_share_url(share_url):
    try:
        parsed = urlparse(share_url.strip())
        host = (parsed.hostname or "").lower()
        port = parsed.port
    except ValueError as exc:
        raise CtFilesError("params.invalid", "分享链接格式无效") from exc
    if (
        parsed.scheme != "https"
        or parsed.username
        or parsed.password
        or port not in (None, 443)
        or not (host == "ctfile.com" or host.endswith(".ctfile.com"))
    ):
        raise CtFilesError("params.invalid", "只支持 HTTPS 城通网盘分享链接")

    match = re.fullmatch(r"/f/([A-Za-z0-9_-]+)/?", parsed.path)
    if not match:
        raise CtFilesError("params.invalid", "只支持城通网盘 /f/ 文件分享链接")

    query = parse_qs(parsed.query, keep_blank_values=True)
    passcode = (query.get("pwd") or query.get("p") or [""])[0].strip()
    if len(passcode) > 128:
        raise CtFilesError("params.invalid", "分享访问码长度超出限制")
    return {
        "origin": f"https://{host}",
        "resource_id": match.group(1),
        "passcode": passcode,
        "normalized_url": normalize_share_url(parsed, query),
    }


def normalize_share_url(parsed, query):
    pairs = []
    seen_passcode = False
    for key, values in query.items():
        if key in ("p", "pwd"):
            if seen_passcode:
                continue
            pairs.append(("p", values[0] if values else ""))
            seen_passcode = True
        else:
            pairs.extend((key, value) for value in values)
    return urlunparse(parsed._replace(query=urlencode(pairs), fragment=""))


def request(session, method, url, error_code, timeout, **kwargs):
    kwargs.setdefault("timeout", timeout)
    try:
        response = session.request(method, url, **kwargs)
    except requests.RequestException as exc:
        raise CtFilesError(error_code, "城通网盘请求失败（连接或超时错误）") from exc
    if response.status_code >= 400:
        raise CtFilesError(error_code, f"城通网盘返回 HTTP {response.status_code}")
    return response


def solve_altcha(challenge, max_seconds=45):
    params = challenge.get("parameters") or {}
    algorithms = {
        "PBKDF2/SHA-256": "sha256",
        "PBKDF2/SHA-384": "sha384",
        "PBKDF2/SHA-512": "sha512",
    }
    algorithm = str(params.get("algorithm", "")).upper()
    if algorithm not in algorithms:
        raise CtFilesError("ctfiles.blocked", "站点要求不支持的安全验证")
    try:
        cost = int(params["cost"])
        key_length = int(params.get("keyLength", 32))
        prefix = str(params["keyPrefix"]).lower()
        salt = bytes.fromhex(params["salt"])
        nonce = bytes.fromhex(params["nonce"])
    except (KeyError, TypeError, ValueError) as exc:
        raise CtFilesError("ctfiles.blocked", "站点安全验证参数无效") from exc
    if (
        cost < 1
        or cost > 500_000
        or key_length < 1
        or key_length > 64
        or not re.fullmatch(r"[0-9a-f]{1,128}", prefix)
        or not salt
        or not nonce
    ):
        raise CtFilesError("ctfiles.blocked", "站点安全验证参数超出允许范围")

    started = time.monotonic()
    deadline = started + max_seconds
    counter = 0
    while time.monotonic() < deadline:
        derived = hashlib.pbkdf2_hmac(
            algorithms[algorithm],
            nonce + struct.pack(">I", counter),
            salt,
            cost,
            key_length,
        ).hex()
        if derived.startswith(prefix):
            elapsed_ms = int((time.monotonic() - started) * 1000)
            payload = {
                "challenge": {
                    "parameters": params,
                    "signature": challenge.get("signature", ""),
                },
                "solution": {
                    "counter": counter,
                    "derivedKey": derived,
                    "time": elapsed_ms,
                },
            }
            return base64.b64encode(
                json.dumps(payload, separators=(",", ":")).encode("utf-8")
            ).decode("ascii")
        counter += 1
        if counter > 0xFFFFFFFF:
            break
    raise CtFilesError("ctfiles.blocked", "安全验证未能在时限内完成")


def _json_response(response, message):
    try:
        payload = response.json()
    except ValueError as exc:
        raise CtFilesError("ctfiles.download.failed", message) from exc
    if not isinstance(payload, dict):
        raise CtFilesError("ctfiles.download.failed", message)
    return payload


def resolve_share(share_url, timeout=DEFAULT_TIMEOUT):
    info = parse_share_url(share_url)
    session = requests.Session()
    session.headers.update(
        {
            "User-Agent": USER_AGENT,
            "Referer": info["origin"] + "/",
            "Origin": info["origin"],
        }
    )
    request(
        session,
        "GET",
        info["normalized_url"],
        "ctfiles.download.failed",
        timeout,
    )

    resource = None
    for attempt in range(2):
        challenge_response = request(
            session,
            "GET",
            f"{API_BASE}/url/captcha/altcha",
            "ctfiles.download.failed",
            timeout,
            params={"captcha_action": "share_passcode"},
            headers={"Referer": CAPTCHA_REFERER},
        )
        challenge = _json_response(
            challenge_response, "城通网盘安全验证响应无法解析"
        )
        token = solve_altcha(challenge)
        resource_response = request(
            session,
            "GET",
            f"{API_BASE}/url/resource",
            "ctfiles.download.failed",
            timeout,
            params={
                "kind": "file",
                "id": info["resource_id"],
                "folder_id": "0",
                "fk": "",
                "passcode": info["passcode"],
                "type_id": "0",
                "altcha_token": token,
            },
            headers={"Referer": info["normalized_url"]},
        )
        resource = _json_response(
            resource_response, "城通网盘文件信息响应无法解析"
        )
        if not isinstance(resource.get("data"), dict):
            raise CtFilesError("ctfiles.download.failed", "城通网盘文件信息格式无效")
        data = resource.get("data") or {}
        if resource.get("code") == 200:
            access_pass = data.get("access_pass")
            file_info = data.get("file") or {}
            if not access_pass or not file_info:
                raise CtFilesError(
                    "ctfiles.download.failed", "城通网盘未返回文件信息"
                )
            break

        error_type = str(data.get("error_type", ""))
        message = resource.get("msg") or resource.get("message") or ""
        if (
            resource.get("code") == 423
            and error_type.startswith("captcha_")
            and attempt == 0
        ):
            continue
        if "passcode" in error_type.lower() or "密码" in message:
            raise CtFilesError("ctfiles.passcode", "分享访问码无效")
        if resource.get("code") == 219:
            raise CtFilesError("ctfiles.login_required", "此文件要求城通网盘账号登录")
        if resource.get("code") == 423:
            raise CtFilesError(
                "ctfiles.blocked", "城通网盘拒绝请求或要求额外安全验证"
            )
        raise CtFilesError(
            "ctfiles.download.failed",
            f"城通网盘文件信息请求失败: {message or error_type or 'unknown error'}",
        )
    else:
        raise CtFilesError("ctfiles.blocked", "城通网盘安全验证未通过")

    file_info = resource["data"]["file"]
    body = {
        "context": {
            "kind": "file",
            "id": info["resource_id"],
            "folder_id": "0",
            "fk": "",
            "passcode": info["passcode"],
            "type_id": "0",
            "access_pass": resource["data"]["access_pass"],
        },
        "app": False,
        "verifycode": str(file_info.get("verifycode", "")),
        "original_file": {
            "file_id": file_info.get("file_id"),
            "userid": file_info.get("userid"),
            "file_chk": file_info.get("file_chk", ""),
            "start_time": file_info.get("start_time"),
            "wait_seconds": file_info.get("wait_seconds", 0),
        },
    }
    direct_url = ""
    download_data = {}
    for attempt in range(2):
        download_response = request(
            session,
            "POST",
            f"{API_BASE}/url/download",
            "ctfiles.download.failed",
            timeout,
            json=body,
            headers={"Referer": info["normalized_url"]},
        )
        download = _json_response(
            download_response, "城通网盘下载接口响应无法解析"
        )
        download_data = download.get("data") or {}
        direct_url = download_data.get("downurl", "")
        if download.get("code") == 200 and direct_url:
            break
        if download.get("code") == 219:
            raise CtFilesError("ctfiles.login_required", "此文件要求城通网盘账号登录")
        if download.get("code") == 218 and attempt == 0:
            try:
                wait_seconds = int(download_data.get("remaining_seconds") or 1)
            except (TypeError, ValueError):
                wait_seconds = 1
            wait_seconds = min(max(wait_seconds, 1), 10)
            LOG.info("下载接口要求等待 %s 秒后重试", wait_seconds)
            time.sleep(wait_seconds)
            continue
        message = download.get("msg") or download.get("message") or "未返回下载地址"
        raise CtFilesError("ctfiles.download.failed", f"获取下载地址失败: {message}")
    if not direct_url:
        raise CtFilesError("ctfiles.download.failed", "城通网盘未返回下载地址")

    direct = urlparse(direct_url)
    if direct.scheme != "https" or not direct.hostname or direct.username or direct.password:
        raise CtFilesError("ctfiles.download.failed", "城通网盘返回了无效下载地址")
    file_name = file_info.get("file_name") or download_data.get("file_name") or ""
    size = file_info.get("file_size_bytes") or download_data.get("file_size")
    try:
        size = int(size) if size is not None else None
    except (TypeError, ValueError):
        size = None
    return {
        "file_name": str(file_name),
        "file_size": str(file_info.get("file_size", "")),
        "file_size_bytes": size,
        "mime_type": str(file_info.get("mime_type", "")),
        "file_time": str(file_info.get("file_time", "")),
        "direct_url": direct_url,
    }


def write_download(download_info, output, timeout, max_bytes, overwrite):
    destination = Path(output).expanduser().resolve()
    if destination.exists() and not overwrite:
        raise CtFilesError(
            "output.exists", "目标文件已存在（如需覆盖请传 --overwrite）"
        )
    destination.parent.mkdir(parents=True, exist_ok=True)
    if download_info["file_size_bytes"] and download_info["file_size_bytes"] > max_bytes:
        raise CtFilesError("ctfiles.download.failed", "文件超过 --max-mb 大小上限")

    fd, temp_name = tempfile.mkstemp(
        prefix=f".{destination.name}.", suffix=".part", dir=str(destination.parent)
    )
    os.close(fd)
    temp_path = Path(temp_name)
    total = 0
    try:
        try:
            response = requests.get(
                download_info["direct_url"],
                headers={"User-Agent": USER_AGENT, "Accept": "*/*"},
                timeout=timeout,
                stream=True,
            )
        except requests.RequestException as exc:
            raise CtFilesError(
                "ctfiles.download.failed", "下载请求失败（连接或超时错误）"
            ) from exc
        with response:
            if response.status_code >= 400:
                raise CtFilesError(
                    "ctfiles.download.failed",
                    f"下载服务器返回 HTTP {response.status_code}",
                )
            if not response.url.startswith("https://"):
                raise CtFilesError(
                    "ctfiles.download.failed", "下载服务器重定向到了非 HTTPS 地址"
                )
            content_type = response.headers.get("Content-Type", "").lower()
            with temp_path.open("wb") as file:
                for chunk in response.iter_content(chunk_size=64 * 1024):
                    if not chunk:
                        continue
                    total += len(chunk)
                    if total > max_bytes:
                        raise CtFilesError(
                            "ctfiles.download.failed", "下载内容超过 --max-mb 大小上限"
                        )
                    if total == len(chunk) and (
                        content_type.startswith("text/html")
                        or chunk.lstrip().lower().startswith((b"<!doctype html", b"<html"))
                    ):
                        raise CtFilesError(
                            "ctfiles.download.failed", "下载服务器返回网页而非文件"
                        )
                    file.write(chunk)
        if total == 0:
            raise CtFilesError("ctfiles.download.failed", "下载文件为空")
        if (
            download_info["file_size_bytes"]
            and total != download_info["file_size_bytes"]
        ):
            raise CtFilesError("ctfiles.download.failed", "下载文件大小与文件信息不一致")
        if destination.exists() and not overwrite:
            raise CtFilesError("output.exists", "目标文件在下载期间已创建")
        os.replace(temp_path, destination)
    except Exception:
        temp_path.unlink(missing_ok=True)
        raise
    return {
        "path": str(destination),
        "size": total,
        "file_name": download_info["file_name"] or destination.name,
    }


def build_parser():
    parser = JsonArgumentParser(
        prog="ctfiles_api.py",
        description="查询并下载城通网盘分享文件（仅分享访问码，不支持账号登录）",
    )
    parser.add_argument("--verbose", action="store_true", help="调试日志输出到 stderr")
    parser.add_argument(
        "--timeout", type=int, default=DEFAULT_TIMEOUT, help="超时秒数，5–120，默认 30"
    )
    sub = parser.add_subparsers(dest="command", required=True)

    info = sub.add_parser("info", help="查询分享文件信息")
    info.add_argument("--url", required=True, help="城通网盘 /f/ 分享链接")

    download = sub.add_parser("download", help="下载分享文件")
    download.add_argument("--url", required=True, help="城通网盘 /f/ 分享链接")
    download.add_argument("--output", required=True, help="输出文件路径")
    download.add_argument("--overwrite", action="store_true", help="允许覆盖已有文件")
    download.add_argument(
        "--max-mb", type=int, default=2048, help="最大文件大小，1–4096 MB，默认 2048"
    )
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    if not 5 <= args.timeout <= 120:
        emit({"err": "params.invalid", "msg": "--timeout 范围为 5–120"}, 2)
    if args.command == "download" and not 1 <= args.max_mb <= 4096:
        emit({"err": "params.invalid", "msg": "--max-mb 范围为 1–4096"}, 2)

    if args.verbose:
        logging.basicConfig(level=logging.INFO, stream=sys.stderr)
    try:
        info = resolve_share(args.url, timeout=args.timeout)
        if args.command == "info":
            info.pop("direct_url", None)
            emit({"err": "ok", "data": info})
        result = write_download(
            info,
            args.output,
            timeout=args.timeout,
            max_bytes=args.max_mb * 1024 * 1024,
            overwrite=args.overwrite,
        )
        emit({"err": "ok", "data": result})
    except CtFilesError as exc:
        LOG.error("%s: %s", exc.code, exc)
        emit({"err": exc.code, "msg": str(exc)}, 1)
    except Exception:
        traceback.print_exc(file=sys.stderr)
        emit(
            {
                "err": "ctfiles.download.failed",
                "msg": "发生未预期错误，详情已写入 stderr",
            },
            1,
        )


if __name__ == "__main__":
    main()
