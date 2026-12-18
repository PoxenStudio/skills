# -*- coding: utf-8 -*-
"""zlibrary skill 离线测试：参数构造、输出信封、退出码、文件上传读取与登录重试。"""

import contextlib
import io
import json
import os
import re
import sys
import tempfile
import unittest
from unittest import mock

import requests

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
SKILL_ROOT = os.path.dirname(TESTS_DIR)
sys.path.insert(0, os.path.join(SKILL_ROOT, "scripts"))

import zlibrary_api as api  # noqa: E402


class FakeClient(object):
    def __init__(self, responses=None):
        self.calls = []
        self.sign_in_calls = 0
        self.responses = list(responses or [])

    def sign_in(self):
        self.sign_in_calls += 1

    def call(self, method, path, **kwargs):
        files = kwargs.get("files")
        if files:
            recorded = {}
            for key, value in files.items():
                name, handle = value[0], value[1]
                data = handle.read() if hasattr(handle, "read") else handle
                recorded[key] = (name, data)
            kwargs = dict(kwargs, files=recorded)
        self.calls.append((method, path, kwargs))
        if self.responses:
            return self.responses.pop(0)
        return {"err": "ok", "data": {"ok": True}}


class FakeResponse(object):
    def __init__(self, payload, status_code=200, cookies=None):
        self._payload = payload
        self.status_code = status_code
        self.cookies = cookies if cookies is not None else FakeCookies()

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError("HTTP %d" % self.status_code)


class FakeCookies(object):
    def __init__(self):
        self.values = {"user_id": "1", "lt": "tok"}

    def get_dict(self):
        return dict(self.values)


def run_main(argv, client=None, env=None):
    out = io.StringIO()
    code = 0
    with contextlib.redirect_stdout(out):
        try:
            api.main(argv, client=client, env=env)
        except SystemExit as exc:
            code = exc.code if isinstance(exc.code, int) else 1
    text = out.getvalue()
    return code, json.loads(text), text


class HostValidationTest(unittest.TestCase):
    def test_local_http_allowed_and_public_http_rejected(self):
        env = {"MYBOOKS_ALLOW_INSECURE_HTTP": ""}
        with mock.patch.dict(os.environ, env, clear=False):
            self.assertEqual(api.validate_host("http://127.0.0.1:8082/"),
                             "http://127.0.0.1:8082")
            self.assertEqual(api.validate_host("http://192.168.1.2:8082"),
                             "http://192.168.1.2:8082")
            with self.assertRaises(api.CliError) as ctx:
                api.validate_host("http://example.com:8082")
            self.assertEqual(ctx.exception.code, "params.invalid")
            self.assertEqual(api.validate_host("https://example.com/base/"),
                             "https://example.com/base")
            with self.assertRaises(api.CliError):
                api.validate_host("http://user:pass@127.0.0.1:8082")
            with self.assertRaises(api.CliError):
                api.validate_host("ftp://127.0.0.1")
        with mock.patch.dict(os.environ, {"MYBOOKS_ALLOW_INSECURE_HTTP": "true"},
                             clear=False):
            self.assertEqual(api.validate_host("http://example.com:8082"),
                             "http://example.com:8082")


class CommandTest(unittest.TestCase):
    def test_read_commands_and_health(self):
        for command, path in (
                ("config", "/config"),
                ("health", "/health"),
                ("accounts", "/accounts"),
                ("progress", "/progress"),
                ("uploads", "/upload")):
            client = FakeClient()
            code, payload, raw = run_main([command], client=client)
            self.assertEqual(code, 0, command)
            self.assertEqual(payload["err"], "ok")
            self.assertEqual(client.sign_in_calls, 1)
            self.assertEqual(client.calls[0][0], "GET")
            self.assertEqual(client.calls[0][1], path)

    def test_search_posts_filters_and_validates_bounds(self):
        client = FakeClient()
        code, payload, _raw = run_main([
            "search", "-q", "三体", "--page", "2",
            "--language", "zh", "--language", "en",
            "--extension", "EPUB", "--extension", "pdf",
            "--year-from", "2000", "--year-to", "2024",
            "--order", "newest", "--exact",
        ], client=client)
        self.assertEqual(code, 0)
        method, path, kwargs = client.calls[0]
        self.assertEqual((method, path), ("POST", "/search"))
        self.assertEqual(kwargs["json_body"], {
            "q": "三体", "page": 2,
            "languages": ["zh", "en"],
            "extensions": ["epub", "pdf"],
            "year_from": 2000, "year_to": 2024,
            "order": "newest", "exact": True,
        })
        client = FakeClient()
        code, payload, _raw = run_main(
            ["search", "-q", "x", "--page", "0"], client=client)
        self.assertEqual(code, 2)
        self.assertEqual(payload["err"], "params.invalid")
        self.assertEqual(client.calls, [])
        code, payload, _raw = run_main(
            ["search", "-q", "x", "--year-from", "3000"], client=FakeClient())
        self.assertEqual(code, 2)
        self.assertEqual(payload["err"], "params.invalid")

    def test_download_progress_cancel_paths(self):
        client = FakeClient()
        code, _payload, _raw = run_main([
            "download", "--book-token", "abc123", "--account-id", "acc_1",
        ], client=client)
        self.assertEqual(code, 0)
        self.assertEqual(client.calls[0][:2], ("POST", "/download"))
        self.assertEqual(client.calls[0][2]["json_body"], {
            "book_token": "abc123", "account_id": "acc_1",
        })
        client = FakeClient()
        code, _payload, _raw = run_main(
            ["cancel", "--job-id", "job1"], client=client)
        self.assertEqual(code, 0)
        self.assertEqual(client.calls[0][:2], ("POST", "/cancel"))
        self.assertEqual(client.calls[0][2]["json_body"], {"job_id": "job1"})

    def test_upload_reads_explicit_file_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "book.epub")
            with open(path, "wb") as handle:
                handle.write(b"PK\x03\x04epub")
            client = FakeClient(responses=[{
                "err": "ok",
                "data": {"token": "tok123", "draft": {"title": "T"}},
                "msg": "草稿已创建（尚未发布）",
            }])
            code, payload, _raw = run_main(
                ["upload", "--file", path], client=client)
            self.assertEqual(code, 0)
            self.assertEqual(payload["err"], "ok")
            self.assertEqual(payload["data"]["token"], "tok123")
            method, route, kwargs = client.calls[0]
            self.assertEqual((method, route), ("POST", "/upload"))
            self.assertEqual(kwargs["files"]["file"],
                             ("book.epub", b"PK\x03\x04epub"))
            self.assertIsNone(kwargs["data"])
            self.assertEqual(kwargs["timeout"], 300)

            client = FakeClient()
            code, payload, _raw = run_main([
                "upload", "--file", path, "--account-id", "acc_9",
            ], client=client)
            self.assertEqual(code, 0)
            self.assertEqual(client.calls[0][2]["data"], {"account_id": "acc_9"})

            bad = os.path.join(tmp, "book.exe")
            with open(bad, "wb") as handle:
                handle.write(b"x")
            client = FakeClient()
            code, payload, _raw = run_main(
                ["upload", "--file", bad], client=client)
            self.assertEqual(code, 2)
            self.assertEqual(payload["err"], "params.invalid")
            self.assertEqual(client.calls, [])
            code, payload, _raw = run_main(
                ["upload", "--file", os.path.join(tmp, "missing.epub")],
                client=FakeClient())
            self.assertEqual(code, 2)
            self.assertEqual(payload["err"], "params.invalid")

    def test_upload_save_cover_discard_and_confirm_flags(self):
        client = FakeClient()
        code, _payload, _raw = run_main([
            "upload-save", "--token", "tok1", "--title", "T",
            "--author", "A", "--categories", "Fiction, Sci-Fi",
            "--isbn", "9781, 9782", "--adult",
        ], client=client)
        self.assertEqual(code, 0)
        method, route, kwargs = client.calls[0]
        self.assertEqual((method, route), ("POST", "/upload"))
        self.assertEqual(kwargs["json_body"], {
            "action": "save", "token": "tok1",
            "title": "T", "author": "A",
            "categories": "Fiction, Sci-Fi", "isbn": "9781, 9782",
            "adult": True,
        })

        with tempfile.TemporaryDirectory() as tmp:
            cover = os.path.join(tmp, "cover.png")
            with open(cover, "wb") as handle:
                handle.write(b"PNG")
            client = FakeClient()
            code, _payload, _raw = run_main([
                "upload-cover", "--token", "tok1", "--file", cover,
            ], client=client)
            self.assertEqual(code, 0)
            method, route, kwargs = client.calls[0]
            self.assertEqual((method, route), ("POST", "/upload"))
            self.assertEqual(kwargs["data"], {"action": "cover", "token": "tok1"})
            self.assertEqual(kwargs["files"]["cover"], ("cover.png", b"PNG"))
            self.assertEqual(kwargs["timeout"], 120)

        client = FakeClient()
        code, _payload, _raw = run_main([
            "upload-discard", "--token", "tok1",
        ], client=client)
        self.assertEqual(code, 0)
        self.assertEqual(client.calls[0][2]["json_body"], {
            "action": "discard", "token": "tok1",
        })

        client = FakeClient()
        for argv in (
                ["upload-confirm", "--token", "tok1"],
                ["upload-confirm", "--token", "tok1", "--confirm-publish"],
                ["upload-confirm", "--token", "tok1", "--rights-confirmed"]):
            code, payload, _raw = run_main(argv, client=client)
            self.assertEqual(code, 2)
            self.assertEqual(payload["err"], "params.invalid")
        self.assertEqual(client.calls, [])
        client = FakeClient(responses=[{
            "err": "ok",
            "data": {"token": "tok1", "status": "submitted", "href": "/book/x"},
        }])
        code, payload, _raw = run_main([
            "upload-confirm", "--token", "tok1",
            "--confirm-publish", "--rights-confirmed",
        ], client=client)
        self.assertEqual(code, 0)
        self.assertEqual(payload["data"]["status"], "submitted")
        self.assertEqual(client.calls[0][2]["json_body"], {
            "action": "confirm", "token": "tok1",
            "confirm": True, "rights_confirmed": True,
        })

    def test_backend_errors_and_missing_env(self):
        code, payload, _raw = run_main(
            ["upload", "--file", "x"], client=FakeClient())
        self.assertEqual(code, 2)
        self.assertEqual(payload["err"], "params.invalid")

        client = FakeClient(responses=[{
            "err": "upload.rejected", "msg": "duplicate sha256",
        }])
        code, payload, _raw = run_main(["uploads"], client=client)
        self.assertEqual(code, 1)
        self.assertEqual(payload["err"], "upload.rejected")
        self.assertEqual(payload["msg"], "duplicate sha256")

        client = FakeClient(responses=[{
            "err": "params.missing", "msg": "未选择文件",
        }])
        code, payload, _raw = run_main(["uploads"], client=client)
        self.assertEqual(code, 2)
        self.assertEqual(payload["err"], "params.missing")

        code, payload, _raw = run_main(["config"], env={})
        self.assertEqual(code, 2)
        self.assertEqual(payload["err"], "params.invalid")
        self.assertIn("MYBOOKS_HOST", payload["msg"])

    def test_invalid_args_emit_json(self):
        code, payload, raw = run_main(["search"], client=FakeClient())
        self.assertEqual(code, 2)
        self.assertEqual(payload["err"], "params.invalid")
        self.assertTrue(raw.strip().startswith("{"))


class MyBooksClientTest(unittest.TestCase):
    def test_sign_in_form_and_auto_relogin_on_need_login(self):
        calls = []

        def fake_post(url, **kwargs):
            calls.append(("post", url, kwargs))
            return FakeResponse({"err": "ok"}, cookies=FakeCookies())

        responses = [
            {"err": "user.need_login"},
            {"err": "ok", "data": {"books": []}},
        ]

        def fake_request(method, url, **kwargs):
            calls.append(("request", method, url, kwargs))
            return FakeResponse(responses.pop(0))

        with mock.patch.object(api.requests, "post", fake_post), \
                mock.patch.object(api.requests, "request", fake_request):
            client = api.MyBooksClient(
                "http://127.0.0.1:8082", "admin", "pw", verify_ssl=False)
            client.sign_in()
            result = client.call("POST", "/search", json_body={"q": "x"})
        self.assertEqual(result["err"], "ok")
        self.assertEqual(calls[0][1], "http://127.0.0.1:8082/api/user/sign_in")
        self.assertEqual(calls[0][2]["data"],
                         {"username": "admin", "password": "pw"})
        self.assertFalse(calls[0][2]["allow_redirects"])
        self.assertFalse(calls[0][2]["verify"])
        self.assertEqual(calls[1][2],
                         "http://127.0.0.1:8082/api/toolbox/tool/zlibrary/search")
        self.assertEqual(calls[1][3]["cookies"],
                         {"user_id": "1", "lt": "tok"})
        self.assertEqual(calls[1][3]["json"], {"q": "x"})
        # 第二次 sign_in + 重试 search
        self.assertEqual(calls[2][1], "http://127.0.0.1:8082/api/user/sign_in")
        self.assertEqual(calls[3][2],
                         "http://127.0.0.1:8082/api/toolbox/tool/zlibrary/search")

    def test_sign_in_failure_and_request_error_codes(self):
        def bad_post(url, **kwargs):
            return FakeResponse({"err": "params.invalid",
                                 "msg": "bad password"})

        with mock.patch.object(api.requests, "post", bad_post):
            client = api.MyBooksClient("http://127.0.0.1:8082", "u", "p")
            with self.assertRaises(api.CliError) as ctx:
                client.sign_in()
        self.assertEqual(ctx.exception.code, "httprequest.mybooks.login_failed")

        def boom(*args, **kwargs):
            raise requests.ConnectionError("refused")

        with mock.patch.object(api.requests, "request", boom):
            with self.assertRaises(api.CliError) as ctx:
                client.call("GET", "/config")
        self.assertEqual(ctx.exception.code, "httprequest.mybooks.failed")


class SkillMetaTest(unittest.TestCase):
    def test_manifest_and_frontmatter_match(self):
        root = os.path.dirname(TESTS_DIR)
        manifest = json.load(open(os.path.join(root, "manifest.json"),
                                  encoding="utf-8"))
        skill = open(os.path.join(root, "SKILL.md"), encoding="utf-8").read()
        match = re.search(r"^---\n(.*?)\n---", skill, re.S)
        self.assertIsNotNone(match)
        front = match.group(1)
        self.assertRegex(front, r"(?m)^name:\s*zlibrary\s*$")
        self.assertEqual(manifest["skill_id"], "zlibrary")
        self.assertEqual(manifest["version"], "1.0.0")
        self.assertLessEqual(len(skill.splitlines()), 500)
        self.assertIn("upload-confirm", skill)


if __name__ == "__main__":
    unittest.main(verbosity=2)
