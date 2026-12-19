#!/usr/bin/env python3
"""读书派电子书检索与城通网盘链接解析。"""

import argparse
import base64
import hashlib
import json
import re
import struct
import sys
import time
import traceback
from urllib.parse import parse_qs, unquote, urlparse

import requests
from bs4 import BeautifulSoup

BASE_URL = "https://www.dushupai.com"
CTFILE_API_BASE = "https://api.ctfile.com"
CTFILE_H5_CAPTCHA_PAGE = (
    "https://h5.ctfile.com/captcha/altcha.html"
    "?action=share_passcode&lang=zh-hans&theme=light&source=urlweb&api=https://api.ctfile.com"
)
USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
TIMEOUT = 20
VERBOSE = False


class DushupaiError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def log(message):
    if VERBOSE:
        print(f"[dushupai] {message}", file=sys.stderr)


def emit(payload, code=0):
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    raise SystemExit(code)


def new_session(referer=BASE_URL):
    session = requests.Session()
    session.headers.update({"User-Agent": USER_AGENT, "Referer": referer})
    return session


def request(session, method, url, error_code, **kwargs):
    kwargs.setdefault("timeout", TIMEOUT)
    log(f"{method} {url}")
    try:
        response = session.request(method, url, **kwargs)
    except requests.RequestException as exc:
        raise DushupaiError(error_code, f"请求失败: {exc}") from exc
    if response.status_code >= 400:
        raise DushupaiError(error_code, f"HTTP {response.status_code}: {url}")
    return response


def parse_search_page(html):
    soup = BeautifulSoup(html, "html.parser")
    total_match = re.search(r"共\s*(\d+)\s*个", soup.get_text(" ", strip=True))
    total = int(total_match.group(1)) if total_match else None

    books = []
    for item in soup.select("ul.portfolio-book > li"):
        link = item.select_one(".portfolio-title a") or item.find("a", href=True)
        if not link:
            continue
        href = link.get("href", "")
        id_match = re.search(r"book-content-(\d+)\.html", href)
        if not id_match:
            continue
        title = (link.get("title") or link.get_text(strip=True)).strip()
        author_el = item.select_one(".portfolio-author")
        line_el = item.select_one(".portfolio-line")
        img = item.select_one("img")
        cover = ""
        if img:
            cover = img.get("data-original") or ""
            if not cover and img.get("src", "").startswith("http"):
                cover = img.get("src", "")
        books.append(
            {
                "book_id": id_match.group(1),
                "title": title,
                "author": author_el.get_text(strip=True) if author_el else "",
                "pubdate": line_el.get_text(strip=True) if line_el else "",
                "cover_url": cover,
                "url": f"{BASE_URL}/book-content-{id_match.group(1)}.html",
            }
        )
    return books, total


def search_books(query, page, limit):
    session = new_session()
    books = []
    total = None
    current_page = page
    while len(books) < limit and current_page <= 100:
        response = request(
            session,
            "GET",
            f"{BASE_URL}/search.html",
            "httprequest.dushupai.failed",
            params={"k": query, "p": current_page},
        )
        page_books, page_total = parse_search_page(response.text)
        if page_total is not None:
            total = page_total
        if not page_books:
            break
        books.extend(page_books)
        if len(page_books) < 10:
            break
        current_page += 1
        if len(books) < limit:
            time.sleep(0.5)
    return books[:limit], total


def normalize_ctfile_url(share_url):
    url = unquote(share_url)
    return re.sub(r"(?<=[?&])pwd=", "p=", url)


def provider_of(url):
    host = urlparse(url).netloc.lower()
    if host.endswith(".ctfile.com") or host == "ctfile.com":
        return "ctfile"
    if "xunlei" in host:
        return "xunlei"
    if "quark" in host:
        return "quark"
    if "baidu" in host:
        return "baidu"
    if "aliyundrive" in host or "alipan" in host:
        return "aliyun"
    return "other"


def parse_download_page(html, book_id):
    soup = BeautifulSoup(html, "html.parser")
    heading = soup.select_one("h1")
    title = heading.get_text(strip=True) if heading else ""

    links = []
    for box in soup.select("div.download_blcok div.box"):
        link_el = box.select_one("div.button a[href]") or box.find("a", href=True)
        if not link_el:
            continue
        url = link_el.get("href", "").strip()
        if not url.startswith("http"):
            continue
        source_el = box.select_one(".source-title")
        info_el = box.select_one(".source-info")
        passcode = ""
        if info_el:
            copy_el = info_el.select_one("[data-clipboard-text]")
            if copy_el:
                passcode = copy_el.get("data-clipboard-text", "").strip()
            if not passcode:
                match = re.search(r"提取码[：:]\s*([A-Za-z0-9]+)", info_el.get_text(" ", strip=True))
                if match:
                    passcode = match.group(1)
        provider = provider_of(url)
        entry = {
            "source": source_el.get_text(strip=True) if source_el else "",
            "provider": provider,
            "passcode": passcode,
            "url": url,
        }
        if provider == "ctfile":
            entry["ctfile_url"] = normalize_ctfile_url(url)
        links.append(entry)

    if not links:
        raise DushupaiError("dushupai.not_found", f"未找到书籍 {book_id} 的下载链接")
    return {"book_id": str(book_id), "title": title, "links": links}


def fetch_book_links(book_id):
    session = new_session()
    download_page = f"{BASE_URL}/download-book-{book_id}.html"
    response = request(
        session,
        "GET",
        download_page,
        "httprequest.dushupai.failed",
        headers={"Referer": f"{BASE_URL}/book-content-{book_id}.html"},
    )
    parsed = parse_download_page(response.text, book_id)
    return {
        "book_id": parsed["book_id"],
        "title": parsed["title"],
        "download_page": download_page,
        "links": parsed["links"],
    }


def solve_altcha(challenge):
    params = challenge["parameters"]
    algorithm = str(params.get("algorithm", "")).upper()
    hash_map = {
        "PBKDF2/SHA-256": "sha256",
        "PBKDF2/SHA-384": "sha384",
        "PBKDF2/SHA-512": "sha512",
    }
    if algorithm not in hash_map:
        raise DushupaiError("dushupai.ctfile.captcha_failed", f"不支持的验证算法: {algorithm}")
    hash_name = hash_map[algorithm]
    cost = int(params["cost"])
    key_length = int(params.get("keyLength", 32))
    key_prefix = str(params["keyPrefix"]).lower()
    salt = bytes.fromhex(params["salt"])
    nonce = bytes.fromhex(params["nonce"])

    started = time.monotonic()
    deadline = started + 60
    counter = 0
    while time.monotonic() < deadline:
        derived = hashlib.pbkdf2_hmac(
            hash_name, nonce + struct.pack(">I", counter), salt, cost, key_length
        ).hex()
        if derived.startswith(key_prefix):
            took_ms = int((time.monotonic() - started) * 1000)
            return counter, derived, took_ms
        counter += 1
        if counter > 0xFFFFFFFF:
            break
    raise DushupaiError("dushupai.ctfile.captcha_failed", "人机验证求解超时")


def build_altcha_token(challenge, counter, derived_key, took_ms):
    payload = {
        "challenge": {
            "parameters": challenge["parameters"],
            "signature": challenge.get("signature", ""),
        },
        "solution": {"counter": counter, "derivedKey": derived_key, "time": took_ms},
    }
    raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    return base64.b64encode(raw).decode("ascii")


def parse_ctfile_share(share_url):
    parsed = urlparse(share_url)
    host = parsed.netloc.lower()
    if not (host.endswith(".ctfile.com") or host == "ctfile.com"):
        raise DushupaiError("dushupai.ctfile.unsupported", "不是城通网盘链接")
    segments = [seg for seg in parsed.path.split("/") if seg]
    if not segments:
        raise DushupaiError("dushupai.ctfile.unsupported", "无法解析城通网盘链接")
    resource_id = segments[-1]
    query = parse_qs(parsed.query)
    passcode = (query.get("p") or query.get("pwd") or [""])[0]
    return {
        "origin": f"{parsed.scheme}://{parsed.netloc}",
        "resource_id": resource_id,
        "passcode": passcode,
    }


def resolve_ctfile(share_url):
    normalized = normalize_ctfile_url(share_url)
    info = parse_ctfile_share(normalized)
    origin = info["origin"]
    session = new_session(referer=origin + "/")
    session.headers.update({"Origin": origin})

    request(session, "GET", normalized, "dushupai.ctfile.failed")

    access = None
    file_info = None
    last_error = ""
    for attempt in range(1, 3):
        challenge_resp = request(
            session,
            "GET",
            f"{CTFILE_API_BASE}/url/captcha/altcha",
            "dushupai.ctfile.failed",
            params={"captcha_action": "share_passcode"},
            headers={"Referer": CTFILE_H5_CAPTCHA_PAGE},
        )
        try:
            challenge = challenge_resp.json()
        except ValueError as exc:
            raise DushupaiError("dushupai.ctfile.captcha_failed", "验证接口返回格式异常") from exc
        counter, derived_key, took_ms = solve_altcha(challenge)
        token = build_altcha_token(challenge, counter, derived_key, took_ms)
        log(f"altcha solved at counter {counter} in {took_ms}ms (attempt {attempt})")

        resource_resp = request(
            session,
            "GET",
            f"{CTFILE_API_BASE}/url/resource",
            "dushupai.ctfile.failed",
            params={
                "kind": "file",
                "id": info["resource_id"],
                "folder_id": "0",
                "fk": "",
                "passcode": info["passcode"],
                "type_id": "0",
                "altcha_token": token,
            },
            headers={"Referer": normalized},
        )
        try:
            resource = resource_resp.json()
        except ValueError as exc:
            raise DushupaiError("dushupai.ctfile.failed", "城通网盘接口返回格式异常") from exc

        code = resource.get("code")
        data = resource.get("data") or {}
        if code == 200:
            access = data.get("access_pass")
            file_info = data.get("file") or {}
            if not access or not file_info:
                raise DushupaiError("dushupai.ctfile.failed", "城通网盘未返回文件信息")
            break
        error_type = str(data.get("error_type", ""))
        message = resource.get("msg") or resource.get("message") or ""
        last_error = message or error_type or f"code {code}"
        if code == 423 and error_type.startswith("captcha_") and attempt < 2:
            log(f"captcha rejected ({error_type}), retrying")
            continue
        if "passcode" in error_type or "passcode" in message.lower() or "密码" in message:
            raise DushupaiError("dushupai.ctfile.passcode", f"城通网盘提取码无效: {last_error}")
        raise DushupaiError("dushupai.ctfile.failed", f"城通网盘资源解析失败: {last_error}")

    context = {
        "kind": "file",
        "id": info["resource_id"],
        "folder_id": "0",
        "fk": "",
        "passcode": info["passcode"],
        "type_id": "0",
        "access_pass": access,
    }
    body = {
        "context": context,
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
    for attempt in range(1, 3):
        download_resp = request(
            session,
            "POST",
            f"{CTFILE_API_BASE}/url/download",
            "dushupai.ctfile.failed",
            json=body,
            headers={"Referer": normalized},
        )
        try:
            download = download_resp.json()
        except ValueError as exc:
            raise DushupaiError("dushupai.ctfile.failed", "城通网盘下载接口返回格式异常") from exc
        code = download.get("code")
        data = download.get("data") or {}
        if code == 200 and data.get("downurl"):
            direct_url = data["downurl"]
            if not file_info.get("file_name"):
                file_info["file_name"] = data.get("file_name", "")
            if not file_info.get("file_size_bytes") and data.get("file_size"):
                file_info["file_size_bytes"] = data.get("file_size")
            break
        if code == 218 and attempt < 2:
            wait = min(int(data.get("remaining_seconds") or 1), 10)
            log(f"download waiting {wait}s")
            time.sleep(wait)
            continue
        if code == 219:
            raise DushupaiError("dushupai.ctfile.login_required", "城通网盘要求登录后才能下载")
        message = download.get("msg") or download.get("message") or f"code {code}"
        raise DushupaiError("dushupai.ctfile.failed", f"获取城通网盘直链失败: {message}")

    if not direct_url:
        raise DushupaiError("dushupai.ctfile.failed", "城通网盘未返回下载直链")

    return {
        "share_url": share_url,
        "ctfile_url": normalized,
        "passcode": info["passcode"],
        "file_name": file_info.get("file_name", ""),
        "file_size": file_info.get("file_size", ""),
        "file_size_bytes": file_info.get("file_size_bytes"),
        "mime_type": file_info.get("mime_type", ""),
        "file_time": file_info.get("file_time", ""),
        "direct_url": direct_url,
    }


def cmd_search(args):
    if not args.query.strip():
        emit({"err": "params.invalid", "msg": "query 不能为空"}, 2)
    if not 1 <= args.page <= 100:
        emit({"err": "params.invalid", "msg": "--page 范围 1-100"}, 2)
    if not 1 <= args.limit <= 50:
        emit({"err": "params.invalid", "msg": "--limit 范围 1-50"}, 2)
    books, total = search_books(args.query.strip(), args.page, args.limit)
    emit(
        {
            "err": "ok",
            "data": {
                "query": args.query.strip(),
                "page": args.page,
                "total": total,
                "count": len(books),
                "books": books,
            },
        }
    )


def cmd_links(args):
    if not re.fullmatch(r"\d+", args.book_id):
        emit({"err": "params.invalid", "msg": "--book-id 必须是数字"}, 2)
    result = fetch_book_links(args.book_id)
    if args.resolve:
        for entry in result["links"]:
            if entry["provider"] != "ctfile":
                continue
            resolved = resolve_ctfile(entry["url"])
            entry["direct_url"] = resolved["direct_url"]
            entry["file_name"] = resolved["file_name"]
            entry["file_size"] = resolved["file_size"]
            entry["file_size_bytes"] = resolved["file_size_bytes"]
            entry["mime_type"] = resolved["mime_type"]
    result["count"] = len(result["links"])
    emit({"err": "ok", "data": result})


def cmd_resolve(args):
    url = args.url.strip()
    if not url:
        emit({"err": "params.invalid", "msg": "--url 不能为空"}, 2)
    emit({"err": "ok", "data": resolve_ctfile(url)})


def build_parser():
    parser = argparse.ArgumentParser(description="读书派电子书检索与城通网盘链接解析")
    parser.add_argument("--verbose", action="store_true", help="把调试日志输出到 stderr")
    parser.add_argument("--timeout", type=int, default=20, help="网络超时秒数，5-120，默认 20")
    sub = parser.add_subparsers(dest="command", required=True)

    search_parser = sub.add_parser("search", help="按书名、作者或 ISBN 搜索书籍")
    search_parser.add_argument("-q", "--query", required=True, help="搜索关键词")
    search_parser.add_argument("--page", type=int, default=1, help="起始页码，默认 1")
    search_parser.add_argument("--limit", type=int, default=10, help="返回数量，默认 10，最大 50")
    search_parser.set_defaults(func=cmd_search)

    links_parser = sub.add_parser("links", help="获取指定书籍的网盘下载链接")
    links_parser.add_argument("--book-id", required=True, help="书籍 ID（search 返回的 book_id）")
    links_parser.add_argument("--resolve", action="store_true", help="把城通网盘分享链接解析为下载直链")
    links_parser.set_defaults(func=cmd_links)

    resolve_parser = sub.add_parser("resolve", help="把城通网盘分享链接解析为下载直链")
    resolve_parser.add_argument("--url", required=True, help="城通网盘分享链接")
    resolve_parser.set_defaults(func=cmd_resolve)
    return parser


def main():
    global TIMEOUT, VERBOSE
    parser = build_parser()
    args = parser.parse_args()
    if not 5 <= args.timeout <= 120:
        emit({"err": "params.invalid", "msg": "--timeout 范围 5-120"}, 2)
    TIMEOUT = args.timeout
    VERBOSE = args.verbose
    try:
        args.func(args)
    except DushupaiError as exc:
        log(f"error {exc.code}: {exc}")
        emit({"err": exc.code, "msg": str(exc)}, 1)
    except Exception as exc:
        traceback.print_exc(file=sys.stderr)
        emit({"err": "dushupai.failed", "msg": str(exc)}, 1)


if __name__ == "__main__":
    main()
