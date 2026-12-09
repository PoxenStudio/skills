#!/usr/bin/env python3
"""优书网图书元数据检索。"""

import argparse
import json
import re
import sys
import urllib.parse

import requests
from bs4 import BeautifulSoup

BASE_URL = "https://www.youshu.me"
SEARCH_URL = f"{BASE_URL}/modules/article/search.php"
HEADERS = {
    "Accept-Language": "zh-CN,zh;q=0.8,zh-TW;q=0.6",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8",
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; WOW64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
}


def _fetch(url):
    try:
        response = requests.get(url, headers=HEADERS, timeout=20)
        if "Just a moment" in response.text:
            raise RuntimeError("优书网返回 Cloudflare 验证页，请稍后重试或使用可访问的代理")
        response.raise_for_status()
    except requests.exceptions.RequestException as exc:
        raise RuntimeError(f"优书网请求失败: {exc}") from exc
    response.encoding = response.apparent_encoding or response.encoding or "utf-8"
    return response


def _book_url(keyword):
    try:
        response = requests.post(
            SEARCH_URL,
            data={"searchtype": "articlename", "searchkey": keyword, "t_btnsearch": ""},
            headers=HEADERS,
            timeout=20,
        )
        if "Just a moment" in response.text:
            raise RuntimeError("优书网返回 Cloudflare 验证页，请稍后重试或使用可访问的代理")
        response.raise_for_status()
    except requests.exceptions.RequestException as exc:
        raise RuntimeError(f"优书网搜索失败: {exc}") from exc
    response.encoding = response.apparent_encoding or response.encoding or "utf-8"

    soup = BeautifulSoup(response.text, "lxml")
    if "搜索关键词" in response.text:
        first = soup.select_one("span.c_subject a")
        if first and first.get("href"):
            return urllib.parse.urljoin(BASE_URL, first["href"])

    if "/book/" in response.url:
        return response.url

    link = soup.select_one('a[href*="/book/"]')
    return urllib.parse.urljoin(BASE_URL, link["href"]) if link and link.get("href") else ""


def _parse_page(url):
    response = _fetch(url)
    soup = BeautifulSoup(response.text, "lxml")

    title_node = soup.select_one('span[style*="font-size:20px"]')
    title = title_node.get_text(strip=True) if title_node else ""
    if not title:
        return None

    author_node = soup.select_one('a[href*="authorarticle.php"]')
    author = author_node.get_text(strip=True) if author_node else ""

    summary_node = soup.select_one('div[style*="overflow-y:scroll"]')
    summary = summary_node.get_text(strip=True) if summary_node else ""

    cover = ""
    image = soup.select_one('img[style*="border:1px solid #cccccc"]')
    if image and image.get("src"):
        cover = re.sub(r"/300$", "/600", image["src"])
        cover = urllib.parse.urljoin(BASE_URL, cover)

    match = re.search(r"/book/(\d+)", url)
    book_id = match.group(1) if match else ""

    tags = [tag.get_text(strip=True) for tag in soup.select('a[href*="tagarticle"]')]

    plat = ""
    cell = soup.find("td", string=lambda text: text and "首发网站" in text)
    if cell:
        plat = re.split(r"[：:]", cell.get_text(strip=True))[-1].strip()

    rating = None
    rating_node = soup.select_one("span.ratenum")
    if rating_node:
        try:
            rating = int(float(rating_node.get_text(strip=True)))
        except ValueError:
            rating = None

    return {
        "title": title,
        "authors": [author or "佚名"],
        "publisher": plat,
        "isbn": "",
        "pubdate": "",
        "tags": tags,
        "rating": rating,
        "comments": summary,
        "cover_url": cover,
        "website": url,
        "source": "优书网",
        "provider_key": "Youshu",
        "provider_value": book_id,
    }


def search(title):
    url = _book_url(title)
    if not url:
        return None
    return _parse_page(url)


def main():
    parser = argparse.ArgumentParser(description="优书网图书元数据检索")
    sub = parser.add_subparsers(dest="command", required=True)
    search_parser = sub.add_parser("search", help="按书名检索")
    search_parser.add_argument("--title", required=True, help="书名")
    args = parser.parse_args()

    if args.command == "search":
        try:
            book = search(args.title)
        except RuntimeError as exc:
            print(json.dumps({"err": "httprequest.youshu.failed", "msg": str(exc)}, ensure_ascii=False, indent=2))
            sys.exit(1)
        books = [book] if book else []
        print(json.dumps({
            "err": "ok",
            "data": {
                "source": "优书网",
                "provider_key": "Youshu",
                "query": {"title": args.title},
                "count": len(books),
                "books": books,
            },
        }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
