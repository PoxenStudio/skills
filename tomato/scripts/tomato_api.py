#!/usr/bin/env python3
"""番茄小说元数据检索（解析逻辑参考 Talebook 的 tomato 插件）。"""

import argparse
import json
import logging
import os
import random
import re
import sys
import time
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

BASE_URL = "https://fanqienovel.com"
SEARCH_API = "https://api-lf.fanqiesdk.com/api/novel/channel/homepage/search/search/v1/"
SOURCE = "番茄小说"
PROVIDER_KEY = "TomatoNovel"
TIMEOUT = 20
LOG = logging.getLogger("tomato")

USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/134.0.0.0 Safari/537.36 Edg/134.0.0.0",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/133.0.0.0 Safari/537.36 Edg/133.0.0.0",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/134.0.0.0 Safari/537.36 Edg/134.0.0.0",
]


class TomatoError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def emit(payload, code=0):
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    raise SystemExit(code)


def _headers(cookie=None):
    headers = {
        "User-Agent": random.choice(USER_AGENTS),
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
        "Accept-Language": "zh-CN,zh;q=0.9",
        "Referer": BASE_URL + "/",
    }
    if cookie:
        value = cookie.strip()
        if "=" not in value:
            value = f"install_id={value}"
        headers["Cookie"] = value
    return headers


def _get(url, params=None, cookie=None):
    LOG.debug("GET %s", url)
    try:
        response = requests.get(url, params=params, headers=_headers(cookie), timeout=TIMEOUT)
    except requests.RequestException as exc:
        raise TomatoError("httprequest.tomato.failed", f"请求番茄小说失败: {exc}") from exc
    if response.status_code in (403, 429):
        raise TomatoError(
            "tomato.verify_required",
            "番茄小说触发安全验证，请设置 TOMATO_COOKIE 后重试",
        )
    if response.status_code == 404:
        raise TomatoError("tomato.not_found", "番茄小说页面不存在")
    if response.status_code != 200:
        raise TomatoError(
            "httprequest.tomato.failed",
            f"番茄小说返回状态码 {response.status_code}",
        )
    return response


def _get_json(url, params=None, cookie=None):
    response = _get(url, params=params, cookie=cookie)
    try:
        return response.json()
    except ValueError as exc:
        raise TomatoError("httprequest.tomato.failed", "番茄小说返回内容不是有效 JSON") from exc


def _text(node):
    if node is None:
        return ""
    return re.sub(r"\s+", " ", node.get_text(" ", strip=True)).strip()


def _json_string(html, field):
    pattern = rf'"{re.escape(field)}"\s*:\s*"((?:[^"\\]|\\.)*)"'
    match = re.search(pattern, html)
    if not match:
        return ""
    try:
        return json.loads(f'"{match.group(1)}"')
    except ValueError:
        return match.group(1)


def _json_int(html, field):
    match = re.search(rf'"{re.escape(field)}"\s*:\s*(\d+)', html)
    return int(match.group(1)) if match else None


def _to_int(value):
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return None


def _to_float(value):
    try:
        return float(str(value).strip())
    except (TypeError, ValueError):
        return None


def _normalize_url(value):
    if not value:
        return ""
    value = value.strip()
    if value.startswith("//"):
        return "https:" + value
    if value.startswith(("http://", "https://")):
        return value
    return urljoin(BASE_URL + "/", value)


def _status_text(label="", value=None):
    label = (label or "").strip()
    if "未完结" in label or "连载" in label:
        return "连载中"
    if "完结" in label:
        return "已完结"
    value = str(value if value is not None else "").strip()
    if value == "1":
        return "连载中"
    if value == "0":
        return "已完结"
    return ""


def _parse_word_count(soup, html):
    value = _json_int(html, "wordNumber")
    if value is not None:
        return value
    text = _text(soup.select_one(".info-count-word"))
    match = re.search(r"([\d.]+)\s*万", text)
    if match:
        return int(float(match.group(1)) * 10000)
    match = re.search(r"(\d+)", text.replace(",", ""))
    return int(match.group(1)) if match else None


def parse_page(html, book_id, url, soup=None):
    soup = soup or BeautifulSoup(html, "lxml")
    title = _text(soup.select_one("h1")) or _json_string(html, "bookName")
    if not title or title in {"番茄小说", "首页"}:
        return None
    author = _text(soup.select_one(".author-name-text")) or _json_string(html, "author")
    content = soup.select_one(".page-abstract-content")
    if content is not None:
        summary = "\n".join(p.get_text(strip=True) for p in content.find_all("p"))
        summary = summary.strip()
    else:
        summary = _json_string(html, "abstract").strip()

    tags = []
    for node in soup.select(".info-label-grey"):
        tag = _text(node)
        if tag and tag not in tags:
            tags.append(tag)

    status_label = _text(soup.select_one(".info-label-yellow"))
    chapter_count = None
    header = soup.select_one(".page-directory-header h3")
    if header is not None:
        match = re.search(r"(\d+)", _text(header))
        if match:
            chapter_count = int(match.group(1))
    if chapter_count is None:
        chapter_count = _json_int(html, "chapterTotal") or _json_int(html, "chapterCount")

    cover = _normalize_url(
        _json_string(html, "thumbUri") or _json_string(html, "thumbUrl")
    )
    if not cover:
        image = soup.select_one("img.book-cover-img")
        if image is not None:
            cover = _normalize_url(image.get("src") or "")

    status_value = _json_int(html, "creationStatus")
    if status_value is None:
        status_value = _json_int(html, "status")
    status = _status_text(status_label, status_value)
    rating = _to_float(_json_string(html, "score"))

    return {
        "book_id": book_id,
        "title": title,
        "author": author,
        "summary": summary,
        "tags": tags[:8],
        "status": status,
        "chapter_count": chapter_count,
        "word_count": _parse_word_count(soup, html),
        "cover_url": cover,
        "rating": rating,
        "website": url,
    }


class TomatoPage:
    def __init__(self, book_id, cookie=None):
        self.book_id = str(book_id).strip()
        self.url = f"{BASE_URL}/page/{self.book_id}"
        LOG.debug("抓取详情页: %s", self.url)
        time.sleep(random.uniform(0.2, 0.6))
        response = _get(self.url, cookie=cookie)
        self.html = response.text
        self.soup = BeautifulSoup(self.html, "lxml")
        if self._needs_verify(response.url):
            raise TomatoError(
                "tomato.verify_required",
                "番茄小说触发安全验证，请设置 TOMATO_COOKIE 后重试",
            )
        self.info = parse_page(self.html, self.book_id, self.url, self.soup)
        if self.info is None:
            raise TomatoError("tomato.not_found", f"未找到书籍: {self.book_id}")

    def _needs_verify(self, final_url):
        if any(part in final_url for part in ("/verify", "captcha")):
            return True
        page_title = _text(self.soup.title)
        if any(word in page_title for word in ("安全验证", "访问验证", "人机验证", "验证码")):
            return True
        for selector in ("#vf", "#captcha_container", ".captcha-container", "[class*='seccaptcha']"):
            if self.soup.select_one(selector) is not None:
                return True
        return False


def _book_from_search(item):
    book_id = str(item.get("book_id") or "").strip()
    title = (item.get("title") or "").strip()
    if not book_id or not title:
        return None
    author = (item.get("author") or "").strip()
    tags = []
    category = (item.get("category") or "").strip()
    if category:
        tags.append(category)
    return {
        "title": title,
        "authors": [author or "佚名"],
        "publisher": "",
        "isbn": "",
        "pubdate": "",
        "tags": tags,
        "rating": _to_float(item.get("score")),
        "comments": (item.get("abstract") or "").strip(),
        "cover_url": _normalize_url(item.get("thumb_url") or ""),
        "website": f"{BASE_URL}/page/{book_id}",
        "source": SOURCE,
        "provider_key": PROVIDER_KEY,
        "provider_value": book_id,
        "status": _status_text("", item.get("creation_status")),
        "chapter_count": None,
        "word_count": None,
    }


def _merge_detail(book, info):
    if info.get("title"):
        book["title"] = info["title"]
    if info.get("author"):
        book["authors"] = [info["author"]]
    if info.get("summary"):
        book["comments"] = info["summary"]
    if info.get("tags"):
        book["tags"] = info["tags"]
    if info.get("status"):
        book["status"] = info["status"]
    if info.get("chapter_count") is not None:
        book["chapter_count"] = info["chapter_count"]
    if info.get("word_count") is not None:
        book["word_count"] = info["word_count"]
    if info.get("cover_url"):
        book["cover_url"] = info["cover_url"]
    if info.get("rating") is not None:
        book["rating"] = info["rating"]
    if info.get("book_id"):
        book["provider_value"] = str(info["book_id"])
    if info.get("website"):
        book["website"] = info["website"]
    return book


class TomatoClient:
    def __init__(self, cookie=None):
        self.cookie = cookie

    def search(self, keyword, limit, author=""):
        query = f"{keyword} {author}".strip()
        LOG.debug("搜索: %s（limit=%s）", query, limit)
        books = []
        offset = 0
        while len(books) < limit:
            payload = _get_json(
                SEARCH_API,
                {"offset": str(offset), "aid": "1967", "q": query},
                self.cookie,
            )
            if payload.get("code") not in (0, None):
                raise TomatoError(
                    "httprequest.tomato.failed",
                    f"番茄小说搜索失败: {payload.get('message') or '未知错误'}",
                )
            data = payload.get("data") or {}
            items = data.get("ret_data") or []
            if not isinstance(items, list):
                items = []
            for item in items:
                book = _book_from_search(item)
                if book is not None:
                    books.append(book)
                if len(books) >= limit:
                    break
            if len(books) >= limit or not data.get("has_more"):
                break
            next_offset = _to_int(data.get("offset"))
            offset = next_offset if next_offset is not None else offset + 10
            if offset <= 0 or offset > 200:
                break
            time.sleep(0.2)
        return books[:limit]

    def detail(self, book_id):
        page = TomatoPage(book_id, self.cookie)
        book = {
            "title": page.info["title"],
            "authors": [page.info["author"] or "佚名"],
            "publisher": "",
            "isbn": "",
            "pubdate": "",
            "tags": page.info["tags"],
            "rating": page.info["rating"],
            "comments": page.info["summary"],
            "cover_url": page.info["cover_url"],
            "website": page.info["website"],
            "source": SOURCE,
            "provider_key": PROVIDER_KEY,
            "provider_value": str(page.info["book_id"]),
            "status": page.info["status"],
            "chapter_count": page.info["chapter_count"],
            "word_count": page.info["word_count"],
        }
        return book


def build_parser():
    parser = argparse.ArgumentParser(description="番茄小说元数据检索")
    parser.add_argument("--verbose", action="store_true", help="输出调试日志")
    commands = parser.add_subparsers(dest="command", required=True)

    search = commands.add_parser("search", help="按书名搜索")
    search.add_argument("--title", required=True, help="书名")
    search.add_argument("--author", default="", help="作者，用于缩小搜索范围")
    search.add_argument("--limit", type=int, default=2, help="返回数量，默认 2，最大 10")
    search.add_argument("--no-detail", action="store_true", help="不抓取详情页")

    detail = commands.add_parser("detail", help="按书籍 ID 查询")
    detail.add_argument("--book-id", required=True, help="番茄小说书籍 ID")
    return parser


def main():
    args = build_parser().parse_args()
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.WARNING,
        format="[%(levelname)s] %(message)s",
        stream=sys.stderr,
    )
    logging.getLogger("urllib3").setLevel(logging.WARNING)
    cookie = os.environ.get("TOMATO_COOKIE", "").strip() or None
    client = TomatoClient(cookie)
    try:
        if args.command == "search":
            if not args.title.strip():
                emit({"err": "params.invalid", "msg": "--title 不能为空"}, 2)
            limit = max(1, min(args.limit, 10))
            books = client.search(args.title.strip(), limit, args.author.strip())
            if not args.no_detail:
                for book in books[:2]:
                    try:
                        page = TomatoPage(book["provider_value"], cookie)
                        _merge_detail(book, page.info)
                    except TomatoError as exc:
                        LOG.warning("详情抓取失败 %s: %s", book["provider_value"], exc)
                        if exc.code == "tomato.verify_required":
                            break
            emit(
                {
                    "err": "ok",
                    "data": {
                        "source": SOURCE,
                        "provider_key": PROVIDER_KEY,
                        "query": {"title": args.title.strip(), "author": args.author.strip()},
                        "count": len(books),
                        "books": books,
                    },
                }
            )
        if args.command == "detail":
            book_id = args.book_id.strip()
            if not book_id.isdigit():
                emit({"err": "params.invalid", "msg": "--book-id 必须是数字"}, 2)
            book = client.detail(book_id)
            emit(
                {
                    "err": "ok",
                    "data": {
                        "source": SOURCE,
                        "provider_key": PROVIDER_KEY,
                        "query": {"book_id": book_id},
                        "count": 1,
                        "books": [book],
                    },
                }
            )
        raise TomatoError("params.invalid", "未知命令")
    except TomatoError as exc:
        emit({"err": exc.code, "msg": str(exc)}, 2 if exc.code == "params.invalid" else 1)
    except Exception as exc:
        LOG.exception("未处理的错误")
        emit({"err": "tomato.failed", "msg": str(exc)}, 1)


if __name__ == "__main__":
    main()
