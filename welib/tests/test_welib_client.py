# -*- coding: utf-8 -*-
import os
import sys
import unittest
from unittest import mock

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
SKILL_ROOT = os.path.dirname(TESTS_DIR)
sys.path.insert(0, os.path.join(SKILL_ROOT, "scripts"))

import welib_client as wc


class FakeResponse:
    def __init__(self, status=200, text="", url="", headers=None, body=b""):
        self.status_code = status
        self.text = text
        self.url = url
        self.headers = headers or {}
        self._body = body

    def iter_content(self, chunk_size):
        if self._body:
            yield self._body

    def close(self):
        pass


class ClientTest(unittest.TestCase):
    def make_client(self, account=None):
        client = wc.WelibClient(
            "https://welib.gl/", timeout=5,
            account=account or wc.Account(cookies={"session": "test"}))
        return client

    def test_normalize_md5(self):
        self.assertEqual(
            wc.normalize_md5("982EF6C76D15F9136625322FF98E40E6"),
            "982ef6c76d15f9136625322ff98e40e6")
        with self.assertRaises(wc.WelibError) as ctx:
            wc.normalize_md5("bad")
        self.assertEqual(ctx.exception.code, "params.invalid")

    def test_challenge_is_not_login_success(self):
        client = self.make_client(account=wc.Account())
        client.account = wc.Account(email="u@example.test", password="secret")
        client._get = mock.Mock(return_value=FakeResponse(
            text="<title>Verify you are human</title>",
            url="https://welib.gl/login"))
        with self.assertRaises(wc.WelibError) as ctx:
            client.login()
        self.assertEqual(ctx.exception.code, "accounts.captcha_required")

    def test_search_params_and_md5_fallback(self):
        client = self.make_client()
        params = client._search_params(
            md5="982ef6c76d15f9136625322ff98e40e6",
            languages=["en"], extensions=["epub"], page=2)
        self.assertEqual(params["q"], "md5:982ef6c76d15f9136625322ff98e40e6")
        self.assertEqual(params["lang"], ["en"])
        self.assertEqual(params["ext"], ["epub"])
        self.assertEqual(params["page"], 2)

    def test_parse_search_cards_and_deduplicate(self):
        client = self.make_client()
        html = """
        <div class="book-result">
          <z-bookcard id="1" md5="982ef6c76d15f9136625322ff98e40e6"
            href="/book/one.html" extension="epub" filesize="1 MB">
            <div slot="title">The Time Machine</div>
            <div slot="author">H. G. Wells</div>
          </z-bookcard>
        </div>
        <div class="book-result">
          <z-bookcard id="2" md5="982ef6c76d15f9136625322ff98e40e6"
            href="/book/duplicate.html" extension="epub">
            <div slot="title">Duplicate</div>
          </z-bookcard>
        </div>
        """
        books = client._parse_search_html(html, "https://welib.gl/")
        self.assertEqual(len(books), 1)
        self.assertEqual(books[0]["md5"], "982ef6c76d15f9136625322ff98e40e6")
        self.assertTrue(books[0]["book_token"])

    def test_download_rejects_private_url(self):
        client = self.make_client()
        with self.assertRaises(wc.WelibError) as ctx:
            client._prepare_download_url({
                "download": "http://127.0.0.1/book.epub",
                "detail": "",
            })
        self.assertEqual(ctx.exception.code, "download.no_link")

    def test_account_cookie_semicolon_format(self):
        account = wc.Account.from_env({
            "WELIB_COOKIES": "session=abc; remember=yes"
        })
        self.assertTrue(account.has_login())
        self.assertEqual(account.cookies["remember"], "yes")


if __name__ == "__main__":
    unittest.main()
