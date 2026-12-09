#!/usr/bin/env python3
"""豆瓣(V2)图书元数据检索。"""

import argparse
import datetime
import json
import random
import re
import sys
import urllib.parse
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlparse

import requests

SEARCH_BASE = "https://search.douban.com/book/subject_search"
UA_LIST = [
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/148.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 6.1; Win64; x64; rv:138.0) Gecko/20010101 Firefox/138.0",
    "Mozilla/5.0 (Windows NT 6.1; WOW64; x64; rv:138.0) Gecko/20010101 Firefox/138.0",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_6; rv:138.0) Gecko/20110101 Firefox/138.0",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10.11; rv:138.0) Gecko/20100101 Firefox/138.0",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:150.0) Gecko/20100101 Firefox/150.0",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/142.0.7444.162 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/142.0.7444.176 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/142.0.7444.176 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/142.0.7444.59 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/147.0.7727.101 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/147.0.7727.120 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/147.0.7727.116 Safari/537.36",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/147.0.7727.137 Safari/537.36",
]


class BlockedError(RuntimeError):
    pass


def _parse_js_challenge_cookies(html):
    cookies = {}
    m_wt = re.search(r"WTKkN\s*:\s*(\d+)", html)
    m_bo = re.search(r"bOYDu\s*:\s*(\d+)", html)
    m_wy = re.search(r"wyeCN\s*:\s*(\d+)", html)
    if m_wt and m_bo and m_wy:
        cookies["__tst_status"] = str(int(m_wt.group(1)) + int(m_bo.group(1)) + int(m_wy.group(1)))
    m_eo = re.search(r"iTyzs\s*\([^,]+,\s*(\d+)\)", html)
    if m_eo:
        cookies["EO_Bot_Ssid"] = m_eo.group(1)
    return cookies


def _headers(ua):
    return {
        "User-Agent": ua,
        "Referer": "https://book.douban.com/",
        "Accept": ("text/html,application/xhtml+xml,application/xml;q=0.9,"
                   "image/avif,image/webp,image/apng,*/*;q=0.8,"
                   "application/signed-exchange;v=b3;q=0.7"),
        "Accept-Language": "zh-CN,zh;q=0.9",
    }


class _BookDetailParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self._in_link_report = False
        self._link_report_depth = 0
        self._in_all_span = False
        self._in_intro = False
        self._div_depth = 0
        self._chunks = []
        self._fallback_in_intro = False
        self._fallback_div_depth = 0
        self._fallback_chunks = []
        self._in_info = False
        self._info_div_depth = 0
        self._capturing_label = False
        self._label_buffer = []
        self._info_buffer = []
        self._current_label = None
        self.authors = []
        self.isbn = None
        self.publisher = None
        self.pub_date = None
        self.series = None
        self.translators = []

    def handle_starttag(self, tag, attrs):
        attrs_d = dict(attrs)
        if tag == "meta":
            prop = attrs_d.get("property", "")
            content = attrs_d.get("content", "")
            if prop == "book:author" and content:
                self.authors.append(content)
            elif prop == "book:isbn" and content:
                self.isbn = content
            return
        classes = attrs_d.get("class", "").split()
        if tag == "div" and attrs_d.get("id") == "info" and not self._in_info:
            self._in_info = True
            self._info_div_depth = 1
            return
        if self._in_info:
            if tag == "div":
                self._info_div_depth += 1
            elif tag == "span" and "pl" in classes:
                self._flush_info_field()
                self._capturing_label = True
                self._label_buffer = []
            return

        if not self._in_link_report:
            if tag == "div" and attrs_d.get("id") == "link-report":
                self._in_link_report = True
                self._link_report_depth = 1
            return

        if tag == "div":
            self._link_report_depth += 1

        if tag == "span" and "all" in classes:
            self._in_all_span = True
            return
        if self._in_all_span and not self._in_intro and tag == "div" and "intro" in classes:
            self._in_intro = True
            self._div_depth = 1
            return
        if self._in_intro:
            if tag == "div":
                self._div_depth += 1
            attrs_str = "".join(f' {k}="{v}"' if v is not None else f" {k}" for k, v in attrs)
            self._chunks.append(f"<{tag}{attrs_str}>")
            return
        if not self._in_all_span and not self._fallback_in_intro and not self._fallback_chunks and tag == "div" and "intro" in classes:
            self._fallback_in_intro = True
            self._fallback_div_depth = 1
            return
        if self._fallback_in_intro:
            if tag == "div":
                self._fallback_div_depth += 1
            attrs_str = "".join(f' {k}="{v}"' if v is not None else f" {k}" for k, v in attrs)
            self._fallback_chunks.append(f"<{tag}{attrs_str}>")

    def handle_endtag(self, tag):
        if self._in_info:
            if tag == "div":
                self._info_div_depth -= 1
                if self._info_div_depth == 0:
                    self._flush_info_field()
                    self._in_info = False
            elif tag == "span" and self._capturing_label:
                label = "".join(self._label_buffer).strip()
                self._current_label = label.rstrip(":：").strip()
                self._capturing_label = False
                self._info_buffer = []
            return

        if not self._in_link_report:
            return

        exiting_link_report = False
        if tag == "div":
            self._link_report_depth -= 1
            if self._link_report_depth == 0:
                exiting_link_report = True

        if self._in_intro:
            if tag == "div":
                self._div_depth -= 1
                if self._div_depth == 0:
                    self._in_intro = False
                    if exiting_link_report:
                        self._in_link_report = False
                    return
            self._chunks.append(f"</{tag}>")
        elif self._fallback_in_intro:
            if tag == "div":
                self._fallback_div_depth -= 1
                if self._fallback_div_depth == 0:
                    self._fallback_in_intro = False
                    if exiting_link_report:
                        self._in_link_report = False
                    return
            self._fallback_chunks.append(f"</{tag}>")
        elif tag == "span" and self._in_all_span:
            self._in_all_span = False

        if exiting_link_report:
            self._in_link_report = False

    def handle_data(self, data):
        if self._in_info:
            if self._capturing_label:
                self._label_buffer.append(data)
            elif self._current_label:
                self._info_buffer.append(data)
            return
        if self._in_intro:
            self._chunks.append(data)
        elif self._fallback_in_intro:
            self._fallback_chunks.append(data)

    def _flush_info_field(self):
        if not self._current_label:
            return
        value = "".join(self._info_buffer).strip().lstrip(":：").strip()
        value = re.sub(r"\s+", " ", value)
        if self._current_label == "译者":
            if value:
                self.translators.append(value)
        elif self._current_label == "出版社":
            self.publisher = value or self.publisher
        elif self._current_label in ("出版年", "出版时间"):
            self.pub_date = value or self.pub_date
        elif self._current_label == "丛书":
            self.series = value or self.series
        self._current_label = None
        self._info_buffer = []

    def get_intro(self):
        primary = "".join(self._chunks).strip()
        return primary if primary else "".join(self._fallback_chunks).strip()


def _parse_abstract(abstract):
    parts = [part.strip() for part in abstract.split(" / ")]
    return {
        "author": parts[0] if len(parts) > 0 else "",
        "publisher": parts[1] if len(parts) > 1 else "",
        "pub_date": parts[2] if len(parts) > 2 else "",
    }


def _parse_date(value):
    if not value:
        return ""
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%Y-%m", "%Y年%m月%d日", "%Y年%m月", "%Y年", "%Y"):
        try:
            return datetime.datetime.strptime(value, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    match = re.search(r"(\d{4})", value)
    return f"{match.group(1)}-01-01" if match else ""


def _large_cover(url):
    return url.replace("/m/", "/l/").replace("/s/", "/l/") if url else ""


def get_detail(book_url, search_url, ua):
    if not book_url:
        return None
    headers = {**_headers(ua), "Referer": search_url}
    try:
        response = requests.get(book_url, headers=headers, timeout=15)
        response.raise_for_status()
    except requests.exceptions.RequestException:
        return None

    parser = _BookDetailParser()
    parser.feed(response.text)
    authors = list(parser.authors)
    authors.extend(f"{translator}(译)" for translator in parser.translators)
    return {
        "intro": parser.get_intro() or None,
        "authors": authors,
        "isbn": parser.isbn,
        "publisher": parser.publisher,
        "pub_date": parser.pub_date,
        "series": parser.series,
    }


def search(query, limit):
    ua = random.choice(UA_LIST)
    url = f"{SEARCH_BASE}?search_text={urllib.parse.quote(str(query))}&cat=1001"
    try:
        response = requests.get(url, headers=_headers(ua), timeout=15)
        response.raise_for_status()
    except requests.exceptions.RequestException as exc:
        raise RuntimeError(f"豆瓣搜索请求失败: {exc}") from exc

    match = re.search(r"window\.__DATA__\s*=\s*({.*?});", response.text, re.DOTALL)
    if not match:
        raise RuntimeError("豆瓣返回页面中未找到元数据，可能触发反爬，请稍后重试")

    try:
        data = json.loads(match.group(1))
    except json.JSONDecodeError as exc:
        raise RuntimeError("豆瓣返回数据解析失败") from exc

    error = data.get("error_info", "")
    if error:
        raise BlockedError(f"豆瓣限制访问：{error}")

    items = [item for item in data.get("items", []) if item.get("tpl_name") == "search_subject"]
    return items[:limit], url, ua


def build_book(item, search_url, ua, isbn="", with_detail=True):
    parsed = _parse_abstract(item.get("abstract", ""))
    book_url = item.get("url") or item.get("website") or ""
    detail = get_detail(book_url, search_url, ua) if with_detail else None

    authors = detail["authors"] if detail and detail["authors"] else [parsed["author"] or "佚名"]
    rating = item.get("rating", {})
    rating_value = rating.get("value", 0) if isinstance(rating, dict) else rating
    pub_date = (detail and detail["pub_date"]) or parsed["pub_date"]

    return {
        "title": item.get("title", ""),
        "authors": authors,
        "publisher": (detail and detail["publisher"]) or parsed["publisher"],
        "isbn": isbn or (detail and detail.get("isbn")) or "",
        "pubdate": _parse_date(pub_date),
        "tags": [],
        "rating": round(float(rating_value)) if rating_value else None,
        "comments": (detail and detail.get("intro")) or item.get("summary", ""),
        "cover_url": _large_cover(item.get("cover_url", "")),
        "website": book_url,
        "series": (detail and detail.get("series")) or "",
        "source": "豆瓣(V2)",
        "provider_key": "douban_v2",
        "provider_value": str(item.get("id", "")),
    }


def download_cover(cover_url, book_url, output):
    ua = random.choice(UA_LIST)
    headers = {**_headers(ua), "Referer": book_url}
    session = requests.Session()
    try:
        response = session.get(cover_url, headers=headers, timeout=20)
        response.raise_for_status()
        content_type = response.headers.get("Content-Type", "")
        if "text/html" in content_type:
            cookies = _parse_js_challenge_cookies(response.text)
            if cookies:
                response = session.get(cover_url, headers=headers, cookies=cookies, timeout=20)
                response.raise_for_status()
                content_type = response.headers.get("Content-Type", "")
        if "image" not in content_type:
            raise RuntimeError(f"封面下载失败，响应非图片: {content_type}")
    except requests.exceptions.RequestException as exc:
        raise RuntimeError(f"封面下载失败: {exc}") from exc

    path = Path(output)
    if not path.suffix:
        suffix = ".jpg"
        if "png" in content_type:
            suffix = ".png"
        elif "webp" in content_type:
            suffix = ".webp"
        elif "gif" in content_type:
            suffix = ".gif"
        path = path.with_suffix(suffix)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(response.content)
    return {
        "book_url": book_url,
        "cover_url": cover_url,
        "path": str(path),
        "content_type": content_type,
        "bytes": len(response.content),
    }


def main():
    parser = argparse.ArgumentParser(description="豆瓣(V2)图书元数据检索与封面下载")
    sub = parser.add_subparsers(dest="command", required=True)
    search_parser = sub.add_parser("search", help="按书名或 ISBN 检索")
    search_parser.add_argument("--title", default="", help="书名")
    search_parser.add_argument("--isbn", default="", help="ISBN；提供后优先使用")
    search_parser.add_argument("--limit", type=int, default=2, help="返回数量，默认 2，最大 5")
    search_parser.add_argument("--no-detail", action="store_true", help="只使用搜索结果字段，不抓详情页")
    cover_parser = sub.add_parser("cover", help="下载封面")
    cover_parser.add_argument("--book-url", required=True, help="书籍详情页 URL，用作 Referer")
    cover_parser.add_argument("--cover-url", required=True, help="封面图片 URL")
    cover_parser.add_argument("--output", required=True, help="保存路径")
    args = parser.parse_args()

    if args.command == "search":
        query = args.isbn or args.title
        if not query:
            print(json.dumps({"err": "params.invalid", "msg": "至少提供 --title 或 --isbn"}, ensure_ascii=False, indent=2))
            sys.exit(2)
        try:
            items, search_url, ua = search(query, max(1, min(args.limit, 5)))
            books = [
                build_book(item, search_url, ua, isbn=args.isbn, with_detail=(not args.no_detail and index < 2))
                for index, item in enumerate(items)
            ]
        except BlockedError as exc:
            print(json.dumps({"err": "douban.blocked", "msg": str(exc)}, ensure_ascii=False, indent=2))
            sys.exit(1)
        except RuntimeError as exc:
            print(json.dumps({"err": "httprequest.douban.failed", "msg": str(exc)}, ensure_ascii=False, indent=2))
            sys.exit(1)
        print(json.dumps({
            "err": "ok",
            "data": {
                "source": "豆瓣(V2)",
                "provider_key": "douban_v2",
                "query": {"title": args.title, "isbn": args.isbn},
                "count": len(books),
                "books": books,
            },
        }, ensure_ascii=False, indent=2))
    elif args.command == "cover":
        try:
            result = download_cover(args.cover_url, args.book_url, args.output)
        except RuntimeError as exc:
            print(json.dumps({"err": "douban.cover.failed", "msg": str(exc)}, ensure_ascii=False, indent=2))
            sys.exit(1)
        print(json.dumps({"err": "ok", "data": result}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
