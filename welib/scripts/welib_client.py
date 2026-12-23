# -*- coding: utf-8 -*-
"""WeLib HTML search/login/download client."""

import base64
import hashlib
import ipaddress
import json
import os
import re
from urllib.parse import urljoin, urlsplit

import requests
from bs4 import BeautifulSoup

DEFAULT_ENTRY = "https://welib.gl/"
BROWSER_HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                   "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 "
                   "Safari/537.36"),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.7",
}


class WelibError(Exception):
    def __init__(self, code, message="", detail=""):
        super(WelibError, self).__init__(message or code)
        self.code = code
        self.message = message or code
        self.detail = detail or ""


def _text(value):
    return "" if value is None else str(value).strip()


def normalize_entry(value):
    raw = (_text(value) or DEFAULT_ENTRY).strip()
    if raw.startswith("http://"):
        raw = "https://" + raw[7:]
    elif not raw.startswith("https://"):
        raw = "https://" + raw
    parts = urlsplit(raw)
    if not parts.netloc or parts.username or parts.password:
        raise WelibError("params.invalid", "invalid entry URL")
    return raw if raw.endswith("/") else raw + "/"


def normalize_md5(value):
    md5 = _text(value).lower()
    if not re.fullmatch(r"[0-9a-f]{32}", md5):
        raise WelibError("params.invalid", "MD5 must contain exactly 32 hexadecimal characters")
    return md5


def encode_book_token(book):
    payload = {
        "id": _text(book.get("id")),
        "md5": _text(book.get("md5")).lower(),
        "download": _text(book.get("download")),
        "detail": _text(book.get("detail")),
        "title": _text(book.get("title")),
        "extension": _text(book.get("extension")).lower(),
    }
    raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def decode_book_token(token):
    if not _text(token):
        raise WelibError("params.invalid", "book_token is required")
    try:
        padded = token + "=" * (-len(token) % 4)
        payload = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8"))
    except Exception:
        raise WelibError("params.invalid", "invalid book_token")
    if not isinstance(payload, dict):
        raise WelibError("params.invalid", "invalid book_token")
    if not (payload.get("download") or payload.get("detail")):
        raise WelibError("params.invalid", "book_token has no download route")
    return payload


class Account:
    def __init__(self, email="", password="", cookies=None):
        self.email = email
        self.password = password
        self.cookies = cookies or {}

    @classmethod
    def from_env(cls, env):
        email = _text(env.get("WELIB_EMAIL"))
        password = env.get("WELIB_PASSWORD")
        if password is None:
            password = ""
        else:
            password = str(password)
        raw = _text(env.get("WELIB_COOKIES"))
        cookies = {}
        if raw:
            try:
                parsed = json.loads(raw)
                if not isinstance(parsed, dict):
                    raise ValueError
                cookies = {str(k): str(v) for k, v in parsed.items()}
            except (ValueError, TypeError, json.JSONDecodeError):
                for item in raw.split(";"):
                    if "=" not in item:
                        continue
                    k, v = item.split("=", 1)
                    k = k.strip()
                    v = v.strip()
                    if k and "\n" not in k and ";" not in k:
                        cookies[k] = v
        return cls(email=email, password=password, cookies=cookies)

    def has_login(self):
        return bool(self.email and self.password) or bool(self.cookies)


def is_challenge(html):
    low = (html or "").lower()
    return "verify you are human" in low or "h-captcha" in low or "hcaptcha" in low


def is_login_url(url):
    path = urlsplit(url).path.lower()
    return path.startswith("/login") or path.startswith("/account/login")


def origin_of(url):
    parts = urlsplit(url)
    return "%s://%s" % (parts.scheme, parts.netloc)


def is_public_https_url(url):
    parts = urlsplit(url)
    if parts.scheme != "https" or parts.username or parts.password:
        return False
    host = parts.hostname or ""
    try:
        ip = ipaddress.ip_address(host)
        return ip.is_global
    except ValueError:
        return bool(host)


class WelibClient:
    def __init__(self, entry_url=DEFAULT_ENTRY, timeout=30, account=None):
        self.entry = normalize_entry(entry_url)
        self.timeout = timeout
        self.account = account or Account()
        self.session = requests.Session()
        self.session.trust_env = False
        self.session.headers.update(BROWSER_HEADERS)
        self.origin = origin_of(self.entry)
        if self.account.cookies:
            self.session.cookies.update(self.account.cookies)

    def _get(self, url, **kwargs):
        try:
            return self.session.get(url, timeout=self.timeout, **kwargs)
        except requests.RequestException as exc:
            raise WelibError("entry.unreachable", "WeLib request failed", str(exc))

    def health(self):
        response = self._get(self.entry, allow_redirects=True)
        if response.status_code != 200:
            raise WelibError("entry.http", "HTTP %d" % response.status_code)
        if is_challenge(response.text):
            return {"entry": self.entry, "origin": origin_of(response.url),
                    "challenge": "hcaptcha", "search": "cookie_required"}
        return {"entry": self.entry, "origin": origin_of(response.url),
                "challenge": None, "search": "available"}

    def login(self, force=False):
        del force
        if not self.account.email or not self.account.password:
            if self.account.cookies:
                return self.profile()
            raise WelibError("accounts.missing", "set WELIB_EMAIL/WELIB_PASSWORD or WELIB_COOKIES")
        response = self._get(urljoin(self.entry, "/login"))
        if is_challenge(response.text):
            raise WelibError("accounts.captcha_required",
                             "complete hCaptcha in a browser, then set WELIB_COOKIES")
        soup = BeautifulSoup(response.text, "html.parser")
        form = soup.find("form", action="/account/")
        if not form:
            raise WelibError("accounts.login_failed", "login form not found")
        try:
            result = self.session.post(
                urljoin(self.entry, "/account/"),
                data={"email": self.account.email, "password": self.account.password},
                timeout=self.timeout,
                allow_redirects=True)
        except requests.RequestException as exc:
            raise WelibError("accounts.login_failed", "login request failed", str(exc))
        if is_challenge(result.text):
            raise WelibError("accounts.captcha_required",
                             "complete hCaptcha in a browser, then set WELIB_COOKIES")
        if is_login_url(result.url):
            raise WelibError("accounts.login_failed", "incorrect email or password")
        return self.profile()

    def require_login(self):
        if not self.account.has_login():
            raise WelibError("accounts.missing",
                             "set WELIB_EMAIL/WELIB_PASSWORD or WELIB_COOKIES")
        if self.account.email and self.account.password:
            return self.login()
        return self.profile()

    def profile(self):
        response = self._get(urljoin(self.entry, "/account/"))
        if is_challenge(response.text):
            raise WelibError("accounts.captcha_required",
                             "complete hCaptcha in a browser, then set WELIB_COOKIES")
        if is_login_url(response.url) or "/login" in response.url:
            raise WelibError("accounts.session_expired", "login required")
        soup = BeautifulSoup(response.text, "html.parser")
        title = _text(soup.title.get_text(" ", strip=True)) if soup.title else ""
        return {"authenticated": bool(self.account.has_login()), "page_title": title,
                "account_url": urljoin(self.entry, "/account/")}

    def _search_params(self, query="", title="", author="", isbn="", md5="",
                       page=1, limit=20, languages=None, extensions=None,
                       year_from=None, year_to=None, order=None):
        del limit
        parts = []
        if query:
            parts.append(query)
        if title:
            parts.append('title:"%s"' % title.replace('"', ""))
        if author:
            parts.append('author:"%s"' % author.replace('"', ""))
        if isbn:
            digits = re.sub(r"[^\dXx-]", "", isbn)
            if not digits:
                raise WelibError("params.invalid", "invalid ISBN")
            parts.append("isbn:" + digits)
        if md5:
            parts.append("md5:" + normalize_md5(md5))
        params = {"q": " ".join(parts), "page": page}
        if languages:
            params["lang"] = languages
        if extensions:
            params["ext"] = [item.lower() for item in extensions]
        if year_from is not None:
            params["year_from"] = year_from
        if year_to is not None:
            params["year_to"] = year_to
        if order:
            params["sort"] = order
        return params

    def _parse_search_html(self, html, origin):
        soup = BeautifulSoup(html or "", "html.parser")
        books = []
        seen = set()
        for card in soup.select("[class*='book'], [class*='result'], z-bookcard"):
            text = card.get_text(" ", strip=True)
            href = card.get("href") or card.get("download") or ""
            if not href:
                link = card.find("a", href=True)
                if link:
                    href = link.get("href")
            if not text or not href:
                continue
            title = ""
            title_slot = card.select_one("[slot='title']")
            if title_slot:
                title = _text(title_slot.get_text(" ", strip=True))
            if not title:
                heading = card.find(["h1", "h2", "h3", "h4"])
                title = _text(heading.get_text(" ", strip=True)) if heading else ""
            if not title:
                continue
            detail = urljoin(origin, href)
            download = ""
            if "/auto_download/" in detail or "/dl/" in detail:
                download = detail
            md5 = ""
            md5_match = re.search(r"(?<![0-9a-f])[0-9a-f]{32}(?![0-9a-f])",
                                  " ".join([card.get("md5") or "", card.get("id") or "",
                                            text, href]))
            if md5_match:
                md5 = md5_match.group(0).lower()
            author_slot = card.select_one("[slot='author']")
            author = _text(author_slot.get_text(" ", strip=True)) if author_slot else ""
            key = md5 or detail
            if key in seen:
                continue
            seen.add(key)
            book = {
                "id": _text(card.get("id")),
                "title": title,
                "author": author,
                "year": _text(card.get("year")),
                "publisher": _text(card.get("publisher")),
                "language": _text(card.get("language")),
                "extension": _text(card.get("extension")).lower(),
                "size": _text(card.get("filesize")),
                "md5": md5,
                "detail": detail,
                "download": download,
            }
            book["book_token"] = encode_book_token(book)
            books.append(book)
        return books

    def search(self, query="", title="", author="", isbn="", md5=None, page=1,
               limit=20, languages=None, extensions=None, year_from=None,
               year_to=None, order=None):
        if not any([query, title, author, isbn, md5]):
            raise WelibError("params.invalid", "at least one search condition is required")
        params = self._search_params(
            query=query, title=title, author=author, isbn=isbn, md5=md5 or "",
            page=page, limit=limit, languages=languages, extensions=extensions,
            year_from=year_from, year_to=year_to, order=order)
        response = self._get(urljoin(self.entry, "/search"), params=params)
        if is_challenge(response.text):
            raise WelibError("accounts.captcha_required",
                             "complete hCaptcha in a browser, then set WELIB_COOKIES")
        if is_login_url(response.url):
            raise WelibError("accounts.session_expired", "login required")
        books = self._parse_search_html(response.text, origin_of(response.url))
        if md5 and len(books) == 0:
            normalized = normalize_md5(md5)
            params = dict(params)
            params["q"] = normalized
            response = self._get(urljoin(self.entry, "/search"), params=params)
            if is_challenge(response.text):
                raise WelibError("accounts.captcha_required",
                                 "complete hCaptcha in a browser, then set WELIB_COOKIES")
            books = self._parse_search_html(response.text, origin_of(response.url))
            books = [book for book in books if book.get("md5") == normalized]
        return {"books": books, "page": page, "limit": limit,
                "total_items": None, "total_pages": None, "source": "html"}

    def _prepare_download_url(self, book):
        download = _text(book.get("download"))
        detail = _text(book.get("detail"))
        candidate = download or detail
        if not candidate:
            raise WelibError("download.no_link", "book has no download route")
        if not candidate.startswith("https://"):
            raise WelibError("download.no_link", "download URL must use HTTPS")
        parts = urlsplit(candidate)
        if not is_public_https_url(candidate):
            raise WelibError("download.no_link", "download URL is not public HTTPS")
        if not download and detail:
            response = self._get(detail, allow_redirects=True)
            if is_challenge(response.text) or is_login_url(response.url):
                raise WelibError("accounts.session_expired", "login required")
            soup = BeautifulSoup(response.text, "html.parser")
            for link in soup.find_all("a", href=True):
                href = urljoin(response.url, link["href"])
                if "/auto_download/" in href or "/dl/" in href:
                    if is_public_https_url(href):
                        return href
            raise WelibError("download.no_link", "no download link on detail page")
        del parts
        return candidate

    def download_token(self, book_token, dest_path, overwrite=False, max_bytes=None,
                       timeout=None):
        del timeout
        book = decode_book_token(book_token)
        output = os.path.abspath(os.path.expanduser(dest_path))
        if os.path.exists(output) and not overwrite:
            raise WelibError("output.exists", "output file exists; use --overwrite")
        url = self._prepare_download_url(book)
        if not is_public_https_url(url):
            raise WelibError("download.no_link", "download URL is not public HTTPS")
        parent = os.path.dirname(output)
        if parent:
            os.makedirs(parent, exist_ok=True)
        temporary = "%s.part-%d" % (output, os.getpid())
        sha = hashlib.sha256()
        md5 = hashlib.md5()
        total = 0
        try:
            response = self.session.get(url, timeout=self.timeout,
                                        allow_redirects=True, stream=True)
        except requests.RequestException as exc:
            raise WelibError("download.http", "download request failed", str(exc))
        try:
            if is_login_url(response.url):
                raise WelibError("accounts.session_expired", "login required")
            content_type = response.headers.get("Content-Type", "").lower()
            if "text/html" in content_type:
                raise WelibError("download.html", "server returned HTML")
            if response.status_code >= 400:
                raise WelibError("download.http", "HTTP %d" % response.status_code)
            with open(temporary, "wb") as handle:
                for chunk in response.iter_content(chunk_size=64 * 1024):
                    if not chunk:
                        continue
                    total += len(chunk)
                    if max_bytes is not None and total > max_bytes:
                        raise WelibError("download.too_large",
                                         "download exceeds configured limit")
                    handle.write(chunk)
                    sha.update(chunk)
                    md5.update(chunk)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, output)
        finally:
            response.close()
            if os.path.exists(temporary):
                os.unlink(temporary)
        return {"path": output, "size": total, "sha256": sha.hexdigest(),
                "md5": md5.hexdigest(), "extension": _text(book.get("extension")),
                "content_type": content_type}
