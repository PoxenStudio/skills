# -*- coding: utf-8 -*-
"""独立 Z-Library 客户端。

负责：入口 zlib.ch 跟随跳转与 JS 挑战、DoH 兜底、EAPI/HTML 搜索、账号登录、
流式下载、以及网页 /papi/book-temporary 上传草稿/封面/发布/放弃与
/book-add、/users/uploads 页面解析。
"""
import base64
import hashlib
import ipaddress
import json
import logging
import os
import re
import socket
import threading
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from urllib.parse import quote, urlencode, urljoin, urlsplit

import requests
from bs4 import BeautifulSoup
from requests.adapters import HTTPAdapter
from urllib3.connection import HTTPSConnection
from urllib3.connectionpool import HTTPSConnectionPool
from urllib3.poolmanager import PoolManager
from urllib3.util.connection import create_connection

DEFAULT_ENTRY = "https://zlib.ch/"
BROWSER_HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"),
    "Accept": ("text/html,application/xhtml+xml,application/xml;q=0.9,"
               "image/avif,image/webp,*/*;q=0.8"),
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.7",
    "Upgrade-Insecure-Requests": "1",
}
CHALLENGE_MARKERS = ("checking your browser", "a0_0x2a54", "c_token=",
                     "cookies are required to access this content")
CHALLENGE_MAX_ITERATIONS = 2_000_000
FINAL_ORIGIN_TTL = 10 * 60
MAX_HOPS = 10
CHUNK_SIZE = 64 * 1024
MAX_UPLOAD_BYTES = 1024 * 1024 * 1024
MAX_COVER_BYTES = 8 * 1024 * 1024
UPLOAD_EXTENSIONS = ("pdf", "fb2", "epub", "lit", "mobi", "djvu", "djv",
                     "txt", "rtf", "azw", "azw3", "cbz")
UPLOAD_MIME = {
    "epub": "application/epub+zip",
    "pdf": "application/pdf",
    "mobi": "application/x-mobipocket-ebook",
    "azw": "application/vnd.amazon.ebook",
    "azw3": "application/vnd.amazon.ebook",
    "fb2": "application/x-fictionbook+xml",
    "djvu": "image/vnd.djvu",
    "djv": "image/vnd.djvu",
    "txt": "text/plain",
    "rtf": "application/rtf",
    "cbz": "application/x-cbz",
    "lit": "application/x-ms-reader",
}
IMAGE_MIME = {
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "png": "image/png",
    "webp": "image/webp",
}
_DOH_PROVIDERS = (
    ("alidns-ip", "https://223.5.5.5/resolve", 4.0),
    ("dnspod", "https://doh.pub/dns-query", 4.0),
    ("alidns", "https://dns.alidns.com/resolve", 5.0),
)
_DOH_OPTIONAL = (("cloudflare", "https://cloudflare-dns.com/dns-query", 3.0),)


class ZlibError(Exception):
    def __init__(self, code, message="", detail=""):
        super(ZlibError, self).__init__(message or code)
        self.code = code
        self.message = message or code
        self.detail = detail or ""


def _text(value):
    if value is None:
        return ""
    return str(value)


def _int_or_none(value):
    if value is None or value == "":
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _is_ip(value):
    try:
        ipaddress.ip_address(value)
        return True
    except ValueError:
        return False


def _ip_is_public(value):
    try:
        ip = ipaddress.ip_address(value)
    except ValueError:
        return False
    if ip.version == 6 and getattr(ip, "ipv4_mapped", None):
        ip = ip.ipv4_mapped
    return bool(ip.is_global and not ip.is_multicast)


def _ip_is_unspecified(value):
    try:
        return ipaddress.ip_address(value).is_unspecified
    except ValueError:
        return False


def _safe_error_text(value, limit=300):
    text = _text(value)
    text = re.sub(r"https?://\S+", "<url>", text)
    return text[:limit]


def _json_payload(response):
    try:
        data = response.json()
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def _is_challenge(response):
    text = (response.text or "")[:60000].lower()
    return any(marker in text for marker in CHALLENGE_MARKERS)


def _solve_challenge(session, response, max_iterations=CHALLENGE_MAX_ITERATIONS):
    text = response.text or ""
    match = re.search(r"a0_0x2a54\s*=\s*\['([0-9A-Fa-f]{40})'", text)
    if not match:
        match = re.search(r"'([0-9A-Fa-f]{40})'", text)
    if not match:
        raise ZlibError("challenge.unsupported", "token not found")
    token = match.group(1)
    try:
        index = int(token[0], 16)
    except ValueError:
        raise ZlibError("challenge.unsupported", "bad token index")
    for i in range(max_iterations):
        digest = hashlib.sha1((token + str(i)).encode("ascii")).digest()
        if digest[index] == 0xB0 and digest[index + 1] == 0x0B:
            host = urlsplit(response.url).hostname or ""
            session.cookies.set("c_token", token + str(i), domain=host, path="/")
            session.cookies.set("c_time", "0.1", domain=host, path="/")
            return i
    raise ZlibError("challenge.unsupported", "too many iterations")


def _validate_https_url(url):
    try:
        parts = urlsplit(url)
    except ValueError:
        raise ZlibError("params.invalid", "bad url")
    if parts.scheme != "https":
        raise ZlibError("params.invalid", "HTTPS required")
    if parts.username or parts.password:
        raise ZlibError("params.invalid", "credentials in url")
    host = parts.hostname
    if not host:
        raise ZlibError("params.invalid", "missing host")
    if _is_ip(host) and not _ip_is_public(host):
        raise ZlibError("params.invalid", "private address")
    return url


def _normalize_entry(value):
    raw = (_text(value) or DEFAULT_ENTRY).strip() or DEFAULT_ENTRY
    if raw.startswith("http://"):
        raw = "https://" + raw[7:]
    elif not raw.startswith("https://"):
        raw = "https://" + raw
    parts = urlsplit(raw)
    if not parts.netloc:
        raise ZlibError("params.invalid", "bad entry url")
    _validate_https_url(raw)
    return raw if raw.endswith("/") else raw + "/"


def _absolutize(origin, value):
    value = _text(value).strip()
    if not value:
        return ""
    return urljoin(origin.rstrip("/") + "/", value)


def _origin_of(url):
    parts = urlsplit(url)
    if not parts.scheme or not parts.netloc:
        raise ZlibError("entry.unreachable", "bad url")
    return "%s://%s" % (parts.scheme, parts.netloc)


def _parse_doh_answers(payload):
    ips = []
    answers = payload.get("Answer") if isinstance(payload, dict) else None
    if not isinstance(answers, list):
        return ips
    for answer in answers:
        if not isinstance(answer, dict) or answer.get("type") not in (1, None):
            continue
        value = _text(answer.get("data")).strip()
        if value and value not in ips and _is_ip(value) and _ip_is_public(value):
            ips.append(value)
    return ips


def _doh_query(name, url, timeout, host):
    try:
        response = requests.get(
            url, params={"name": host, "type": "A"},
            headers={"Accept": "application/dns-json",
                     "User-Agent": BROWSER_HEADERS["User-Agent"]},
            timeout=timeout)
        if response.status_code != 200:
            return []
        return _parse_doh_answers(_json_payload(response))
    except requests.RequestException:
        return []


class DnsResolver(object):
    """系统 DNS 优先；失败或返回 0.0.0.0/私网时并发查询 DoH。"""

    def __init__(self, mode="auto", timeout=25, cache_ttl=300):
        self.mode = mode if mode in ("auto", "system", "doh") else "auto"
        self.timeout = timeout
        self.cache_ttl = cache_ttl
        self._cache = {}
        self._lock = threading.Lock()

    def resolve(self, host):
        host = (host or "").strip().rstrip(".")
        if not host:
            raise ZlibError("dns.unreachable", "empty host")
        if _is_ip(host):
            if not _ip_is_public(host):
                raise ZlibError("dns.private", host)
            return host
        with self._lock:
            cached = self._cache.get(host)
            if cached and cached[1] > time.time():
                return cached[0] or None
        if self.mode == "doh":
            return self._resolve_doh(host)
        system_ips = []
        try:
            infos = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
            for info in infos:
                ip = info[4][0]
                if ip and ip not in system_ips:
                    system_ips.append(ip)
        except OSError:
            system_ips = []
        public = [ip for ip in system_ips if _ip_is_public(ip)]
        if public:
            self._remember(host, "")
            return None
        if system_ips and not all(_ip_is_unspecified(ip) for ip in system_ips):
            raise ZlibError("dns.private", host)
        if self.mode == "system":
            raise ZlibError("dns.unreachable", host)
        return self._resolve_doh(host)

    def _remember(self, host, value):
        with self._lock:
            self._cache[host] = (value, time.time() + self.cache_ttl)

    def _resolve_doh(self, host):
        with self._lock:
            cached = self._cache.get(host)
            if cached and cached[1] > time.time():
                return cached[0] or None
        providers = list(_DOH_PROVIDERS)
        ip = self._race(host, providers)
        if not ip:
            ip = self._race(host, list(_DOH_OPTIONAL))
        if not ip:
            raise ZlibError("dns.unreachable", "DoH failed for %s" % host)
        self._remember(host, ip)
        return ip

    def _race(self, host, providers):
        if not providers:
            return ""
        pool = ThreadPoolExecutor(max_workers=len(providers))
        futures = {pool.submit(_doh_query, name, url, timeout, host): name
                   for name, url, timeout in providers}
        deadline = time.time() + max((item[2] for item in providers),
                                     default=4.0) + 1.0
        found = ""
        try:
            pending = set(futures)
            while pending and not found:
                remaining = deadline - time.time()
                if remaining <= 0:
                    break
                done, pending = wait(pending, timeout=remaining,
                                     return_when=FIRST_COMPLETED)
                for future in done:
                    try:
                        ips = future.result()
                    except Exception:
                        ips = []
                    if ips:
                        found = ips[0]
                        break
        finally:
            pool.shutdown(wait=False)
        return found


class _DohHTTPSConnection(HTTPSConnection):
    doh_resolver = None

    def _new_conn(self):
        resolver = getattr(type(self), "doh_resolver", None)
        if resolver is not None:
            ip = resolver.resolve(self.host)
            if ip:
                return create_connection(
                    (ip, self.port), self.timeout,
                    source_address=self.source_address,
                    socket_options=self.socket_options)
        return super(_DohHTTPSConnection, self)._new_conn()


class _DohPoolManager(PoolManager):
    def __init__(self, resolver, **kwargs):
        super(_DohPoolManager, self).__init__(**kwargs)
        self.pool_classes_by_scheme = dict(self.pool_classes_by_scheme)
        conn_cls = type("_DohHTTPSConnection", (_DohHTTPSConnection,),
                        {"doh_resolver": resolver})
        pool_cls = type("_DohHTTPSConnectionPool", (HTTPSConnectionPool,),
                        {"ConnectionCls": conn_cls})
        self.pool_classes_by_scheme["https"] = pool_cls


class DohHttpAdapter(HTTPAdapter):
    def __init__(self, resolver, **kwargs):
        self.doh_resolver = resolver
        super(DohHttpAdapter, self).__init__(**kwargs)

    def init_poolmanager(self, connections, maxsize, block=False, **kwargs):
        self._pool_connections = connections
        self._pool_maxsize = maxsize
        self._pool_block = block
        self.poolmanager = _DohPoolManager(
            self.doh_resolver, num_pools=connections, maxsize=maxsize,
            block=block, **kwargs)


class DoorwaySession(object):
    """从入口 zlib.ch 手动跟随 3xx 并解 JS 挑战，产出最终 HTTPS origin。"""

    def __init__(self, entry_url=DEFAULT_ENTRY, timeout=30, dns_mode="auto"):
        self.entry_url = _normalize_entry(entry_url)
        self.timeout = timeout
        self.resolver = DnsResolver(mode=dns_mode, timeout=timeout)
        self.session = self._new_session()
        self.origin = ""
        self.origin_at = 0.0
        self.hops = []
        self._lock = threading.Lock()
        self.session_lock = threading.RLock()

    def _new_session(self):
        session = requests.Session()
        session.trust_env = False
        session.headers.update(BROWSER_HEADERS)
        session.mount("https://", DohHttpAdapter(self.resolver))
        return session

    def final(self, force=False):
        with self._lock:
            if (not force and self.origin
                    and time.time() - self.origin_at < FINAL_ORIGIN_TTL):
                return self.origin
            url = self.entry_url
            hops = []
            self.origin = ""
            self.origin_at = 0.0
            self.hops = []
            with self.session_lock:
                for _ in range(MAX_HOPS):
                    try:
                        response = self.session.get(
                            url, allow_redirects=False,
                            timeout=min(self.timeout, 20))
                    except requests.RequestException as err:
                        raise ZlibError("entry.unreachable",
                                        _safe_error_text(err, 200))
                    hops.append({"url": url, "status": response.status_code})
                    if response.status_code in (301, 302, 303, 307, 308):
                        location = response.headers.get("Location")
                        if not location:
                            raise ZlibError("entry.http", "redirect without Location")
                        target = urljoin(response.url, location)
                        _validate_https_url(target)
                        url = target
                        continue
                    attempts = 0
                    while (response.status_code in (200, 403, 503)
                           and _is_challenge(response) and attempts < 5):
                        _solve_challenge(self.session, response)
                        attempts += 1
                        hops[-1]["challenge"] = True
                        response = self.session.get(
                            url, allow_redirects=False,
                            timeout=min(self.timeout, 20))
                        hops[-1]["status"] = response.status_code
                    if response.status_code >= 400:
                        raise ZlibError(
                            "entry.http",
                            "HTTP %d at %s" % (response.status_code, url))
                    origin = _origin_of(response.url)
                    _validate_https_url(origin + "/")
                    self.origin = origin
                    self.origin_at = time.time()
                    self.hops = hops
                    return origin
            raise ZlibError("entry.too_many_redirects", "> %d" % MAX_HOPS)


class Account(object):
    """Z-Library 账号：支持邮箱+密码、remix Cookie、原始 cookies。"""

    def __init__(self, email="", password="", remix_userid="",
                 remix_userkey="", bsrv="", cookies=None):
        self.email = _text(email).strip()
        self.password = _text(password)
        self.remix_userid = _text(remix_userid).strip()
        self.remix_userkey = _text(remix_userkey).strip()
        self.bsrv = _text(bsrv).strip()
        self.cookies = dict(cookies or {})
        if not self.remix_userid:
            self.remix_userid = _text(self.cookies.get("remix_userid")).strip()
        if not self.remix_userkey:
            self.remix_userkey = _text(self.cookies.get("remix_userkey")).strip()
        if not self.bsrv:
            self.bsrv = _text(self.cookies.get("bsrv")).strip()

    @classmethod
    def from_env(cls, env):
        cookies = _parse_cookie_text(env.get("ZLIBRARY_COOKIES", ""))
        email = env.get("ZLIBRARY_EMAIL", "")
        password = env.get("ZLIBRARY_PASSWORD", "")
        user_id = env.get("ZLIBRARY_REMIX_USERID", "")
        user_key = env.get("ZLIBRARY_REMIX_USERKEY", "")
        bsrv = env.get("ZLIBRARY_BSRV", "")
        if not any((email, password, user_id, user_key, bsrv, cookies)):
            return None
        if user_id:
            cookies["remix_userid"] = user_id
        if user_key:
            cookies["remix_userkey"] = user_key
        if bsrv:
            cookies["bsrv"] = bsrv
        return cls(email=email, password=password,
                   remix_userid=user_id, remix_userkey=user_key,
                   bsrv=bsrv, cookies=cookies)

    def ready(self):
        return bool(self.remix_userid and self.remix_userkey)

    def has_login(self):
        return bool(self.ready() or (self.email and self.password)
                    or self.cookies)

    def cookie_dict(self):
        cookies = dict(self.cookies)
        if self.remix_userid:
            cookies["remix_userid"] = self.remix_userid
        if self.remix_userkey:
            cookies["remix_userkey"] = self.remix_userkey
        if self.bsrv:
            cookies["bsrv"] = self.bsrv
        cookies.pop("c_token", None)
        cookies.pop("c_time", None)
        return cookies


def _parse_cookie_text(value):
    if isinstance(value, dict):
        return {str(k): str(v) for k, v in value.items() if k and v}
    text = _text(value).strip()
    if not text:
        return {}
    try:
        data = json.loads(text)
        if isinstance(data, dict):
            return {str(k): str(v) for k, v in data.items() if k and v}
    except ValueError:
        pass
    cookies = {}
    for part in re.split(r"[;\n]+", text):
        if "=" in part:
            name, _, val = part.partition("=")
            name, val = name.strip(), val.strip()
            if name and val:
                cookies[name] = val
    return cookies


def _encode_book_token(book):
    raw = {key: _text(book.get(key))
           for key in ("id", "hash", "href", "download", "title")
           if book.get(key)}
    if not raw:
        raise ZlibError("params.invalid", "book has no locator")
    data = json.dumps(raw, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def _decode_book_token(token):
    raw = _text(token).strip()
    if not raw:
        raise ZlibError("params.invalid", "book_token is required")
    try:
        padding = "=" * (-len(raw) % 4)
        data = json.loads(base64.urlsafe_b64decode(raw + padding).decode("utf-8"))
    except Exception:
        raise ZlibError("params.invalid", "invalid book_token")
    if not isinstance(data, dict) or not any(
            data.get(key) for key in ("id", "hash", "href", "download")):
        raise ZlibError("params.invalid", "invalid book_token")
    return {key: _text(data.get(key))
            for key in ("id", "hash", "href", "download", "title")}


def _temp_id(value):
    text = _text(value).strip()
    if not re.fullmatch(r"[0-9]{1,20}", text):
        raise ZlibError("params.invalid", "invalid temporary book id")
    return text


def _parse_bookcards(html, origin):
    soup = BeautifulSoup(html or "", "html.parser")
    books = []
    for card in soup.find_all("z-bookcard"):
        def attr(name):
            return _text(card.get(name)).strip()

        href = attr("href")
        if not href:
            continue
        title_node = card.find(attrs={"slot": "title"})
        author_node = card.find(attrs={"slot": "author"})
        books.append({
            "id": attr("id"),
            "hash": "",
            "href": href,
            "download": attr("download"),
            "title": title_node.get_text(" ", strip=True) if title_node else "",
            "author": author_node.get_text(" ", strip=True) if author_node else "",
            "year": attr("year"),
            "publisher": attr("publisher"),
            "language": attr("language"),
            "extension": attr("extension").lower(),
            "size": attr("filesize"),
            "cover": "",
            "origin": origin,
        })
    return books


def _normalize_eapi_book(raw, origin):
    cover = _text(raw.get("cover"))
    href = _text(raw.get("href"))
    download = _text(raw.get("dl") or raw.get("download"))
    if href.startswith(("http://", "https://")):
        parts = urlsplit(href)
        if parts.netloc.lower() == urlsplit(origin).netloc.lower():
            href = parts.path + (("?" + parts.query) if parts.query else "")
        else:
            href = ""
    if download.startswith(("http://", "https://")):
        parts = urlsplit(download)
        if parts.netloc.lower() == urlsplit(origin).netloc.lower():
            download = parts.path + (("?" + parts.query) if parts.query else "")
        else:
            download = ""
    return {
        "id": _text(raw.get("id")),
        "hash": _text(raw.get("hash")),
        "title": _text(raw.get("title")),
        "author": _text(raw.get("author")),
        "year": _text(raw.get("year")),
        "publisher": _text(raw.get("publisher")),
        "language": _text(raw.get("language")),
        "extension": _text(raw.get("extension")).lower(),
        "size": _text(raw.get("filesizeString")),
        "cover": cover,
        "href": href,
        "download": download,
        "origin": origin,
    }


def _public_book(book):
    return {
        "book_token": _encode_book_token(book),
        "title": book.get("title") or "",
        "author": book.get("author") or "",
        "year": book.get("year") or "",
        "publisher": book.get("publisher") or "",
        "language": book.get("language") or "",
        "extension": (book.get("extension") or "").lower(),
        "size": book.get("size") or "",
        "cover": book.get("cover") or "",
    }


def _eapi_error(message):
    text = _text(message)
    low = text.lower()
    if "daily limit" in low or "download limit" in low or "limit reached" in low:
        return ZlibError("download.limit", text)
    if "please login" in low or "not authorized" in low or "invalid credentials" in low:
        return ZlibError("accounts.session_expired", text)
    if "authorization failed" in low:
        return ZlibError("accounts.login_failed", text)
    if "incorrect email or password" in low:
        return ZlibError("accounts.login_failed", text)
    return ZlibError("eapi.rejected", text)


def _upload_mime(filename):
    name = _text(filename).replace("\\", "/").rsplit("/", 1)[-1]
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    return UPLOAD_MIME.get(ext, "application/octet-stream"), ext


def _image_mime(filename):
    name = _text(filename).replace("\\", "/").rsplit("/", 1)[-1]
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    return IMAGE_MIME.get(ext, ""), ext if ext in IMAGE_MIME else ""


def _split_values(value):
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        items = list(value)
    else:
        items = re.split(r"[,，;；\n]+", _text(value))
    result = []
    for item in items:
        text = _text(item).strip()
        if text and text not in result:
            result.append(text)
    return result


def _upload_form(metadata):
    metadata = metadata if isinstance(metadata, dict) else {}
    form = {}
    for key in ("title", "author", "publisher", "series", "volume", "edition",
                "year", "pages", "language", "description"):
        form[key] = _text(metadata.get(key))
    form["adult"] = "1" if metadata.get("adult") else "0"
    categories = _split_values(metadata.get("categories"))
    if categories:
        form["categories[]"] = categories
    isbn = _split_values(metadata.get("isbn"))
    if isbn:
        form["isbn[]"] = isbn
    return form


def _normalize_draft(raw, key):
    item = raw if isinstance(raw, dict) else {}
    if isinstance(item.get("data"), dict):
        item = item["data"]
    book_id = _text(item.get("id") or key).strip()
    categories = item.get("categories") or []
    if isinstance(categories, str):
        categories = _split_values(categories)
    return {
        "id": book_id,
        "title": _text(item.get("title")),
        "author": _text(item.get("author")),
        "publisher": _text(item.get("publisher")),
        "series": _text(item.get("series")),
        "volume": _text(item.get("volume")),
        "edition": _text(item.get("edition")),
        "year": _text(item.get("year")),
        "pages": _text(item.get("pages")),
        "language": _text(item.get("language")),
        "description": _text(item.get("description")),
        "adult": bool(item.get("adult")),
        "isbn": _text(item.get("identifier") or item.get("isbn")),
        "categories": list(categories),
        "extension": _text(item.get("extension")).lower(),
        "filesize": _text(item.get("filesizeString")
                          or item.get("filesize") or ""),
        "status": _text(item.get("status") or "draft"),
        "content_type": _text(item.get("content_type") or "book"),
        "cover": _text(item.get("cover")),
        "href": _text(item.get("href")),
    }


def _parse_book_list(html):
    match = re.search(r"window\.bookList\s*=\s*", html or "")
    if not match:
        return []
    start = match.end()
    while start < len(html) and html[start].isspace():
        start += 1
    if start >= len(html) or html[start] not in "{[":
        return []
    depth = 0
    in_string = None
    escaped = False
    end = None
    for index in range(start, len(html)):
        ch = html[index]
        if in_string:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == in_string:
                in_string = None
            continue
        if ch in "\"'":
            in_string = ch
        elif ch in "{[":
            depth += 1
        elif ch in "}]":
            depth -= 1
            if depth <= 0:
                end = index + 1
                break
    if end is None:
        return []
    try:
        data = json.loads(html[start:end])
    except ValueError:
        logging.warning("[zlibrary] bookList JSON parse failed")
        return []
    pairs = []
    if isinstance(data, dict):
        pairs = list(data.items())
    elif isinstance(data, list):
        pairs = [(None, value) for value in data]
    result = []
    seen = set()
    for key, value in pairs:
        if not isinstance(value, dict):
            continue
        draft = _normalize_draft(value, key)
        if not draft["id"] or draft["id"] in seen:
            continue
        seen.add(draft["id"])
        result.append(draft)
    return result


def _parse_uploaded_page(html, origin):
    soup = BeautifulSoup(html or "", "html.parser")
    result = []
    seen = set()
    for block in soup.find_all("div", class_="resItemBoxBooks"):
        classes = block.get("class") or []
        moderation = ""
        for cls in classes:
            if cls.startswith("moderated_"):
                moderation = cls[len("moderated_"):]
                break
        if moderation.startswith("not_moderated"):
            status = "pending"
        elif moderation.startswith("accepted"):
            status = "accepted"
        elif moderation.startswith("declined"):
            status = "declined"
        else:
            status = moderation or "unknown"
        card = block.find("z-bookcard")
        if card is None:
            continue
        if _text(card.get("deleted")).strip() == "1":
            continue
        book_id = _text(card.get("id")).strip()
        if not book_id or book_id in seen:
            continue
        seen.add(book_id)
        title_node = card.find(attrs={"slot": "title"})
        author_node = card.find(attrs={"slot": "author"})
        status_node = block.find(class_=re.compile(r"z-book-moderation-status"))
        cover_node = block.find("img")
        cover = ""
        if cover_node is not None:
            cover = _text(cover_node.get("data-src") or cover_node.get("src") or "")
        href = _text(card.get("href")).strip()
        url = _absolutize(origin, href) if href else ""
        if url and not url.startswith(("http://", "https://")):
            url = ""
        result.append({
            "id": book_id,
            "title": title_node.get_text(" ", strip=True) if title_node else "",
            "author": author_node.get_text(" ", strip=True) if author_node else "",
            "extension": _text(card.get("extension")).lower(),
            "filesize": _text(card.get("filesize")),
            "status": status,
            "status_label": (status_node.get_text(" ", strip=True)
                             if status_node else ""),
            "cover": cover,
            "href": href,
            "url": url,
        })
    return result


def _html_download_error(response, guest=False):
    text = (response.text or "")[:20000].lower()
    if "ip address has already reached the download limit" in text:
        return ZlibError("download.limit", "guest IP limit reached")
    if ("daily limit" in text or "download limit" in text
            or "download-limits-error" in text):
        return ZlibError("download.limit", "download limit reached")
    if "please login" in text or "log in" in text:
        if guest:
            return ZlibError("download.limit", "guest login required (IP limit)")
        return ZlibError("accounts.session_expired", "login required")
    return ZlibError("download.html", "server returned HTML")


class ZlibClient(object):
    """独立 Z-Library 客户端（单账号）。"""

    def __init__(self, entry_url=DEFAULT_ENTRY, dns_mode="auto", timeout=30,
                 account=None):
        self.timeout = timeout
        self.account = account
        self.doorway = DoorwaySession(entry_url, timeout, dns_mode)
        self.session = self.doorway.session
        self._lock = threading.RLock()
        self._origin = ""
        self._origin_at = 0.0
        self._logged_in = False

    # ------------------------------------------------------------- 入口/请求

    def origin(self, force=False):
        with self._lock:
            if (not force and self._origin
                    and time.time() - self._origin_at < FINAL_ORIGIN_TTL):
                return self._origin
            origin = self.doorway.final(force=force)
            self._origin = origin
            self._origin_at = time.time()
            return origin

    def _request(self, method, url, *, data=None, headers=None, cookies=None,
                 timeout=None, allow_redirects=True, files=None, stream=False):
        merged = {"Accept": "application/json, text/plain, */*"}
        if headers:
            merged.update(headers)
        try:
            with self._lock:
                return self.session.request(
                    method, url, data=data, files=files, headers=merged,
                    cookies=cookies, timeout=timeout or self.timeout,
                    allow_redirects=allow_redirects, stream=stream)
        except requests.RequestException as err:
            raise ZlibError("entry.unreachable", _safe_error_text(err, 220))

    def _challenge_request(self, method, url, data=None, headers=None,
                           cookies=None, timeout=None, max_attempts=4):
        response = self._request(
            method, url, data=data, headers=headers, cookies=cookies,
            timeout=timeout, allow_redirects=True)
        attempts = 0
        while _is_challenge(response) and attempts < max_attempts:
            _solve_challenge(self.session, response)
            response = self._request(
                method, url, data=data, headers=headers, cookies=cookies,
                timeout=timeout, allow_redirects=True)
            attempts += 1
        if _is_challenge(response):
            raise ZlibError("challenge.unsupported", "challenge did not pass")
        return response

    # ------------------------------------------------------------- 账号/登录

    def _account_cookies(self):
        if not self.account:
            return None
        return self.account.cookie_dict()

    def _eapi_headers(self, account=None):
        account = account if account is not None else self.account
        headers = {"Accept": "application/json", "source": "android"}
        if account:
            if account.remix_userid:
                headers["remix-userid"] = account.remix_userid
            if account.remix_userkey:
                headers["remix-userkey"] = account.remix_userkey
        return headers

    def _eapi_json(self, method, origin, path, *, data=None, account=None,
                   timeout=None):
        headers = self._eapi_headers(account)
        if method == "POST":
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        cookies = None
        target = self.account if account is None else account
        if target:
            cookies = target.cookie_dict()
        response = self._request(
            method, origin + path, data=data, headers=headers, cookies=cookies,
            timeout=timeout)
        payload = _json_payload(response)
        if not payload:
            raise ZlibError("eapi.http",
                            "invalid JSON (HTTP %d)" % response.status_code)
        if payload.get("success") != 1:
            raise _eapi_error(payload.get("error") or "EAPI rejected")
        return payload

    def _html_login(self, origin):
        account = self.account
        if not account or not account.email or not account.password:
            raise ZlibError("accounts.missing", "需要邮箱和密码登录")
        data = {
            "email": account.email,
            "password": account.password,
            "site_mode": "books",
            "action": "login",
            "redirectUrl": "/",
        }
        response = self._challenge_request(
            "POST", origin + "/login", data=data,
            timeout=min(self.timeout, 45))
        text = (response.text or "").lower()
        if "incorrect email or password" in text or "validation-error" in text:
            raise ZlibError("accounts.login_failed", "Incorrect email or password")
        cookies = {}
        host = urlsplit(origin).hostname or ""
        for cookie in self.session.cookies:
            if cookie.name in ("c_token", "c_time"):
                continue
            domain = (cookie.domain or "").lstrip(".").lower()
            if domain and host != domain and not host.endswith("." + domain):
                continue
            if cookie.value:
                cookies[cookie.name] = cookie.value
        user_id = cookies.get("remix_userid", "")
        user_key = cookies.get("remix_userkey", "")
        if not user_id or not user_key:
            raise ZlibError("accounts.login_failed",
                            "no session cookie after HTML login")
        account.remix_userid = user_id
        account.remix_userkey = user_key
        account.bsrv = cookies.get("bsrv", account.bsrv)
        account.cookies.update(cookies)
        self._logged_in = True
        return True

    def login(self, force=False):
        account = self.account
        if not account:
            raise ZlibError("accounts.missing", "未配置 Z-Library 账号")
        if not force and account.ready():
            self._logged_in = True
            return True
        if not (account.email and account.password):
            if account.ready():
                return True
            raise ZlibError(
                "accounts.missing",
                "需要 ZLIBRARY_EMAIL/ZLIBRARY_PASSWORD 或 "
                "ZLIBRARY_REMIX_USERID/ZLIBRARY_REMIX_USERKEY")
        origin = self.origin()
        try:
            payload = self._eapi_json(
                "POST", origin, "/eapi/user/login",
                data={"email": account.email, "password": account.password},
                timeout=min(self.timeout, 45))
            user = payload.get("user") or {}
            user_id = _text(user.get("id"))
            user_key = _text(user.get("remix_userkey")
                             or user.get("remix_user_key"))
            if user_id and user_key:
                account.remix_userid = user_id
                account.remix_userkey = user_key
                account.cookies["remix_userid"] = user_id
                account.cookies["remix_userkey"] = user_key
                self._logged_in = True
                return True
        except ZlibError as err:
            if err.code not in ("eapi.http", "eapi.rejected",
                                "accounts.login_failed"):
                raise
        return self._html_login(origin)

    def require_login(self):
        if not self.account or not self.account.has_login():
            raise ZlibError(
                "accounts.missing",
                "需要 Z-Library 账号：设置 ZLIBRARY_EMAIL/ZLIBRARY_PASSWORD 或 "
                "ZLIBRARY_REMIX_USERID/ZLIBRARY_REMIX_USERKEY")
        return self.login()

    def profile(self):
        self.require_login()
        origin = self.origin()
        payload = self._eapi_json("GET", origin, "/eapi/user/profile",
                                  timeout=min(self.timeout, 30))
        user = payload.get("user") or {}
        today = user.get("downloads_today")
        if today is None:
            today = user.get("dailyDownloadsCount")
        limit = user.get("downloads_limit")
        if limit is None:
            limit = user.get("dailyDownloadLimit")
        today_value = _int_or_none(today)
        limit_value = _int_or_none(limit)
        remaining = None
        if today_value is not None and limit_value is not None:
            remaining = max(0, limit_value - today_value)
        return {
            "user_id": _text(user.get("id")),
            "email": _text(user.get("email")),
            "premium": bool(user.get("isPremium")),
            "quota_today": today_value,
            "quota_limit": limit_value,
            "remaining": remaining,
        }

    def health(self):
        started = time.time()
        origin = self.origin(force=True)
        try:
            response = self._request(
                "GET", origin + "/eapi/info/domains",
                headers={"Accept": "application/json", "source": "android"},
                allow_redirects=False, timeout=min(self.timeout, 15))
            payload = _json_payload(response)
            eapi = bool(response.status_code == 200 and payload
                        and payload.get("success") == 1)
        except ZlibError:
            eapi = False
        return {
            "entry": self.doorway.entry_url,
            "final_origin": origin,
            "eapi": eapi,
            "dns_mode": self.doorway.resolver.mode,
            "hops": list(self.doorway.hops),
            "latency": round(time.time() - started, 2),
        }

    # ------------------------------------------------------------- 搜索

    @staticmethod
    def _search_form(query, page, limit, filters):
        data = {
            "message": _text(query),
            "page": str(max(1, int(page or 1))),
            "limit": str(max(1, min(int(limit or 20), 50))),
        }
        if filters.get("exact"):
            data["e"] = "1"
        if filters.get("year_from"):
            data["yearFrom"] = str(filters["year_from"])
        if filters.get("year_to"):
            data["yearTo"] = str(filters["year_to"])
        if filters.get("order"):
            data["order"] = str(filters["order"])
        for language in filters.get("languages") or []:
            if language:
                data.setdefault("languages[]", []).append(str(language).lower())
        for extension in filters.get("extensions") or []:
            if extension:
                data.setdefault("extensions[]", []).append(str(extension).lower())
        return data

    def search(self, query, page=1, limit=20, filters=None):
        filters = dict(filters or {})
        origin = self.origin()
        if self.account and self.account.email and self.account.password \
                and not self.account.ready():
            try:
                self.login()
            except ZlibError as err:
                logging.warning("[zlibrary] login before search failed: %s",
                                err.code)
        try:
            payload = self._eapi_json(
                "POST", origin, "/eapi/book/search",
                data=self._search_form(query, page, limit, filters),
                timeout=min(self.timeout, 60))
            books = []
            for raw in payload.get("books") or []:
                if isinstance(raw, dict):
                    books.append(_normalize_eapi_book(raw, origin))
            pagination = payload.get("pagination") or {}
            return {
                "books": [_public_book(book) for book in books],
                "page": _int_or_none(pagination.get("current")) or int(page or 1),
                "total_pages": _int_or_none(pagination.get("total_pages")) or 0,
                "total_items": _int_or_none(pagination.get("total_items")) or 0,
                "source": "eapi",
            }
        except ZlibError as err:
            if err.code in ("accounts.session_expired",
                            "accounts.login_failed", "accounts.missing",
                            "download.limit"):
                raise
            logging.info("[zlibrary] EAPI search failed (%s), trying HTML",
                         err.code)
            return self.html_search(origin, query, page, filters)

    def html_search(self, origin, query, page=1, filters=None):
        filters = dict(filters or {})
        params = [("page", str(max(1, int(page or 1))))]
        for language in filters.get("languages") or []:
            if language:
                params.append(("languages[]", str(language).lower()))
        for extension in filters.get("extensions") or []:
            if extension:
                params.append(("extensions[]", str(extension).lower()))
        if filters.get("year_from"):
            params.append(("yearFrom", str(filters["year_from"])))
        if filters.get("year_to"):
            params.append(("yearTo", str(filters["year_to"])))
        if filters.get("order"):
            params.append(("order", str(filters["order"])))
        if filters.get("exact"):
            params.append(("e", "1"))
        url = origin + "/s/" + quote(_text(query))
        if params:
            url += "?" + urlencode(params)
        response = self._challenge_request(
            "GET", url, cookies=self._account_cookies(),
            timeout=min(self.timeout, 60))
        if response.status_code >= 400:
            raise ZlibError("search.http", "HTTP %d" % response.status_code)
        books = _parse_bookcards(response.text, origin)
        if not books:
            raise ZlibError("search.parse", "no z-bookcard found")
        pages = [int(value) for value in
                 re.findall(r"[?&]page=(\d+)", response.text or "")]
        total_pages = max(pages) if pages else int(page or 1)
        return {
            "books": [_public_book(book) for book in books],
            "page": int(page or 1),
            "total_pages": max(total_pages, int(page or 1)),
            "total_items": 0,
            "source": "html",
        }

    # ------------------------------------------------------------- 下载

    def _prepare_download(self, origin, book, timeout=None):
        account = self.account
        if account and account.ready() and book.get("id") and book.get("hash"):
            try:
                payload = self._eapi_json(
                    "GET", origin,
                    "/eapi/book/%s/%s/file" % (book["id"], book["hash"]),
                    timeout=timeout)
                file_info = payload.get("file") or {}
                link = (file_info.get("downloadLink") or payload.get("downloadLink")
                        or payload.get("url") or payload.get("link"))
                if link:
                    target = _absolutize(self.origin(), _text(link))
                    _validate_https_url(target)
                    return {"url": target, "response": None}
            except ZlibError as err:
                if err.code in ("accounts.session_expired",
                                "accounts.login_failed", "download.limit"):
                    raise
                logging.info("[zlibrary] EAPI file unavailable: %s", err.code)
        path = _text(book.get("download"))
        if not path:
            href = _text(book.get("href"))
            if not href:
                raise ZlibError("download.no_link", "book has no link")
            page_url = _absolutize(origin, href)
            _validate_https_url(page_url)
            if urlsplit(page_url).netloc.lower() != urlsplit(origin).netloc.lower():
                raise ZlibError("download.no_link", "book link escaped origin")
            response = self._challenge_request(
                "GET", page_url, cookies=self._account_cookies(),
                timeout=timeout)
            if response.status_code >= 400:
                raise ZlibError("download.http", "HTTP %d" % response.status_code)
            soup = BeautifulSoup(response.text or "", "html.parser")
            for selector in ("a.addDownloadedBook", "a.dlButton"):
                link = soup.select_one(selector)
                if link is not None and link.get("href"):
                    path = _text(link.get("href"))
                    break
            if not path:
                match = re.search(r'href=["\'](/dl/[^"\']+)["\']',
                                  response.text or "")
                if match:
                    path = match.group(1)
            if not path:
                raise ZlibError("download.no_link", "no /dl/ link on book page")
        url = _absolutize(origin, path)
        _validate_https_url(url)
        if urlsplit(url).netloc.lower() != urlsplit(origin).netloc.lower():
            raise ZlibError("download.no_link", "download path escaped origin")
        cookies = self._account_cookies()
        for _attempt in range(4):
            try:
                with self._lock:
                    response = self.session.get(
                        url, allow_redirects=False, stream=True,
                        cookies=cookies, timeout=timeout or self.timeout)
            except requests.RequestException as err:
                raise ZlibError("download.http", _safe_error_text(err, 220))
            if response.status_code in (403, 503) and _is_challenge(response):
                _solve_challenge(self.session, response)
                response.close()
                continue
            if response.status_code in (301, 302, 303, 307, 308):
                location = response.headers.get("Location")
                response.close()
                if not location:
                    raise ZlibError("download.http", "redirect without Location")
                target = urljoin(url, location)
                _validate_https_url(target)
                return {"url": target, "response": None}
            if response.status_code >= 400:
                error = _html_download_error(
                    response, guest=not (self.account and self.account.ready()))
                response.close()
                raise error
            content_type = (response.headers.get("Content-Type") or "").lower()
            if "text/html" in content_type:
                if _is_challenge(response):
                    _solve_challenge(self.session, response)
                    response.close()
                    continue
                error = _html_download_error(
                    response, guest=not (self.account and self.account.ready()))
                response.close()
                raise error
            return {"url": response.url, "response": response}
        raise ZlibError("challenge.unsupported", "challenge did not pass")

    def _new_download_session(self):
        session = requests.Session()
        session.trust_env = False
        session.headers.update({
            "User-Agent": BROWSER_HEADERS["User-Agent"],
            "Accept": "*/*",
        })
        session.mount("https://", DohHttpAdapter(self.doorway.resolver))
        return session

    def download_token(self, book_token, dest_path, *, overwrite=False,
                       max_bytes=512 * 1024 * 1024, timeout=None):
        book = _decode_book_token(book_token)
        dest = os.path.abspath(os.path.expanduser(_text(dest_path)))
        if not _text(dest_path).strip():
            raise ZlibError("params.invalid", "output path is required")
        if os.path.isdir(dest):
            raise ZlibError("params.invalid", "output path is a directory")
        if os.path.exists(dest) and not overwrite:
            raise ZlibError("output.exists",
                            "output file exists (use --overwrite): %s" % dest)
        parent = os.path.dirname(dest)
        if parent:
            os.makedirs(parent, exist_ok=True)
        origin = self.origin()
        if self.account and self.account.email and self.account.password \
                and not self.account.ready():
            try:
                self.login()
            except ZlibError as err:
                logging.warning("[zlibrary] login before download failed: %s",
                                err.code)
        target = self._prepare_download(origin, book, timeout=timeout)
        response = target.get("response")
        download_session = None
        if response is None:
            url = _validate_https_url(_text(target.get("url")))
            download_session = self._new_download_session()
            try:
                response = download_session.get(
                    url, stream=True, timeout=timeout or self.timeout)
            except requests.RequestException as err:
                download_session.close()
                raise ZlibError("download.http", _safe_error_text(err, 220))
        temp_path = dest + ".part-%d" % os.getpid()
        try:
            if response.status_code >= 400:
                raise ZlibError("download.http",
                                "HTTP %d" % response.status_code)
            content_type = (response.headers.get("Content-Type") or "").lower()
            if "text/html" in content_type:
                raise ZlibError("download.html", "server returned HTML")
            length = response.headers.get("Content-Length") or ""
            total = int(length) if length.isdigit() else None
            if total is not None and total > max_bytes:
                raise ZlibError("download.too_large", "%d > %d" % (total, max_bytes))
            written = 0
            with open(temp_path, "wb") as handle:
                for chunk in response.iter_content(CHUNK_SIZE):
                    if not chunk:
                        continue
                    written += len(chunk)
                    if written > max_bytes:
                        raise ZlibError("download.too_large", "> %d" % max_bytes)
                    handle.write(chunk)
            os.replace(temp_path, dest)
            return {
                "path": dest,
                "size": written,
                "extension": os.path.splitext(dest)[1].lstrip(".").lower(),
                "title": book.get("title") or "",
            }
        finally:
            try:
                response.close()
            except Exception:
                pass
            if download_session is not None:
                download_session.close()
            if os.path.exists(temp_path):
                try:
                    os.remove(temp_path)
                except OSError:
                    pass

    # ------------------------------------------------------------- 上传

    def _papi_headers(self, origin):
        return {
            "Accept": "application/json, text/html, */*",
            "Referer": origin + "/book-add",
            "X-Requested-With": "XMLHttpRequest",
        }

    def _papi_json(self, method, origin, path, *, data=None, files=None,
                   timeout=None):
        if not path.startswith("/papi/"):
            raise ZlibError("upload.invalid", "bad upload path")
        response = self._request(
            method, origin + path, data=data, files=files,
            headers=self._papi_headers(origin),
            cookies=self._account_cookies(), timeout=timeout,
            allow_redirects=False)
        status = response.status_code
        if status in (301, 302, 303, 307, 308):
            raise ZlibError("upload.auth", "redirected (login required)")
        if status in (401, 403):
            raise ZlibError("upload.auth", "HTTP %d" % status)
        payload = _json_payload(response)
        if status == 204 and not payload:
            return {"success": 1}
        if not payload:
            raise ZlibError("upload.http", "invalid JSON (HTTP %d)" % status)
        if payload.get("success") != 1:
            error = _text(payload.get("error") or payload.get("message")
                          or "upload rejected")
            low = error.lower()
            if ("login" in low or "authoriz" in low or "session" in low
                    or (status == 404 and "not found" in low)):
                raise ZlibError("upload.auth", error)
            raise ZlibError("upload.rejected", error)
        return payload

    def _upload_page(self, origin, path, timeout=None):
        if not path.startswith("/"):
            raise ZlibError("upload.invalid", "bad page path")
        headers = {
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Referer": origin + "/book-add",
        }
        response = self._request(
            "GET", origin + path, headers=headers,
            cookies=self._account_cookies(), timeout=timeout,
            allow_redirects=False)
        if _is_challenge(response):
            _solve_challenge(self.session, response)
            response = self._request(
                "GET", origin + path, headers=headers,
                cookies=self._account_cookies(), timeout=timeout,
                allow_redirects=False)
        status = response.status_code
        if status in (301, 302, 303, 307, 308):
            raise ZlibError("upload.auth", "redirected (login required)")
        if status in (401, 403):
            raise ZlibError("upload.auth", "HTTP %d" % status)
        if status >= 400:
            raise ZlibError("upload.http", "HTTP %d" % status)
        return response.text or ""

    def fetch_drafts(self):
        self.require_login()
        origin = self.origin()
        html = self._upload_page(origin, "/book-add",
                                 timeout=min(self.timeout, 60))
        return _parse_book_list(html)

    def fetch_uploaded(self):
        self.require_login()
        origin = self.origin()
        html = self._upload_page(origin, "/users/uploads",
                                 timeout=min(self.timeout, 60))
        return _parse_uploaded_page(html, origin)

    def upload_create(self, path):
        self.require_login()
        raw_path = _text(path).strip()
        if not raw_path or not os.path.isfile(raw_path):
            raise ZlibError("params.invalid", "文件不存在: %s" % raw_path)
        filename = os.path.basename(raw_path.replace("\\", "/"))
        mime, ext = _upload_mime(filename)
        if ext not in UPLOAD_EXTENSIONS:
            raise ZlibError(
                "params.invalid",
                "不支持的文件扩展名 .%s；允许：%s" % (
                    ext or "?", ", ".join(UPLOAD_EXTENSIONS)))
        if os.path.getsize(raw_path) > MAX_UPLOAD_BYTES:
            raise ZlibError("upload.too_large", "file exceeds %d MB" % (
                MAX_UPLOAD_BYTES // (1024 * 1024)))
        with open(raw_path, "rb") as handle:
            data = handle.read()
        if not data:
            raise ZlibError("params.invalid", "文件内容为空")
        origin = self.origin()
        payload = self._papi_json(
            "POST", origin, "/papi/book-temporary/upload",
            files={"file": (filename, data, mime)}, timeout=max(120, self.timeout))
        book = payload.get("book") or {}
        if not isinstance(book, dict) or not book.get("id"):
            raise ZlibError("upload.rejected", "upload returned no book")
        return _normalize_draft(book, None)

    def upload_save(self, temp_id, updates):
        self.require_login()
        temp_id = _temp_id(temp_id)
        updates = updates if isinstance(updates, dict) else {}
        current = {}
        try:
            for draft in self.fetch_drafts():
                if draft.get("id") == temp_id:
                    current = draft
                    break
        except ZlibError as err:
            logging.warning("[zlibrary] fetch drafts before save failed: %s",
                            err.code)
        meta = {}
        for key in ("title", "author", "publisher", "series", "volume",
                    "edition", "year", "pages", "language", "description"):
            meta[key] = updates[key] if key in updates else _text(current.get(key))
        meta["adult"] = (bool(updates["adult"]) if "adult" in updates
                         else bool(current.get("adult")))
        meta["isbn"] = (updates["isbn"] if "isbn" in updates
                        else _text(current.get("isbn")))
        meta["categories"] = (updates["categories"] if "categories" in updates
                              else list(current.get("categories") or []))
        if not meta["title"].strip() or not meta["author"].strip():
            raise ZlibError("upload.invalid", "书名和作者不能为空")
        origin = self.origin()
        self._papi_json("POST", origin, "/papi/book-temporary/%s" % temp_id,
                        data=_upload_form(meta), timeout=min(self.timeout, 60))
        result = {key: meta[key] for key in (
            "title", "author", "publisher", "series", "volume", "edition",
            "year", "pages", "language", "description", "adult", "isbn",
            "categories")}
        result["id"] = temp_id
        return result

    def upload_cover(self, temp_id, path):
        self.require_login()
        temp_id = _temp_id(temp_id)
        raw_path = _text(path).strip()
        if not raw_path or not os.path.isfile(raw_path):
            raise ZlibError("params.invalid", "封面文件不存在: %s" % raw_path)
        filename = os.path.basename(raw_path.replace("\\", "/"))
        mime, ext = _image_mime(filename)
        if not ext:
            raise ZlibError("params.invalid",
                            "封面仅支持 jpg/jpeg/png/webp")
        if os.path.getsize(raw_path) > MAX_COVER_BYTES:
            raise ZlibError("upload.too_large", "cover exceeds %d MB" % (
                MAX_COVER_BYTES // (1024 * 1024)))
        with open(raw_path, "rb") as handle:
            data = handle.read()
        if not data:
            raise ZlibError("params.invalid", "封面文件为空")
        origin = self.origin()
        payload = self._papi_json(
            "POST", origin, "/papi/book-temporary/%s/cover" % temp_id,
            files={"cover": (filename, data, mime)},
            timeout=min(self.timeout, 60))
        cover = ""
        if isinstance(payload, dict):
            cover = (payload.get("cover")
                     or (payload.get("book") or {}).get("cover") or "")
        return {"id": temp_id, "cover": _text(cover)}

    def upload_confirm(self, temp_id, content_type="book"):
        self.require_login()
        temp_id = _temp_id(temp_id)
        content_type = _text(content_type).strip() or "book"
        origin = self.origin()
        self._papi_json(
            "POST", origin, "/papi/book-temporary/%s/confirm" % temp_id,
            data={"content_type": content_type},
            timeout=min(self.timeout, 60))
        return {"id": temp_id, "status": "submitted"}

    def upload_discard(self, temp_id):
        self.require_login()
        temp_id = _temp_id(temp_id)
        origin = self.origin()
        self._papi_json("DELETE", origin, "/papi/book-temporary/%s" % temp_id,
                        timeout=min(self.timeout, 60))
        return {"id": temp_id, "discarded": True}
