#!/usr/bin/env python3
"""豆瓣作者信息查询与头像下载。"""

import argparse
import hashlib
import html as html_lib
import json
import random
import re
import sys
import urllib.parse
from pathlib import Path

import requests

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

SEARCH_HEADERS = {
    "Referer": "https://book.douban.com/",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8,application/signed-exchange;v=b3;q=0.7",
    "Accept-Language": "zh-CN,zh;q=0.9",
}

DETAIL_HEADERS = {
    "Referer": "https://www.douban.com/",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8,application/signed-exchange;v=b3;q=0.7",
    "Accept-Language": "zh-CN,zh;q=0.9",
}

AVATAR_HEADERS = {"Referer": "https://book.douban.com/"}

AUTHOR_URL_RE = re.compile(r"/author/(\d+)")
SEC_CHECK_RE = re.compile(r'<form name="sec" id="sec"')
TOK_RE = re.compile(r'id="tok" name="tok" value="([^"]+)"')
CHA_RE = re.compile(r'id="cha" name="cha" value="([^"]+)"')
RED_RE = re.compile(r'id="red" name="red" value="([^"]*)"')
NAME_RE = re.compile(r'<h1 class="subject-name">(.*?)</h1>', re.DOTALL)
AVATAR_RE = re.compile(r'<img class="avatar" src="([^"]+)"')
PROPERTY_BLOCK_RE = re.compile(r'<ul class="subject-property">(.*?)</ul>', re.DOTALL)
PROPERTY_LI_RE = re.compile(
    r'<span class="label">\s*(.*?)\s*</span>\s*<span class="value">\s*(.*?)\s*</span>',
    re.DOTALL,
)
INTRO_SECTION_RE = re.compile(r'<section class="subject-mod subject-intro">(.*?)</section>', re.DOTALL)
CONTENT_RE = re.compile(r'<div class="content">(.*?)</div>', re.DOTALL)


class NotFoundError(RuntimeError):
    pass


class NoAvatarError(RuntimeError):
    pass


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


def extract_balanced(text, start):
    depth = 0
    in_str = False
    str_ch = ""
    i = start
    while i < len(text):
        c = text[i]
        if in_str:
            if c == "\\":
                i += 2
                continue
            if c == str_ch:
                in_str = False
            i += 1
            continue
        if c in ("'", '"'):
            in_str = True
            str_ch = c
        elif c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                return text[start:i + 1]
        i += 1
    return None


def decode_js_string(raw):
    if raw is None:
        return None
    try:
        return json.loads('"' + raw + '"')
    except (json.JSONDecodeError, ValueError):
        return raw


def find_first_search_item(html_content):
    match = re.search(r"window\.__DATA__\s*=\s*\{", html_content)
    if not match:
        return None
    data_block = extract_balanced(html_content, match.end() - 1)
    if not data_block:
        return None
    items_match = re.search(r'"?items"?\s*:\s*\[', data_block)
    if not items_match:
        return None
    first_brace = data_block.find("{", items_match.end())
    if first_brace == -1:
        return None
    return extract_balanced(data_block, first_brace)


def parse_item_fields(item_block):
    def grab_str(key):
        match = re.search(r'(?<![A-Za-z0-9_])"?' + key + r'"?\s*:\s*"((?:[^"\\]|\\.)*)"', item_block)
        return decode_js_string(match.group(1)) if match else None

    id_match = re.search(r'(?<![A-Za-z0-9_])"?id"?\s*:\s*(\d+)', item_block)
    return {
        "url": grab_str("url"),
        "tpl_name": grab_str("tpl_name"),
        "title": grab_str("title"),
        "id": id_match.group(1) if id_match else None,
    }


def search_author(name, session, ua):
    encoded = urllib.parse.quote(name)
    search_url = f"https://search.douban.com/book/subject_search?search_text={encoded}&cat=1001"
    try:
        response = session.get(search_url, headers={**SEARCH_HEADERS, "User-Agent": ua}, timeout=15)
        response.raise_for_status()
    except requests.exceptions.RequestException as exc:
        raise RuntimeError(f"豆瓣作者搜索失败: {exc}") from exc

    if "\\u641c\\u7d22\\u8bbf\\u95ee\\u592a\\u9891\\u7e41\\u3002" in response.text:
        raise BlockedError("豆瓣搜索访问太频繁，请稍后重试")

    item_block = find_first_search_item(response.text)
    if not item_block:
        raise NotFoundError("豆瓣未返回作者搜索结果")

    fields = parse_item_fields(item_block)
    match = AUTHOR_URL_RE.search(fields["url"] or "")
    if not match:
        raise NotFoundError(f"搜索结果首项不是作者页：{fields.get('title') or ''}")

    return {
        "author_id": match.group(1),
        "author_url": fields["url"],
        "search_url": search_url,
    }


def solve_pow(challenge, difficulty=4):
    target = "0" * difficulty
    nonce = 0
    while True:
        nonce += 1
        digest = hashlib.sha512((challenge + str(nonce)).encode()).hexdigest()
        if digest.startswith(target):
            return str(nonce)


def fetch_with_sec_bypass(url, session, headers):
    response = session.get(url, headers=headers, timeout=15)
    response.raise_for_status()
    if "sec.douban.com" not in response.url or not SEC_CHECK_RE.search(response.text):
        return response

    tok_match = TOK_RE.search(response.text)
    cha_match = CHA_RE.search(response.text)
    red_match = RED_RE.search(response.text)
    if not (tok_match and cha_match):
        return response

    payload = {
        "tok": tok_match.group(1),
        "cha": cha_match.group(1),
        "sol": solve_pow(cha_match.group(1)),
        "red": red_match.group(1) if red_match else "",
    }
    response = session.post("https://sec.douban.com/c", data=payload, headers=headers, timeout=15)
    response.raise_for_status()
    return response


def strip_tags(fragment):
    text = re.sub(r"<br\s*/?>", "\n", fragment)
    text = re.sub(r"</p>\s*<p[^>]*>", "\n", text)
    text = re.sub(r"<[^>]+>", "", text)
    return html_lib.unescape(text).strip()


def parse_author_detail(detail_html):
    info = {"name": None, "avatar_url": None, "properties": {}, "bio": None}

    match = NAME_RE.search(detail_html)
    if match:
        info["name"] = strip_tags(match.group(1))

    match = AVATAR_RE.search(detail_html)
    if match:
        info["avatar_url"] = match.group(1)

    match = PROPERTY_BLOCK_RE.search(detail_html)
    if match:
        properties = {}
        for label, value in PROPERTY_LI_RE.findall(match.group(1)):
            label = strip_tags(label).rstrip(":：").strip()
            value = strip_tags(value).strip()
            if label:
                properties[label] = value
        info["properties"] = properties

    match = INTRO_SECTION_RE.search(detail_html)
    if match:
        content_match = CONTENT_RE.search(match.group(1))
        if content_match:
            info["bio"] = strip_tags(content_match.group(1))

    return info


def normalize_author_url(url):
    match = AUTHOR_URL_RE.search(url)
    if match and "m.douban.com" in url:
        return f"https://book.douban.com/author/{match.group(1)}/"
    return url


def resolve_author(name):
    ua = random.choice(UA_LIST)
    session = requests.Session()
    search_result = search_author(name, session, ua)
    author_url = normalize_author_url(search_result["author_url"])
    detail_response = fetch_with_sec_bypass(author_url, session, {**DETAIL_HEADERS, "User-Agent": ua})
    detail = parse_author_detail(detail_response.text)
    return {
        "id": search_result["author_id"],
        "url": detail_response.url,
        "name": detail["name"] or name,
        "avatar_url": detail["avatar_url"],
        "properties": detail["properties"],
        "bio": detail["bio"],
        "session": session,
        "ua": ua,
    }


def download_avatar(author_id, avatar_url, referer, session, ua, output_dir):
    directory = Path(output_dir)
    directory.mkdir(parents=True, exist_ok=True)
    for ext in (".jpg", ".jpeg", ".png", ".webp"):
        existing = directory / f"{author_id}{ext}"
        if existing.exists():
            return str(existing)

    headers = {**AVATAR_HEADERS, "Referer": referer, "User-Agent": ua}
    try:
        response = session.get(avatar_url, headers=headers, timeout=20)
        response.raise_for_status()
        content_type = response.headers.get("Content-Type", "")
        if "text/html" in content_type:
            cookies = _parse_js_challenge_cookies(response.text)
            if cookies:
                response = session.get(avatar_url, headers=headers, cookies=cookies, timeout=20)
                response.raise_for_status()
                content_type = response.headers.get("Content-Type", "")
        if "image" not in content_type:
            raise RuntimeError(f"头像下载失败，响应非图片: {content_type}")
    except requests.exceptions.RequestException as exc:
        raise RuntimeError(f"头像下载失败: {exc}") from exc

    suffix = ".jpg"
    if "png" in content_type:
        suffix = ".png"
    elif "webp" in content_type:
        suffix = ".webp"
    elif "gif" in content_type:
        suffix = ".gif"

    path = directory / f"{author_id}{suffix}"
    path.write_bytes(response.content)
    return str(path)


def main():
    parser = argparse.ArgumentParser(description="豆瓣作者信息查询与头像下载")
    sub = parser.add_subparsers(dest="command", required=True)
    info_parser = sub.add_parser("info", help="按作者名查询作者信息")
    info_parser.add_argument("--name", required=True, help="作者名")
    avatar_parser = sub.add_parser("avatar", help="按作者名下载头像")
    avatar_parser.add_argument("--name", required=True, help="作者名")
    avatar_parser.add_argument("--output-dir", default="avatars", help="头像保存目录，默认 avatars")
    args = parser.parse_args()

    try:
        author = resolve_author(args.name)
    except NotFoundError as exc:
        print(json.dumps({"err": "douban.author.not_found", "msg": str(exc)}, ensure_ascii=False, indent=2))
        sys.exit(1)
    except BlockedError as exc:
        print(json.dumps({"err": "douban.blocked", "msg": str(exc)}, ensure_ascii=False, indent=2))
        sys.exit(1)
    except RuntimeError as exc:
        print(json.dumps({"err": "httprequest.douban_author.failed", "msg": str(exc)}, ensure_ascii=False, indent=2))
        sys.exit(1)

    summary = {
        "id": author["id"],
        "name": author["name"],
        "url": author["url"],
        "avatar_url": author["avatar_url"],
    }
    if args.command == "info":
        data = {
            "query": {"name": args.name},
            "author": {**summary, "properties": author["properties"], "bio": author["bio"]},
        }
        print(json.dumps({"err": "ok", "data": data}, ensure_ascii=False, indent=2))
        return

    avatar_url = author["avatar_url"]
    if not avatar_url or "personage-default-medium.png" in avatar_url:
        print(json.dumps({"err": "douban.author.no_avatar", "msg": "该作者没有可下载的头像"}, ensure_ascii=False, indent=2))
        sys.exit(1)

    try:
        path = download_avatar(
            author["id"],
            avatar_url,
            author["url"],
            author["session"],
            author["ua"],
            args.output_dir,
        )
    except RuntimeError as exc:
        print(json.dumps({"err": "httprequest.douban_author.failed", "msg": str(exc)}, ensure_ascii=False, indent=2))
        sys.exit(1)

    data = {
        "query": {"name": args.name},
        "author": summary,
        "avatar": {"url": avatar_url, "path": path},
    }
    print(json.dumps({"err": "ok", "data": data}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
