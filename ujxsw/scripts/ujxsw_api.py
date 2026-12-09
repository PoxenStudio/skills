#!/usr/bin/env python3
"""悠久小说网图书元数据检索。"""

import argparse
import datetime
import json
import sys
import urllib.parse

import requests
from bs4 import BeautifulSoup

SITE_ROOT = "http://wap.ujxsw.org"
SEARCH_URL = f"{SITE_ROOT}/searchbooks.php"
HEADERS = {
    "Accept-Language": "zh-CN,zh;q=0.8,zh-TW;q=0.6",
    "Accept": "text/html",
    "Cache-Control": "no-cache",
    "Content-Type": "application/x-www-form-urlencoded",
    "Origin": SITE_ROOT,
    "Pragma": "no-cache",
    "User-Agent": "Mozilla/5.0 (Linux; U; Android 16;) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/144.0.0.0 Mobile Safari/537.36",
}


def _parse_date(value):
    for fmt in ("%Y-%m-%d", "%Y-%m", "%Y"):
        try:
            return datetime.datetime.strptime(value, fmt).strftime("%Y-%m-%d")
        except (TypeError, ValueError):
            continue
    return ""


def _parse_box(box):
    name_tag = box.select_one(".bookname a")
    if not name_tag:
        return None
    title = name_tag.get_text(strip=True)
    if not title:
        return None

    href = name_tag.get("href", "")
    author = ""
    author_div = box.find("div", class_="author")
    if author_div:
        author_link = author_div.find("a")
        author = author_link.get_text(strip=True) if author_link else author_div.get_text(strip=True)

    pub_date = ""
    cat_div = box.find("div", class_="cat")
    if cat_div:
        pub_date = cat_div.get_text(strip=True).replace("时间：", "").strip()

    cover_url = ""
    image = box.select_one(".bookimg img")
    if image and image.get("src"):
        cover_url = urllib.parse.urljoin(SITE_ROOT, image["src"])

    return {
        "title": title,
        "authors": [author.replace("作者：", "").strip() or "佚名"],
        "publisher": "",
        "isbn": "",
        "pubdate": _parse_date(pub_date),
        "tags": [],
        "rating": None,
        "comments": "",
        "cover_url": cover_url,
        "website": urllib.parse.urljoin(SITE_ROOT, href) if href else "",
        "source": "悠久小说网",
        "provider_key": "Ujxsw",
        "provider_value": box.get("id", ""),
    }


def search(keyword, limit):
    try:
        response = requests.post(
            SEARCH_URL,
            data={"searchkey": keyword, "submit": ""},
            headers=HEADERS,
            timeout=15,
        )
        response.raise_for_status()
    except requests.exceptions.RequestException as exc:
        raise RuntimeError(f"悠久小说网请求失败: {exc}") from exc

    response.encoding = response.apparent_encoding or "utf-8"
    soup = BeautifulSoup(response.text, "lxml")

    books = []
    for box in soup.select("div.bookbox"):
        book = _parse_box(box)
        if book:
            books.append(book)
        if len(books) >= limit:
            break
    return books


def main():
    parser = argparse.ArgumentParser(description="悠久小说网图书元数据检索")
    sub = parser.add_subparsers(dest="command", required=True)
    search_parser = sub.add_parser("search", help="按书名检索")
    search_parser.add_argument("--title", required=True, help="书名")
    search_parser.add_argument("--isbn", default="", help="可选，回填到结果")
    search_parser.add_argument("--limit", type=int, default=2, help="返回数量，默认 2，最大 5")
    args = parser.parse_args()

    if args.command == "search":
        try:
            books = search(args.title, max(1, min(args.limit, 5)))
        except RuntimeError as exc:
            print(json.dumps({"err": "httprequest.ujxsw.failed", "msg": str(exc)}, ensure_ascii=False, indent=2))
            sys.exit(1)
        if args.isbn:
            for book in books:
                book["isbn"] = args.isbn
        print(json.dumps({
            "err": "ok",
            "data": {
                "source": "悠久小说网",
                "provider_key": "Ujxsw",
                "query": {"title": args.title},
                "count": len(books),
                "books": books,
            },
        }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
