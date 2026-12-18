# -*- coding: utf-8 -*-
"""zlibrary 独立 skill 离线测试：挑战、解析、请求构造、上传与 CLI 输出。"""

import contextlib
import hashlib
import io
import json
import os
import re
import sys
import tempfile
import unittest
from unittest import mock

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
SKILL_ROOT = os.path.dirname(TESTS_DIR)
sys.path.insert(0, os.path.join(SKILL_ROOT, "scripts"))

import zlibrary_api as api  # noqa: E402
import zlibrary_client as zc  # noqa: E402


class FakeCookies(object):
    def __init__(self):
        self.values = {}

    def set(self, name, value, domain=None, path=None):
        self.values[name] = value


class FakeChallengeSession(object):
    def __init__(self):
        self.cookies = FakeCookies()


class FakeResp(object):
    def __init__(self, status=200, payload=None, text="", headers=None,
                 url="https://origin.test/", json_error=False, body=b""):
        self.status_code = status
        self._payload = payload or {}
        self.text = text
        self.headers = headers or {}
        self.url = url
        self._json_error = json_error
        self._body = body

    def json(self):
        if self._json_error:
            raise ValueError("not json")
        return self._payload

    def iter_content(self, size):
        if self._body:
            yield self._body

    def close(self):
        pass


def run_main(argv, client=None, env=None):
    out = io.StringIO()
    code = 0
    with contextlib.redirect_stdout(out):
        try:
            api.main(argv, client=client, env=env)
        except SystemExit as exc:
            code = exc.code if isinstance(exc.code, int) else 1
    return code, json.loads(out.getvalue()), out.getvalue()


class FakeClient(object):
    def __init__(self):
        self.calls = []
        self.health_result = {"final_origin": "https://origin.test", "eapi": True}
        self.profile_result = {"email": "u@example.test", "remaining": 5}
        self.search_result = {"books": [], "page": 1, "total_pages": 1,
                              "total_items": 0, "source": "eapi"}
        self.download_result = {"path": "/tmp/out.epub", "size": 3}
        self.drafts = []
        self.uploaded = []
        self.upload_result = {"id": "42", "title": "T"}
        self.saved_result = {"id": "42", "title": "New"}
        self.cover_result = {"id": "42", "cover": "https://cover/x.jpg"}
        self.confirm_result = {"id": "42", "status": "submitted"}
        self.discard_result = {"id": "42", "discarded": True}
        self.error = None

    def _record(self, *call):
        if self.error is not None:
            raise self.error
        self.calls.append(call)

    def health(self):
        self._record("health")
        return self.health_result

    def profile(self):
        self._record("profile")
        return self.profile_result

    def search(self, query, page=1, limit=20, filters=None):
        self._record("search", query, page, limit, filters)
        return self.search_result

    def download_token(self, token, output, **kwargs):
        self._record("download", token, output, kwargs)
        return self.download_result

    def fetch_drafts(self):
        self._record("uploads")
        return self.drafts

    def fetch_uploaded(self):
        self._record("uploaded")
        return self.uploaded

    def upload_create(self, path):
        self._record("upload", path)
        return self.upload_result

    def upload_save(self, temp_id, updates):
        self._record("upload-save", temp_id, updates)
        return self.saved_result

    def upload_cover(self, temp_id, path):
        self._record("upload-cover", temp_id, path)
        return self.cover_result

    def upload_confirm(self, temp_id, content_type="book"):
        self._record("upload-confirm", temp_id, content_type)
        return self.confirm_result

    def upload_discard(self, temp_id):
        self._record("upload-discard", temp_id)
        return self.discard_result


class ChallengeAndParseTest(unittest.TestCase):
    def test_solves_observed_sha1_pow(self):
        token = "3" + "A" * 39
        index = int(token[0], 16)
        expected = None
        for i in range(2_000_000):
            digest = hashlib.sha1((token + str(i)).encode("ascii")).digest()
            if digest[index] == 0xB0 and digest[index + 1] == 0x0B:
                expected = i
                break
        self.assertIsNotNone(expected)
        text = ("<html><script>a0_0x2a54=['%s','c_token=','array'];"
                "</script></html>" % token)
        session = FakeChallengeSession()
        solved = zc._solve_challenge(
            session, FakeResp(text=text, url="https://zh.example.test/"))
        self.assertEqual(solved, expected)
        self.assertEqual(session.cookies.values["c_token"], token + str(expected))
        self.assertIn("c_time", session.cookies.values)
        with self.assertRaises(zc.ZlibError) as ctx:
            zc._solve_challenge(FakeChallengeSession(),
                                FakeResp(text="<html></html>", url="https://x/"))
        self.assertEqual(ctx.exception.code, "challenge.unsupported")

    def test_book_token_roundtrip_and_invalid(self):
        token = zc._encode_book_token({
            "id": "1", "hash": "abc", "href": "/book/1/t.html",
            "download": "/dl/x", "title": "T",
        })
        decoded = zc._decode_book_token(token)
        self.assertEqual(decoded["id"], "1")
        self.assertEqual(decoded["hash"], "abc")
        self.assertEqual(decoded["download"], "/dl/x")
        self.assertEqual(decoded["title"], "T")
        for bad in ("", "!!!", zc.base64.urlsafe_b64encode(b"{}").decode()):
            with self.assertRaises(zc.ZlibError) as ctx:
                zc._decode_book_token(bad)
            self.assertEqual(ctx.exception.code, "params.invalid")

    def test_parse_bookcards_and_normalize_eapi_book(self):
        html = """
        <z-bookcard id="123" href="/book/123/x.html" download="/dl/token"
          extension="EPUB" filesize="1.2 MB" language="English" year="2020"
          publisher="P"><div slot="title">Title</div>
          <div slot="author">Author</div></z-bookcard>
        """
        books = zc._parse_bookcards(html, "https://origin.test")
        self.assertEqual(len(books), 1)
        self.assertEqual(books[0]["title"], "Title")
        self.assertEqual(books[0]["download"], "/dl/token")
        book = zc._normalize_eapi_book({
            "id": 1, "hash": "abc", "title": "T", "author": "A",
            "extension": "EPUB", "filesizeString": "1 MB",
            "dl": "/dl/x", "href": "https://origin.test/book/1/t.html",
        }, "https://origin.test")
        self.assertEqual(book["id"], "1")
        self.assertEqual(book["extension"], "epub")
        self.assertEqual(book["download"], "/dl/x")
        self.assertEqual(book["href"], "/book/1/t.html")

    def test_parse_book_list_and_uploaded_page(self):
        html = (
            '<script>window.bookList = {"42": {"id": 42, "title": "Draft", '
            '"author": "A", "extension": "EPUB", "filesizeString": "1 MB", '
            '"status": "metadata-fetched", "identifier": "9781"}}</script>')
        drafts = zc._parse_book_list(html)
        self.assertEqual(len(drafts), 1)
        self.assertEqual(drafts[0]["id"], "42")
        self.assertEqual(drafts[0]["title"], "Draft")
        self.assertEqual(drafts[0]["isbn"], "9781")
        self.assertEqual(zc._parse_book_list("window.bookList = {}"), [])
        self.assertEqual(zc._parse_book_list("window.bookList = {bad"), [])
        uploaded_html = (
            '<div class="book-item resItemBoxBooks moderated_accepted">'
            '<z-bookcard id="129552261" deleted="0" '
            'href="/book/qPMVx2k4Kr/the-time-machine.html" '
            'extension="epub" filesize="159 KB">'
            '<img data-src="https://cover.example/a.jpg" />'
            '<div slot="title">The Time Machine</div>'
            '<div slot="author">H. G. Wells</div>'
            '<div slot="end"><span class="z-book-moderation-status accepted">'
            '确认</span></div></z-bookcard></div>'
            '<div class="book-item resItemBoxBooks moderated_not_moderated">'
            '<z-bookcard id="7" href="/book/x/pending.html">'
            '<div slot="title">Pending</div></z-bookcard></div>'
            '<div class="book-item resItemBoxBooks moderated_declined">'
            '<z-bookcard id="8" deleted="1" href="/book/x/deleted.html">'
            '</z-bookcard></div>')
        uploaded = zc._parse_uploaded_page(uploaded_html, "https://origin.test")
        self.assertEqual(len(uploaded), 2)
        self.assertEqual(uploaded[0]["status"], "accepted")
        self.assertEqual(uploaded[0]["url"],
                         "https://origin.test/book/qPMVx2k4Kr/the-time-machine.html")
        self.assertEqual(uploaded[0]["cover"], "https://cover.example/a.jpg")
        self.assertEqual(uploaded[1]["status"], "pending")


class ClientTest(unittest.TestCase):
    def make_client(self, account=None):
        client = zc.ZlibClient("https://origin.test/", dns_mode="system",
                               timeout=5, account=account)
        client.origin = lambda force=False: "https://origin.test"
        return client

    def test_search_posts_form_with_account_headers_and_cookies(self):
        account = zc.Account(remix_userid="1001", remix_userkey="key")
        client = self.make_client(account)
        captured = {}

        def fake_request(method, url, **kwargs):
            captured.update(method=method, url=url, kwargs=kwargs)
            return FakeResp(payload={
                "success": 1,
                "books": [{
                    "id": 123, "hash": "abc", "title": "T", "author": "A",
                    "extension": "EPUB", "filesizeString": "1 MB",
                    "dl": "/dl/x", "href": "https://origin.test/book/1/t.html",
                }],
                "pagination": {"current": 2, "total_pages": 3,
                               "total_items": 25},
            })

        client._request = fake_request
        data = client.search("三体", page=2, limit=20, filters={
            "languages": ["chinese"], "extensions": ["EPUB"],
            "year_from": 2000, "year_to": 2024, "order": "newest", "exact": True,
        })
        self.assertEqual(captured["method"], "POST")
        self.assertEqual(captured["url"], "https://origin.test/eapi/book/search")
        kwargs = captured["kwargs"]
        self.assertEqual(kwargs["headers"]["source"], "android")
        self.assertEqual(kwargs["headers"]["remix-userid"], "1001")
        self.assertEqual(kwargs["headers"]["remix-userkey"], "key")
        self.assertEqual(kwargs["cookies"]["remix_userid"], "1001")
        form = kwargs["data"]
        self.assertEqual(form["message"], "三体")
        self.assertEqual(form["page"], "2")
        self.assertEqual(form["limit"], "20")
        self.assertEqual(form["languages[]"], ["chinese"])
        self.assertEqual(form["extensions[]"], ["epub"])
        self.assertEqual(form["yearFrom"], "2000")
        self.assertEqual(form["yearTo"], "2024")
        self.assertEqual(form["order"], "newest")
        self.assertEqual(form["e"], "1")
        self.assertEqual(data["source"], "eapi")
        self.assertEqual(data["total_pages"], 3)
        self.assertEqual(data["total_items"], 25)
        book = data["books"][0]
        self.assertNotIn("href", book)
        self.assertNotIn("download", book)
        decoded = zc._decode_book_token(book["book_token"])
        self.assertEqual(decoded["id"], "123")
        self.assertEqual(decoded["hash"], "abc")

    def test_html_search_fallback(self):
        client = self.make_client()
        client._eapi_json = mock.Mock(side_effect=zc.ZlibError("eapi.http", "down"))
        client._challenge_request = lambda *a, **k: FakeResp(text=(
            '<z-bookcard id="123" href="/book/123/x.html" '
            'download="/dl/token" extension="epub" filesize="1 MB">'
            '<div slot="title">T</div><div slot="author">A</div>'
            '</z-bookcard><a href="?page=4">4</a>'))
        data = client.search("q", page=2, limit=20, filters={"exact": True})
        self.assertEqual(data["source"], "html")
        self.assertEqual(data["total_pages"], 4)
        self.assertEqual(data["books"][0]["title"], "T")
        self.assertIn("book_token", data["books"][0])

    def test_login_profile_and_health(self):
        account = zc.Account(email="u@example.test", password="pw")
        client = self.make_client(account)
        calls = []

        def fake_eapi(method, origin, path, **kwargs):
            calls.append((method, path, kwargs))
            if path == "/eapi/user/login":
                return {"user": {"id": 1001, "remix_userkey": "key"}}
            if path == "/eapi/user/profile":
                return {"user": {
                    "downloads_today": 2, "downloads_limit": 10,
                    "email": "u@example.test", "isPremium": False, "id": 1001,
                }}
            raise AssertionError(path)

        client._eapi_json = fake_eapi
        profile = client.profile()
        self.assertTrue(client.account.ready())
        self.assertEqual(profile["quota_today"], 2)
        self.assertEqual(profile["remaining"], 8)
        self.assertEqual(profile["email"], "u@example.test")

        client._request = lambda *a, **k: FakeResp(payload={"success": 1})
        health = client.health()
        self.assertTrue(health["eapi"])
        self.assertEqual(health["final_origin"], "https://origin.test")
        client._request = lambda *a, **k: FakeResp(status=500, payload={})
        self.assertFalse(client.health()["eapi"])

    def test_account_from_env_and_cookie_dict(self):
        account = zc.Account.from_env({
            "ZLIBRARY_COOKIES": "remix_userid=1; remix_userkey=k; bsrv=b; c_token=x",
            "ZLIBRARY_EMAIL": "u@example.test",
        })
        self.assertTrue(account.ready())
        self.assertEqual(account.email, "u@example.test")
        cookies = account.cookie_dict()
        self.assertEqual(cookies["remix_userid"], "1")
        self.assertEqual(cookies["remix_userkey"], "k")
        self.assertEqual(cookies["bsrv"], "b")
        self.assertNotIn("c_token", cookies)
        self.assertIsNone(zc.Account.from_env({}))

    def test_upload_create_save_cover_confirm_discard(self):
        account = zc.Account(remix_userid="1001", remix_userkey="key")
        client = self.make_client(account)
        calls = []

        def fake_papi(method, origin, path, **kwargs):
            calls.append((method, path, kwargs))
            if path == "/papi/book-temporary/upload":
                return {"success": 1, "book": {
                    "id": 25189852, "title": "The Time Machine",
                    "author": "H. G. Wells", "extension": "epub",
                    "content_type": "book", "identifier": "9781",
                }}
            return {"success": 1}

        client._papi_json = fake_papi
        with tempfile.TemporaryDirectory() as tmp:
            book = os.path.join(tmp, "book.epub")
            with open(book, "wb") as handle:
                handle.write(b"PK\x03\x04epub")
            draft = client.upload_create(book)
            self.assertEqual(draft["id"], "25189852")
            self.assertEqual(draft["title"], "The Time Machine")
            call = calls[0]
            self.assertEqual((call[0], call[1]),
                             ("POST", "/papi/book-temporary/upload"))
            self.assertEqual(call[2]["files"]["file"][0], "book.epub")
            self.assertEqual(call[2]["files"]["file"][1], b"PK\x03\x04epub")

            bad = os.path.join(tmp, "book.exe")
            with open(bad, "wb") as handle:
                handle.write(b"x")
            with self.assertRaises(zc.ZlibError) as ctx:
                client.upload_create(bad)
            self.assertEqual(ctx.exception.code, "params.invalid")

            cover = os.path.join(tmp, "cover.png")
            with open(cover, "wb") as handle:
                handle.write(b"PNG")
            client.fetch_drafts = lambda: [{
                "id": "25189852", "title": "Old", "author": "A",
                "publisher": "", "series": "", "volume": "", "edition": "",
                "year": "", "pages": "", "language": "", "description": "",
                "adult": False, "isbn": "", "categories": [],
            }]
            saved = client.upload_save("25189852", {"title": "New"})
            self.assertEqual(saved["title"], "New")
            save_call = [c for c in calls if c[1] == "/papi/book-temporary/25189852"][0]
            self.assertEqual(save_call[2]["data"]["title"], "New")
            self.assertEqual(save_call[2]["data"]["author"], "A")
            client.upload_cover("25189852", cover)
            cover_call = [c for c in calls if c[1].endswith("/cover")][0]
            self.assertEqual(cover_call[2]["files"]["cover"][0], "cover.png")
            self.assertEqual(client.upload_confirm("25189852")["status"],
                             "submitted")
            confirm_call = [c for c in calls if c[1].endswith("/confirm")][0]
            self.assertEqual(confirm_call[2]["data"], {"content_type": "book"})
            self.assertTrue(client.upload_discard("25189852")["discarded"])
            delete_call = [c for c in calls if c[0] == "DELETE"][0]
            self.assertEqual(delete_call[1], "/papi/book-temporary/25189852")
            with self.assertRaises(zc.ZlibError) as ctx:
                client.upload_cover("25189852", book)
            self.assertEqual(ctx.exception.code, "params.invalid")

    def test_upload_requires_login_and_save_requires_title_author(self):
        client = self.make_client(None)
        with self.assertRaises(zc.ZlibError) as ctx:
            client.fetch_drafts()
        self.assertEqual(ctx.exception.code, "accounts.missing")
        account = zc.Account(remix_userid="1001", remix_userkey="key")
        client = self.make_client(account)
        client._upload_page = lambda *a, **k: "<script>window.bookList={}</script>"
        self.assertEqual(client.fetch_drafts(), [])
        with self.assertRaises(zc.ZlibError) as ctx:
            client.upload_save("42", {"title": "T"})
        self.assertEqual(ctx.exception.code, "upload.invalid")

    def test_download_token_writes_file_and_checks_overwrite(self):
        client = self.make_client(None)
        token = zc._encode_book_token({"id": "1", "hash": "abc", "title": "T"})
        response = FakeResp(
            headers={"Content-Type": "application/epub+zip",
                     "Content-Length": "4"},
            body=b"PK\x03\x04", url="https://cdn.test/book.epub")
        client._prepare_download = lambda *a, **k: {
            "url": "https://cdn.test/book.epub", "response": response}
        with tempfile.TemporaryDirectory() as tmp:
            dest = os.path.join(tmp, "sub", "out.epub")
            result = client.download_token(token, dest)
            self.assertEqual(result["size"], 4)
            self.assertEqual(result["title"], "T")
            self.assertEqual(open(dest, "rb").read(), b"PK\x03\x04")
            with self.assertRaises(zc.ZlibError) as ctx:
                client.download_token(token, dest)
            self.assertEqual(ctx.exception.code, "output.exists")


class CliTest(unittest.TestCase):
    def test_read_commands(self):
        for command, call_name in (("health", "health"),
                                   ("profile", "profile"),
                                   ("uploads", "uploads"),
                                   ("uploaded", "uploaded")):
            client = FakeClient()
            code, payload, _raw = run_main([command], client=client)
            self.assertEqual(code, 0, command)
            self.assertEqual(payload["err"], "ok")
            self.assertEqual(client.calls[0][0], call_name)

    def test_search_builds_filters_and_validates_bounds(self):
        client = FakeClient()
        code, _payload, _raw = run_main([
            "search", "-q", "三体", "--page", "2", "--limit", "10",
            "--language", "zh", "--extension", "EPUB",
            "--year-from", "2000", "--year-to", "2024",
            "--order", "newest", "--exact",
        ], client=client)
        self.assertEqual(code, 0)
        self.assertEqual(client.calls[0], ("search", "三体", 2, 10, {
            "languages": ["zh"], "extensions": ["epub"],
            "year_from": 2000, "year_to": 2024,
            "order": "newest", "exact": True,
        }))
        client = FakeClient()
        code, payload, _raw = run_main(
            ["search", "-q", "x", "--page", "0"], client=client)
        self.assertEqual(code, 2)
        self.assertEqual(payload["err"], "params.invalid")
        self.assertEqual(client.calls, [])

    def test_download_command_checks_overwrite(self):
        client = FakeClient()
        with tempfile.TemporaryDirectory() as tmp:
            output = os.path.join(tmp, "book.epub")
            code, _payload, _raw = run_main([
                "download", "--book-token", "tok", "--output", output,
                "--max-mb", "10",
            ], client=client)
            self.assertEqual(code, 0)
            call = client.calls[0]
            self.assertEqual(call[0], "download")
            self.assertEqual(call[1], "tok")
            self.assertEqual(call[2], os.path.abspath(output))
            self.assertEqual(call[3]["max_bytes"], 10 * 1024 * 1024)
            with open(output, "wb") as handle:
                handle.write(b"x")
            client = FakeClient()
            code, payload, _raw = run_main([
                "download", "--book-token", "tok", "--output", output,
            ], client=client)
            self.assertEqual(code, 1)
            self.assertEqual(payload["err"], "output.exists")
            self.assertEqual(client.calls, [])
            code, _payload, _raw = run_main([
                "download", "--book-token", "tok", "--output", output,
                "--overwrite",
            ], client=client)
            self.assertEqual(code, 0)
            self.assertEqual(len(client.calls), 1)
        code, payload, _raw = run_main(["download", "--book-token", "tok"],
                                       client=FakeClient())
        self.assertEqual(code, 2)
        self.assertEqual(payload["err"], "params.invalid")

    def test_upload_commands_and_confirm_flag(self):
        with tempfile.TemporaryDirectory() as tmp:
            book = os.path.join(tmp, "book.epub")
            cover = os.path.join(tmp, "cover.png")
            for path, body in ((book, b"PK"), (cover, b"PNG")):
                with open(path, "wb") as handle:
                    handle.write(body)
            client = FakeClient()
            code, _payload, _raw = run_main(
                ["upload", "--file", book], client=client)
            self.assertEqual(code, 0)
            self.assertEqual(client.calls[0], ("upload", book))
            code, _payload, _raw = run_main([
                "upload-save", "--id", "42", "--title", "T", "--author", "A",
                "--adult",
            ], client=client)
            self.assertEqual(code, 0)
            self.assertEqual(client.calls[1], (
                "upload-save", "42",
                {"title": "T", "author": "A", "adult": True}))
            code, _payload, _raw = run_main([
                "upload-cover", "--id", "42", "--file", cover,
            ], client=client)
            self.assertEqual(code, 0)
            self.assertEqual(client.calls[2], ("upload-cover", "42", cover))
            code, payload, _raw = run_main(
                ["upload-confirm", "--id", "42"], client=client)
            self.assertEqual(code, 2)
            self.assertEqual(payload["err"], "params.invalid")
            self.assertEqual(len(client.calls), 3)
            code, _payload, _raw = run_main([
                "upload-confirm", "--id", "42", "--confirm-publish",
            ], client=client)
            self.assertEqual(code, 0)
            self.assertEqual(client.calls[3], ("upload-confirm", "42", "book"))
            code, _payload, _raw = run_main(
                ["upload-discard", "--id", "42"], client=client)
            self.assertEqual(code, 0)
            self.assertEqual(client.calls[4], ("upload-discard", "42"))

    def test_errors_parser_and_env(self):
        client = FakeClient()
        client.error = zc.ZlibError("upload.rejected", "duplicate")
        code, payload, _raw = run_main(["uploads"], client=client)
        self.assertEqual(code, 1)
        self.assertEqual(payload["err"], "upload.rejected")
        self.assertEqual(payload["msg"], "duplicate")

        code, payload, _raw = run_main(["search"], client=FakeClient())
        self.assertEqual(code, 2)
        self.assertEqual(payload["err"], "params.invalid")
        code, payload, _raw = run_main(
            ["--timeout", "999", "health"], client=FakeClient())
        self.assertEqual(code, 2)
        self.assertEqual(payload["err"], "params.invalid")
        code, payload, _raw = run_main(
            ["upload-save", "--id", "42"], client=FakeClient())
        self.assertEqual(code, 2)
        self.assertEqual(payload["err"], "params.invalid")

        env = {
            "ZLIBRARY_EMAIL": "u@example.test",
            "ZLIBRARY_PASSWORD": "pw",
            "ZLIBRARY_REMIX_USERID": "1",
            "ZLIBRARY_REMIX_USERKEY": "k",
        }
        client_obj = api.build_client(env, timeout=12)
        self.assertEqual(client_obj.timeout, 12)
        self.assertEqual(client_obj.account.email, "u@example.test")
        self.assertTrue(client_obj.account.ready())


class SkillMetaTest(unittest.TestCase):
    def test_manifest_and_frontmatter_match(self):
        root = os.path.dirname(TESTS_DIR)
        manifest = json.load(open(os.path.join(root, "manifest.json"),
                                  encoding="utf-8"))
        skill = open(os.path.join(root, "SKILL.md"), encoding="utf-8").read()
        match = re.search(r"^---\n(.*?)\n---", skill, re.S)
        self.assertIsNotNone(match)
        self.assertRegex(match.group(1), r"(?m)^name:\s*zlibrary\s*$")
        self.assertEqual(manifest["skill_id"], "zlibrary")
        self.assertEqual(manifest["version"], "1.0.0")
        self.assertLessEqual(len(skill.splitlines()), 500)
        self.assertIn("ZLIBRARY_EMAIL", skill)
        self.assertIn("upload-confirm", skill)


if __name__ == "__main__":
    unittest.main(verbosity=2)
