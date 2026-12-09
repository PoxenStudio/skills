#!/usr/bin/env python3
"""新华书店图书元数据检索（仅支持 ISBN）。"""

import argparse
import json
import re
import sys
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

BASE_DETAIL_URL = "https://item.xhsd.com"
SEARCH_URL = "https://search.xhsd.com/search"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8",
    "Accept-Language": "zh-CN,zh;q=0.9",
    "Referer": "https://search.xhsd.com/",
}


def _detail_url(session, isbn):
    try:
        response = session.get(SEARCH_URL, params={"keyword": isbn}, timeout=15)
        response.encoding = "utf-8"
        soup = BeautifulSoup(response.text, "lxml")
    except requests.exceptions.RequestException as exc:
        raise RuntimeError(f"新华书店搜索失败: {exc}") from exc

    for item in soup.find_all("li", class_="product"):
        desc = item.find("p", class_="product-desc")
        if not desc:
            continue
        link = desc.find("a")
        if not link or not link.get("href"):
            continue
        href = link["href"]
        candidate = "https:" + href if href.startswith("//") else urljoin(BASE_DETAIL_URL, href)
        try:
            page = session.get(candidate, timeout=15)
            page.encoding = "utf-8"
            if isbn.replace("-", "") in page.text:
                return candidate
        except requests.exceptions.RequestException:
            continue
    return None


def _parse_detail(session, url, isbn):
    try:
        response = session.get(url, timeout=20)
        response.encoding = "utf-8"
    except requests.exceptions.RequestException as exc:
        raise RuntimeError(f"新华书店详情请求失败: {exc}") from exc

    soup = BeautifulSoup(response.text, "lxml")
    title_div = soup.find("div", class_="item-title")
    if not title_div or not title_div.get("data-item"):
        return None
    try:
        data = json.loads(title_div["data-item"])
    except (TypeError, ValueError):
        return None

    author = ""
    publisher = ""
    groups = data.get("otherAttributes") or data.get("otherAttrs") or []
    for group in groups:
        if group.get("group") != "BASIC":
            continue
        for attr in group.get("otherAttributes", []):
            if attr.get("attrKey") == "作者":
                author = attr.get("attrVal", "")
            elif attr.get("attrKey") == "出版社":
                publisher = attr.get("attrVal", "")

    extra = data.get("extra") or {}
    author = author or extra.get("author", "")

    introduction = ""
    detail_div = soup.find("div", class_="spu-tab-item-detail")
    if detail_div and detail_div.get("data-detail"):
        try:
            details = json.loads(detail_div["data-detail"])
        except (TypeError, ValueError):
            details = []
        for item in details:
            if "内容" not in item.get("title", ""):
                continue
            intro = BeautifulSoup(item.get("content", ""), "html.parser")
            text = intro.get_text(separator="\n", strip=True)
            text = re.sub(r"[\u200b\u200c\u200d\ufeff]", "", text).strip().strip('"').strip()
            introduction = re.sub(r"^【内容简介】[：:]\s*", "", text).strip()
            break

    cover = data.get("mainImage", "") or ""
    if cover.startswith("//"):
        cover = "https:" + cover

    return {
        "title": data.get("name", ""),
        "authors": [author or "佚名"],
        "publisher": publisher,
        "isbn": isbn,
        "pubdate": "",
        "tags": [],
        "rating": None,
        "comments": introduction,
        "cover_url": cover,
        "website": url,
        "source": "新华书店",
        "provider_key": "xinhua",
        "provider_value": isbn,
    }


def search(isbn):
    clean = isbn.replace("-", "").strip()
    if not re.fullmatch(r"\d{13}", clean):
        raise ValueError("新华书店仅支持 13 位 ISBN 查询")
    session = requests.Session()
    session.headers.update(HEADERS)
    url = _detail_url(session, clean)
    if not url:
        return None
    return _parse_detail(session, url, clean)


def main():
    parser = argparse.ArgumentParser(description="新华书店图书元数据检索")
    sub = parser.add_subparsers(dest="command", required=True)
    search_parser = sub.add_parser("search", help="按 ISBN 检索")
    search_parser.add_argument("--isbn", required=True, help="13 位 ISBN")
    args = parser.parse_args()

    if args.command == "search":
        try:
            book = search(args.isbn)
        except ValueError as exc:
            print(json.dumps({"err": "params.invalid", "msg": str(exc)}, ensure_ascii=False, indent=2))
            sys.exit(2)
        except RuntimeError as exc:
            print(json.dumps({"err": "httprequest.xhsd.failed", "msg": str(exc)}, ensure_ascii=False, indent=2))
            sys.exit(1)
        books = [book] if book else []
        print(json.dumps({
            "err": "ok",
            "data": {
                "source": "新华书店",
                "provider_key": "xinhua",
                "query": {"isbn": args.isbn},
                "count": len(books),
                "books": books,
            },
        }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
