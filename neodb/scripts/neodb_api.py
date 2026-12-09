#!/usr/bin/env python3
"""NeoDB 图书元数据检索。"""

import argparse
import json
import re
import sys

import requests
from bs4 import BeautifulSoup

BASE_URL = "https://neodb.social"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/148.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "zh-CN,zh;q=0.9",
}


def _absolute(path):
    return BASE_URL + path if path.startswith("/") else path


def _parse_card(article):
    cover_img = article.select_one("div.cover img")
    cover_path = cover_img.get("src", "") if cover_img else ""

    title_link = article.select_one("hgroup h5 a")
    title = title_link.get_text(strip=True) if title_link else ""
    href = title_link.get("href", "") if title_link else ""

    rating_node = article.select_one("div.multi-fields span.solo-hidden")
    rating_text = rating_node.get_text(separator=" ", strip=True) if rating_node else ""

    author = ""
    publisher = ""
    pub_year = ""
    multi = article.select_one("div.multi-fields")
    if multi:
        for span in multi.find_all("span", recursive=False):
            if "solo-hidden" in span.get("class", []):
                continue
            text = span.get_text(separator=" ", strip=True)
            if "作者:" in text or "作者：" in text:
                inner = span.find("span") or span.find("a")
                author = inner.get_text(strip=True) if inner else text.split(":", 1)[-1].strip()
            elif "publishing house:" in text.lower() or "出版社" in text:
                inner = span.find("span")
                publisher = inner.get_text(strip=True) if inner else text.split(":", 1)[-1].strip()
            else:
                token = text.split()[0] if text else ""
                if token.isdigit() and len(token) == 4:
                    pub_year = token

    desc = article.select_one("div.full div")
    description = desc.get_text(separator=" ", strip=True) if desc else ""

    rating = None
    match = re.match(r"([\d.]+)", rating_text.strip())
    if match:
        try:
            rating = round(float(match.group(1)), 1)
        except ValueError:
            rating = None

    return {
        "title": title,
        "authors": [author or "佚名"],
        "publisher": publisher,
        "isbn": "",
        "pubdate": f"{pub_year}-01-01" if pub_year else "",
        "tags": [],
        "rating": rating,
        "comments": description,
        "cover_url": _absolute(cover_path),
        "website": _absolute(href),
        "source": "NeoDB",
        "provider_key": "neodb",
        "provider_value": _absolute(href),
    }


def search(query, limit):
    try:
        response = requests.get(
            f"{BASE_URL}/search",
            params={"q": str(query), "c": "book"},
            headers=HEADERS,
            timeout=20,
        )
        response.raise_for_status()
    except requests.exceptions.RequestException as exc:
        raise RuntimeError(f"NeoDB 请求失败: {exc}") from exc

    soup = BeautifulSoup(response.text, "lxml")
    books = []
    for article in soup.select("article.item-card")[:limit]:
        try:
            book = _parse_card(article)
        except Exception:
            continue
        if book["title"]:
            books.append(book)
    return books


def main():
    parser = argparse.ArgumentParser(description="NeoDB 图书元数据检索")
    sub = parser.add_subparsers(dest="command", required=True)
    search_parser = sub.add_parser("search", help="按书名或 ISBN 检索")
    search_parser.add_argument("--title", default="", help="书名")
    search_parser.add_argument("--isbn", default="", help="ISBN")
    search_parser.add_argument("--limit", type=int, default=1, help="返回数量，默认 1")
    args = parser.parse_args()

    if args.command == "search":
        query = args.isbn or args.title
        if not query:
            print(json.dumps({"err": "params.invalid", "msg": "至少提供 --title 或 --isbn"}, ensure_ascii=False, indent=2))
            sys.exit(2)
        try:
            books = search(query, max(1, min(args.limit, 10)))
        except RuntimeError as exc:
            print(json.dumps({"err": "httprequest.neodb.failed", "msg": str(exc)}, ensure_ascii=False, indent=2))
            sys.exit(1)
        if args.isbn:
            for book in books:
                book["isbn"] = args.isbn
        print(json.dumps({
            "err": "ok",
            "data": {
                "source": "NeoDB",
                "provider_key": "neodb",
                "query": {"title": args.title, "isbn": args.isbn},
                "count": len(books),
                "books": books,
            },
        }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
