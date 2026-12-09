#!/usr/bin/env python3
"""百度百科图书元数据检索。"""

import argparse
import datetime
import json
import re
import sys
import urllib.parse

import requests
from bs4 import BeautifulSoup

BASE_URL = "https://baike.baidu.com"
SEARCH_URL = f"{BASE_URL}/search/word"
HEADERS = {
    "Accept-Language": "zh-CN,zh;q=0.8,zh-TW;q=0.6",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8",
    "User-Agent": (
        "Mozilla/5.0 (Linux; U; Android 16;) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/144.0.0.0 Mobile Safari/537.36"
    ),
}
CARD_ITEM = re.compile(r"^index_cardItem__")
CARD_NAME = re.compile(r"^index_cardName__")
CARD_VALUE = re.compile(r"^index_cardItemValue__")


class PageError(Exception):
    pass


def _clean(value):
    return (value or "").replace("\xa0", "").strip()


def _parse_date(value):
    if not value:
        return ""
    value = value.strip()
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%Y年%m月%d日", "%Y年%m月", "%Y年", "%Y-%m", "%Y"):
        try:
            return datetime.datetime.strptime(value, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    match = re.search(r"(\d{4})", value)
    return f"{match.group(1)}-01-01" if match else ""


def _basic_info(soup):
    info = {}
    for div in soup.find_all(class_="basicInfo"):
        for item in div.find_all("li"):
            name = item.find(class_="info-title")
            value = item.find(class_="info-content")
            if not name or not value:
                continue
            direct = "".join(text for text in value.find_all(string=True, recursive=False))
            info[_clean(name.get_text())] = _clean(direct)

    card = soup.find(attrs={"data-region": "lemmaCard"})
    if card:
        for item in card.find_all(class_=CARD_ITEM):
            name = item.find(class_=CARD_NAME)
            value = item.find(class_=CARD_VALUE)
            if name and value:
                info[_clean(name.get_text())] = _clean(value.get_text())
    return info


def _summary(soup):
    for meta in soup.find_all("meta", property="og:description"):
        content = meta.get("content")
        if content:
            return content.strip()
    parts = []
    for div in soup.find_all(class_="J-summary"):
        for sup in div.find_all("sup"):
            sup.decompose()
        text = div.get_text(strip=True)
        if text:
            parts.append(text)
    return "\n".join(parts)


def _cover(soup):
    for div in soup.find_all(class_="summary-img"):
        url = div.get("data-src", "")
        if url:
            return url
    for meta in soup.find_all("meta", property="og:image"):
        content = meta.get("content", "")
        if content.lower().startswith("https://bkimg.cdn.bcebos.com/"):
            return content
    return ""


def _provider_value(url):
    match = re.search(r"/item/([^/?]+)", url)
    return urllib.parse.unquote(match.group(1)) if match else url


def search(title):
    clean_title = re.sub(r"^\d*[_-]", "", title.strip())
    if not clean_title:
        return None

    try:
        response = requests.get(
            SEARCH_URL,
            params={"pic": 1, "enc": "utf-8", "word": clean_title},
            headers=HEADERS,
            timeout=15,
            allow_redirects=True,
        )
        response.raise_for_status()
    except requests.exceptions.RequestException as exc:
        raise PageError(f"百度百科请求失败: {exc}") from exc

    html = response.text
    if "百度百科尚未收录词条" in html:
        return None

    soup = BeautifulSoup(html, "lxml")
    if soup.find(class_="nslog:519"):
        raise PageError("百度百科返回消歧义页，请提供更精确的书名")
    if soup.find(id="vf"):
        raise PageError("百度百科要求验证码，请稍后重试")

    info = _basic_info(soup)
    page_title = soup.title.get_text() if soup.title else ""
    title_text = page_title.rsplit("_", 1)[0].strip() or info.get("中文名", "")
    if not title_text:
        return None

    authors = _clean(info.get("作者", "")) or "佚名"
    return {
        "title": title_text,
        "authors": [authors],
        "publisher": _clean(info.get("出版社")) or _clean(info.get("连载平台")),
        "isbn": _clean(info.get("ISBN")),
        "pubdate": _parse_date(info.get("出版时间", "")),
        "tags": [],
        "rating": None,
        "comments": _summary(soup),
        "cover_url": _cover(soup),
        "website": response.url,
        "source": "百度百科",
        "provider_key": "BaiduBaike",
        "provider_value": _provider_value(response.url),
    }


def main():
    parser = argparse.ArgumentParser(description="百度百科图书元数据检索")
    sub = parser.add_subparsers(dest="command", required=True)
    search_parser = sub.add_parser("search", help="按书名检索")
    search_parser.add_argument("--title", required=True, help="书名或词条名")
    args = parser.parse_args()

    if args.command == "search":
        try:
            book = search(args.title)
        except PageError as exc:
            print(json.dumps({"err": "httprequest.baike.failed", "msg": str(exc)}, ensure_ascii=False, indent=2))
            sys.exit(1)
        books = [book] if book else []
        print(json.dumps({
            "err": "ok",
            "data": {
                "source": "百度百科",
                "provider_key": "BaiduBaike",
                "query": {"title": args.title},
                "count": len(books),
                "books": books,
            },
        }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
