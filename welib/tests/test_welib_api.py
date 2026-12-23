# -*- coding: utf-8 -*-
import contextlib
import io
import json
import os
import sys
import unittest

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
SKILL_ROOT = os.path.dirname(TESTS_DIR)
sys.path.insert(0, os.path.join(SKILL_ROOT, "scripts"))

import welib_api as api
import welib_client as wc


class FakeClient:
    def __init__(self):
        self.calls = []

    def health(self):
        self.calls.append(("health",))
        return {"challenge": None}

    def login(self):
        self.calls.append(("login",))
        return {"authenticated": True}

    def profile(self):
        self.calls.append(("profile",))
        return {"authenticated": True}

    def search(self, **kwargs):
        self.calls.append(("search", kwargs))
        return {"books": [], "page": kwargs["page"]}

    def download_token(self, token, output, **kwargs):
        self.calls.append(("download", token, output, kwargs))
        return {"path": output, "size": 1}


def run_main(argv, client=None, env=None):
    stdout = io.StringIO()
    code = 0
    with contextlib.redirect_stdout(stdout):
        try:
            api.main(argv, client=client, env=env or {})
        except SystemExit as exc:
            code = exc.code if isinstance(exc.code, int) else 1
    return code, json.loads(stdout.getvalue())


class ApiTest(unittest.TestCase):
    def test_md5_search_normalizes_and_dispatches(self):
        client = FakeClient()
        md5 = "982EF6C76D15F9136625322FF98E40E6"
        code, payload = run_main(["search", "--md5", md5, "--page", "2"], client)
        self.assertEqual(code, 0)
        self.assertEqual(payload["err"], "ok")
        call = client.calls[-1]
        self.assertEqual(call[0], "search")
        self.assertEqual(call[1]["md5"], md5.lower())
        self.assertEqual(call[1]["page"], 2)

    def test_invalid_md5_is_rejected(self):
        code, payload = run_main(
            ["search", "--md5", "not-an-md5"], FakeClient())
        self.assertEqual(code, 2)
        self.assertEqual(payload["err"], "params.invalid")

    def test_download_requires_overwrite_for_existing_file(self):
        client = FakeClient()
        with __import__("tempfile").NamedTemporaryFile() as existing:
            code, payload = run_main(
                ["download", "--book-token", "abc", "--output", existing.name],
                client)
        self.assertEqual(code, 1)
        self.assertEqual(payload["err"], "output.exists")

    def test_account_from_cookies(self):
        account = wc.Account.from_env({
            "WELIB_COOKIES": '{"session":"abc","remember":"yes"}'
        })
        self.assertTrue(account.has_login())
        self.assertEqual(account.cookies["session"], "abc")

    def test_account_from_email_password_environment(self):
        account = wc.Account.from_env({
            "WELIB_EMAIL": "reader@example.test",
            "WELIB_PASSWORD": " password with spaces ",
        })
        self.assertTrue(account.has_login())
        self.assertEqual(account.email, "reader@example.test")
        self.assertEqual(account.password, " password with spaces ")


if __name__ == "__main__":
    unittest.main()
