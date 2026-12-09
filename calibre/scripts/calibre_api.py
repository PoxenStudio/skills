#!/usr/bin/env python3
"""Google Books / Amazon.com 图书元数据检索。"""

import argparse
import json
import re
import sys

import requests
from bs4 import BeautifulSoup

GOOGLE_API = "https://www.googleapis.com/books/v1/volumes"
AMAZON_BASE = "https://www.amazon.com"
GOOGLE_HEADERS = {
    "Accept": "application/json",
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/144.0.0.0 Safari/537.36",
}
AMAZON_HEADERS = {
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/144.0.0.0 Safari/537.36",
}
INVISIBLE = dict.fromkeys(map(ord, "\u200e\u200f\u202a\u202b\u202c\u202d\u202e"), None)


def _normalize_date(value):
    if not value:
        return ""
    value = value.strip()
    if re.fullmatch(r"\d{4}", value):
        return f"{value}-01-01"
    if re.fullmatch(r"\d{4}-\d{2}", value):
        return f"{value}-01"
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        return value
    match = re.search(r"(\d{4})", value)
    return f"{match.group(1)}-01-01" if match else ""


def _isbn_from_identifiers(identifiers):
    values = {item.get("type"): item.get("identifier", "") for item in identifiers or []}
    return values.get("ISBN_13") or values.get("ISBN_10") or ""


def _google_search(title, isbn, limit):
    query = f"isbn:{isbn}" if isbn else f'intitle:"{title}"'
    try:
        response = requests.get(
            GOOGLE_API,
            params={"q": query, "maxResults": max(1, min(limit, 20)), "printType": "books"},
            headers=GOOGLE_HEADERS,
            timeout=20,
        )
        response.raise_for_status()
        payload = response.json()
    except (requests.exceptions.RequestException, ValueError) as exc:
        raise RuntimeError(f"Google Books 请求失败: {exc}") from exc

    books = []
    for item in payload.get("items", [])[:limit]:
        info = item.get("volumeInfo", {})
        if not info.get("title"):
            continue
        cover = (info.get("imageLinks") or {}).get("thumbnail", "")
        rating = info.get("averageRating")
        books.append({
            "title": info.get("title", ""),
            "authors": info.get("authors", []),
            "publisher": info.get("publisher", ""),
            "isbn": _isbn_from_identifiers(info.get("industryIdentifiers")),
            "pubdate": _normalize_date(info.get("publishedDate")),
            "tags": info.get("categories", []) or [],
            "rating": round(rating * 2, 1) if rating is not None else None,
            "comments": info.get("description", "") or "",
            "cover_url": cover.replace("http://", "https://") if cover else "",
            "website": info.get("infoLink", ""),
            "source": "Google Books",
            "provider_key": "google",
            "provider_value": item.get("id", "") or _isbn_from_identifiers(info.get("industryIdentifiers")),
        })
    return books


def _field_from_lines(lines, *names):
    for line in lines:
        cleaned = line.translate(INVISIBLE)
        for name in names:
            if cleaned.lower().startswith(name.lower()):
                return cleaned.split(":", 1)[-1].strip()
    return ""


def _amazon_detail(asin):
    url = f"{AMAZON_BASE}/dp/{asin}"
    try:
        response = requests.get(url, headers=AMAZON_HEADERS, timeout=20)
        response.raise_for_status()
    except requests.exceptions.RequestException:
        return {}
    soup = BeautifulSoup(response.text, "lxml")
    lines = [item.get_text(" ", strip=True) for item in soup.select("#detailBullets_feature_div li")]
    lines += [row.get_text(" ", strip=True) for row in soup.select("#productDetails_detailBullets_sections1 tr")]

    description = ""
    for selector in ("#bookDescription_feature_div", "#productDescription"):
        node = soup.select_one(selector)
        if node:
            description = node.get_text(" ", strip=True)
            break
    cover = ""
    image = soup.select_one("#landingImage")
    if image:
        cover = image.get("data-old-hires", "") or image.get("src", "")
    title_node = soup.select_one("#productTitle")
    return {
        "title": title_node.get_text(strip=True) if title_node else "",
        "publisher": _field_from_lines(lines, "Publisher", "出版社"),
        "pubdate": _normalize_date(_field_from_lines(lines, "Publication date", "出版日期")),
        "isbn": _field_from_lines(lines, "ISBN-13", "ISBN-10", "ISBN"),
        "comments": description,
        "cover_url": cover,
        "website": url,
    }


def _amazon_search(title, isbn, limit):
    query = isbn or title
    if not query:
        return []
    try:
        response = requests.get(
            f"{AMAZON_BASE}/s",
            params={"k": query},
            headers=AMAZON_HEADERS,
            timeout=20,
        )
        response.raise_for_status()
    except requests.exceptions.RequestException as exc:
        raise RuntimeError(f"Amazon 请求失败: {exc}") from exc

    soup = BeautifulSoup(response.text, "lxml")
    cards = soup.select('div[data-component-type="s-search-result"]')
    if not cards and ("captcha" in response.text.lower() or "api-services-support" in response.text):
        raise RuntimeError("Amazon 返回验证页，请稍后重试")

    books = []
    for card in cards:
        asin = card.get("data-asin") or ""
        title_node = card.select_one("h2 a span") or card.select_one("h2 span")
        if not title_node:
            continue
        rating_node = card.select_one("span.a-icon-alt")
        rating = None
        if rating_node:
            match = re.search(r"([\d.]+)", rating_node.get_text())
            rating = round(float(match.group(1)) * 2, 1) if match else None
        author = ""
        author_node = card.select_one("div.a-row.a-size-base.a-color-secondary")
        if author_node:
            author = re.sub(r"^by\s+", "", author_node.get_text(" ", strip=True), flags=re.I)
        cover_node = card.select_one("img.s-image")
        book = {
            "title": title_node.get_text(strip=True),
            "authors": [author] if author else [],
            "publisher": "",
            "isbn": isbn or "",
            "pubdate": "",
            "tags": [],
            "rating": rating,
            "comments": "",
            "cover_url": cover_node.get("src", "") if cover_node else "",
            "website": f"{AMAZON_BASE}/dp/{asin}" if asin else "",
            "source": "Amazon.com",
            "provider_key": "amazon",
            "provider_value": asin or title,
        }
        if asin:
            book.update({key: value for key, value in _amazon_detail(asin).items() if value})
        books.append(book)
        if len(books) >= limit:
            break
    return books


def search(title, isbn, source, limit):
    books = []
    errors = []
    if source in ("auto", "google") and isbn:
        try:
            books.extend(_google_search(title, isbn, limit))
        except RuntimeError as exc:
            errors.append(str(exc))
    if source in ("auto", "amazon") and (title or isbn):
        try:
            books.extend(_amazon_search(title, isbn, limit))
        except RuntimeError as exc:
            errors.append(str(exc))
    if source == "google" and not isbn and title:
        try:
            books.extend(_google_search(title, "", limit))
        except RuntimeError as exc:
            errors.append(str(exc))
    if not books and errors:
        raise RuntimeError("; ".join(errors))
    seen = set()
    unique = []
    for book in books:
        key = (book.get("provider_key"), book.get("provider_value"))
        if key in seen:
            continue
        seen.add(key)
        unique.append(book)
    return unique[:limit]


def main():
    parser = argparse.ArgumentParser(description="Google Books / Amazon 图书元数据检索")
    sub = parser.add_subparsers(dest="command", required=True)
    search_parser = sub.add_parser("search", help="按 ISBN 或书名检索")
    search_parser.add_argument("--title", default="", help="书名")
    search_parser.add_argument("--isbn", default="", help="ISBN")
    search_parser.add_argument("--source", choices=["auto", "google", "amazon"], default="auto", help="数据源")
    search_parser.add_argument("--limit", type=int, default=3, help="返回数量，默认 3")
    args = parser.parse_args()

    if args.command == "search":
        if not args.title and not args.isbn:
            print(json.dumps({"err": "params.invalid", "msg": "至少提供 --title 或 --isbn"}, ensure_ascii=False, indent=2))
            sys.exit(2)
        try:
            books = search(args.title, args.isbn, args.source, max(1, min(args.limit, 10)))
        except RuntimeError as exc:
            print(json.dumps({"err": "httprequest.calibre.failed", "msg": str(exc)}, ensure_ascii=False, indent=2))
            sys.exit(1)
        print(json.dumps({
            "err": "ok",
            "data": {
                "source": "Calibre",
                "provider_key": "Calibre",
                "query": {"title": args.title, "isbn": args.isbn, "source": args.source},
                "count": len(books),
                "books": books,
            },
        }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
