import base64
import hashlib
import json
import os
import struct
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

TEST_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(TEST_DIR.parent / "scripts"))

import ctfiles_api as api


class FakeResponse:
    def __init__(self, body=b"payload", status_code=200, headers=None):
        self.status_code = status_code
        self.headers = headers or {}
        self.body = body
        self.url = "https://download.ctfile.com/signed"

    def iter_content(self, chunk_size):
        yield self.body

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class ParseShareUrlTests(unittest.TestCase):
    def test_reads_pwd_and_normalizes_to_p(self):
        result = api.parse_share_url(
            "https://url89.ctfile.com/f/abc-123?pwd=8866&from=share"
        )
        self.assertEqual(result["resource_id"], "abc-123")
        self.assertEqual(result["passcode"], "8866")
        self.assertEqual(
            result["normalized_url"],
            "https://url89.ctfile.com/f/abc-123?p=8866&from=share",
        )

    def test_rejects_non_ctfile_and_non_share_urls(self):
        for url in (
            "https://example.com/f/abc?p=1234",
            "http://url89.ctfile.com/f/abc?p=1234",
            "https://url89.ctfile.com/d/abc?p=1234",
            "https://url89.ctfile.com:invalid/f/abc?p=1234",
        ):
            with self.subTest(url=url), self.assertRaises(api.CtFilesError):
                api.parse_share_url(url)


class AltchaTests(unittest.TestCase):
    def test_solves_supported_sha256_challenge_and_returns_token(self):
        salt = bytes.fromhex("00" * 16)
        nonce = bytes.fromhex("11" * 16)
        counter = 7
        derived = hashlib.pbkdf2_hmac(
            "sha256", nonce + struct.pack(">I", counter), salt, 10, 32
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
        payload = json.loads(base64.b64decode(api.solve_altcha(challenge)))
        self.assertEqual(payload["solution"]["counter"], counter)
        self.assertEqual(payload["solution"]["derivedKey"], derived)

    def test_rejects_unsupported_challenge(self):
        with self.assertRaises(api.CtFilesError) as ctx:
            api.solve_altcha({"parameters": {"algorithm": "UNKNOWN"}})
        self.assertEqual(ctx.exception.code, "ctfiles.blocked")


class DownloadTests(unittest.TestCase):
    def test_streams_to_atomic_output_and_refuses_existing_file(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            output = Path(temp_dir) / "download.zip"
            info = {
                "direct_url": "https://download.ctfile.com/signed",
                "file_name": "download.zip",
                "file_size_bytes": 7,
            }
            with mock.patch.object(
                api.requests, "get", return_value=FakeResponse(body=b"payload")
            ):
                result = api.write_download(
                    info, output, timeout=10, max_bytes=1024, overwrite=False
                )
            self.assertEqual(output.read_bytes(), b"payload")
            self.assertEqual(result["size"], 7)
            with self.assertRaises(api.CtFilesError) as ctx:
                api.write_download(
                    info, output, timeout=10, max_bytes=1024, overwrite=False
                )
            self.assertEqual(ctx.exception.code, "output.exists")

    def test_cleans_partial_output_after_size_limit(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            output = Path(temp_dir) / "download.zip"
            info = {
                "direct_url": "https://download.ctfile.com/signed",
                "file_name": "download.zip",
                "file_size_bytes": None,
            }
            with mock.patch.object(
                api.requests, "get", return_value=FakeResponse(body=b"too large")
            ):
                with self.assertRaises(api.CtFilesError):
                    api.write_download(
                        info, output, timeout=10, max_bytes=2, overwrite=False
                    )
            self.assertFalse(output.exists())
            self.assertEqual(os.listdir(temp_dir), [])


if __name__ == "__main__":
    unittest.main()
