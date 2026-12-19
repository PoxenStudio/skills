import base64
import hashlib
import importlib.util
import json
import struct
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "dushupai_api.py"
spec = importlib.util.spec_from_file_location("dushupai_api", SCRIPT)
dushupai_api = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dushupai_api)

SEARCH_HTML = """
<div class="title">搜索词“扎根”的结果：<span>共447个</span></div>
<ul class="portfolio-book">
  <li class="portfolio-item">
    <div class="portfolio-thumb">
      <a href="/book-content-48133.html" title="扎根">
        <img data-original="https://img.example/cover.jpg" src="data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7"/>
      </a>
    </div>
    <div class="portfolio-title"><a href="/book-content-48133.html" title="扎根"><em>扎</em><em>根</em></a></div>
    <div class="portfolio-author">[法] 西蒙娜·薇依</div>
    <div class="portfolio-line"><div>2024-07-19</div></div>
  </li>
</ul>
"""

DOWNLOAD_HTML = """
<h1>扎根</h1>
<div class="download_blcok">
  <div class="list">
    <div class="box">
      <div class="info">
        <div class="source">
          <div class="source-title">诚通网盘下载</div>
          <div class="source-info">提取码：8866<a data-clipboard-text="8866" href="javascript:;">复制</a></div>
        </div>
        <div class="button"><a href="https://url89.ctfile.com/f/31084289-8644652349-2be793?pwd=8866">立即下载</a></div>
      </div>
    </div>
    <div class="box">
      <div class="info">
        <div class="source">
          <div class="source-title">迅雷网盘下载</div>
          <div class="source-info">提取码：2wvq</div>
        </div>
        <div class="button"><a href="https://pan.xunlei.com/s/abc?pwd=2wvq#">立即下载</a></div>
      </div>
    </div>
  </div>
</div>
"""


class DushupaiOfflineTest(unittest.TestCase):
    def test_parse_search_page(self):
        books, total = dushupai_api.parse_search_page(SEARCH_HTML)
        self.assertEqual(total, 447)
        self.assertEqual(len(books), 1)
        book = books[0]
        self.assertEqual(book["book_id"], "48133")
        self.assertEqual(book["title"], "扎根")
        self.assertEqual(book["author"], "[法] 西蒙娜·薇依")
        self.assertEqual(book["pubdate"], "2024-07-19")
        self.assertEqual(book["cover_url"], "https://img.example/cover.jpg")
        self.assertEqual(book["url"], "https://www.dushupai.com/book-content-48133.html")

    def test_parse_download_page(self):
        result = dushupai_api.parse_download_page(DOWNLOAD_HTML, "68424")
        self.assertEqual(result["title"], "扎根")
        self.assertEqual(len(result["links"]), 2)
        ctfile = result["links"][0]
        self.assertEqual(ctfile["provider"], "ctfile")
        self.assertEqual(ctfile["passcode"], "8866")
        self.assertEqual(ctfile["url"], "https://url89.ctfile.com/f/31084289-8644652349-2be793?pwd=8866")
        self.assertEqual(ctfile["ctfile_url"], "https://url89.ctfile.com/f/31084289-8644652349-2be793?p=8866")
        self.assertEqual(result["links"][1]["provider"], "xunlei")

    def test_parse_download_page_without_links(self):
        with self.assertRaises(dushupai_api.DushupaiError) as ctx:
            dushupai_api.parse_download_page("<h1>空</h1>", "1")
        self.assertEqual(ctx.exception.code, "dushupai.not_found")

    def test_parse_ctfile_share(self):
        info = dushupai_api.parse_ctfile_share(
            "https://url89.ctfile.com/f/31084289-8644652349-2be793?p=8866"
        )
        self.assertEqual(info["resource_id"], "31084289-8644652349-2be793")
        self.assertEqual(info["passcode"], "8866")
        self.assertEqual(info["origin"], "https://url89.ctfile.com")
        with self.assertRaises(dushupai_api.DushupaiError) as ctx:
            dushupai_api.parse_ctfile_share("https://pan.xunlei.com/s/abc")
        self.assertEqual(ctx.exception.code, "dushupai.ctfile.unsupported")

    def test_normalize_ctfile_url(self):
        url = dushupai_api.normalize_ctfile_url(
            "https://url89.ctfile.com/f/31084289-8644652349-2be793?pwd=8866"
        )
        self.assertEqual(url, "https://url89.ctfile.com/f/31084289-8644652349-2be793?p=8866")

    def test_solve_altcha_and_token(self):
        salt = bytes.fromhex("00" * 16)
        nonce = bytes.fromhex("11" * 16)
        target = 7
        derived = hashlib.pbkdf2_hmac(
            "sha256", nonce + struct.pack(">I", target), salt, 10, 32
        ).hex()
        challenge = {
            "parameters": {
                "algorithm": "PBKDF2/SHA-256",
                "cost": 10,
                "keyLength": 32,
                "keyPrefix": derived[:16],
                "salt": salt.hex(),
                "nonce": nonce.hex(),
            },
            "signature": "sig",
        }
        counter, key, took_ms = dushupai_api.solve_altcha(challenge)
        self.assertEqual(counter, target)
        self.assertEqual(key, derived)
        self.assertGreaterEqual(took_ms, 0)

        token = dushupai_api.build_altcha_token(challenge, counter, key, took_ms)
        payload = json.loads(base64.b64decode(token))
        self.assertEqual(payload["challenge"]["signature"], "sig")
        self.assertEqual(payload["solution"]["counter"], target)
        self.assertEqual(payload["solution"]["derivedKey"], derived)


if __name__ == "__main__":
    unittest.main()
