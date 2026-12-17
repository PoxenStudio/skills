import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

API = Path(__file__).resolve().parents[1] / "scripts" / "edge_tts_api.py"

FAKE_INIT = '''
import os

from . import exceptions
from .communicate import Communicate
from .submaker import SubMaker

VOICES = [
    {
        "Name": "Microsoft Server Speech Text to Speech Voice (en-US, AriaNeural)",
        "ShortName": "en-US-AriaNeural",
        "Gender": "Female",
        "Locale": "en-US",
        "LocaleName": "English (United States)",
        "FriendlyName": "Microsoft Aria Online (Natural) - English (United States)",
        "Status": "GA",
        "VoiceTag": {"ContentCategories": ["News"], "VoicePersonalities": ["Positive"]},
    },
    {
        "Name": "Microsoft Server Speech Text to Speech Voice (en-US, GuyNeural)",
        "ShortName": "en-US-GuyNeural",
        "Gender": "Male",
        "Locale": "en-US",
        "LocaleName": "English (United States)",
        "FriendlyName": "Microsoft Guy Online (Natural) - English (United States)",
        "Status": "GA",
        "VoiceTag": {"ContentCategories": ["News"], "VoicePersonalities": ["Passion"]},
    },
    {
        "Name": "Microsoft Server Speech Text to Speech Voice (zh-CN, XiaoxiaoNeural)",
        "ShortName": "zh-CN-XiaoxiaoNeural",
        "Gender": "Female",
        "Locale": "zh-CN",
        "LocaleName": "Chinese (Mandarin, Simplified)",
        "FriendlyName": "Microsoft Xiaoxiao Online (Natural) - Chinese (Mainland)",
        "Status": "GA",
        "VoiceTag": {"ContentCategories": ["News"], "VoicePersonalities": ["Warm"]},
    },
    {
        "Name": "Microsoft Server Speech Text to Speech Voice (zh-CN, YunyangNeural)",
        "ShortName": "zh-CN-YunyangNeural",
        "Gender": "Male",
        "Locale": "zh-CN",
        "LocaleName": "Chinese (Mandarin, Simplified)",
        "FriendlyName": "Microsoft Yunyang Online (Natural) - Chinese (Mainland)",
        "Status": "GA",
        "VoiceTag": {"ContentCategories": ["News"], "VoicePersonalities": ["Professional"]},
    },
    {
        "Name": "Microsoft Server Speech Text to Speech Voice (zh-HK, HiuMaanNeural)",
        "ShortName": "zh-HK-HiuMaanNeural",
        "Gender": "Female",
        "Locale": "zh-HK",
        "LocaleName": "Chinese (Hong Kong)",
        "FriendlyName": "Microsoft HiuMaan Online (Natural) - Chinese (Hong Kong)",
        "Status": "GA",
        "VoiceTag": {"ContentCategories": [], "VoicePersonalities": []},
    },
]


async def list_voices(*, connector=None, proxy=None):
    if os.environ.get("FAKE_EDGE_TTS_FAIL") == "list":
        raise exceptions.EdgeTTSException("voice list unavailable")
    return VOICES
'''

FAKE_EXCEPTIONS = '''
class EdgeTTSException(Exception):
    pass


class NoAudioReceived(EdgeTTSException):
    pass
'''

FAKE_COMMUNICATE = '''
import os

from . import exceptions


class Communicate:
    def __init__(self, text, voice="en-US-EmmaMultilingualNeural", *, rate="+0%",
                 volume="+0%", pitch="+0Hz", boundary="SentenceBoundary",
                 connector=None, proxy=None, connect_timeout=10, receive_timeout=60):
        self.text = text
        self.voice = voice
        self.rate = rate
        self.volume = volume
        self.pitch = pitch
        self.boundary = boundary
        self.proxy = proxy
        self.connect_timeout = connect_timeout
        self.receive_timeout = receive_timeout
        self.saved = []

    async def stream(self):
        mode = os.environ.get("FAKE_EDGE_TTS_FAIL")
        if mode == "stream":
            raise exceptions.EdgeTTSException("synthesis unavailable")
        if mode == "noaudio":
            return
        yield {"type": "audio", "data": b"ID3FAKEAUDIO"}
        yield {
            "type": self.boundary,
            "offset": 0,
            "duration": 10000000,
            "text": self.text,
        }

    async def save(self, audio_fname, metadata_fname=None):
        self.saved.append((audio_fname, metadata_fname))
'''

FAKE_SUBMAKER = '''
class SubMaker:
    def __init__(self):
        self.cues = []

    def feed(self, msg):
        self.cues.append(msg)

    def get_srt(self):
        return "1\\n00:00:00,000 --> 00:00:01,000\\nfake subtitle\\n"
'''


def write_fake_package(root):
    package = root / "edge_tts"
    package.mkdir(parents=True, exist_ok=True)
    (package / "__init__.py").write_text(FAKE_INIT, encoding="utf-8")
    (package / "exceptions.py").write_text(FAKE_EXCEPTIONS, encoding="utf-8")
    (package / "communicate.py").write_text(FAKE_COMMUNICATE, encoding="utf-8")
    (package / "submaker.py").write_text(FAKE_SUBMAKER, encoding="utf-8")
    return root


class EdgeTtsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.scripts = self.tmp / "scripts"
        self.scripts.mkdir(parents=True, exist_ok=True)
        self.api = self.scripts / "edge_tts_api.py"
        shutil.copy2(API, self.api)
        write_fake_package(self.scripts)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_cli(self, args, extra_env=None):
        env = dict(os.environ)
        env.pop("PYTHONPATH", None)
        env.pop("EDGE_TTS_PROXY", None)
        for key in ("FAKE_EDGE_TTS_FAIL",):
            env.pop(key, None)
        if extra_env:
            env.update(extra_env)
        proc = subprocess.run(
            [sys.executable, str(self.api), *args],
            capture_output=True,
            text=True,
            env=env,
            cwd=str(self.tmp),
        )
        payload = json.loads(proc.stdout)
        return proc, payload

    def test_languages(self):
        proc, payload = self.run_cli(["languages"])
        self.assertEqual(proc.returncode, 0, payload)
        self.assertEqual(proc.stderr, "")
        self.assertEqual(payload["err"], "ok")
        data = payload["data"]
        self.assertEqual(data["count"], 3)
        self.assertEqual(data["total_voices"], 5)
        self.assertEqual(
            [item["language"] for item in data["languages"]],
            ["en-US", "zh-CN", "zh-HK"],
        )
        en = data["languages"][0]
        self.assertEqual(en["locale_name"], "English (United States)")
        self.assertEqual(en["voices"], 2)
        self.assertEqual(en["female"], 1)
        self.assertEqual(en["male"], 1)
        zh_hk = data["languages"][2]
        self.assertEqual(zh_hk["voices"], 1)
        self.assertEqual(zh_hk["female"], 1)
        self.assertEqual(zh_hk["male"], 0)

    def test_voices_filters(self):
        proc, payload = self.run_cli(["voices"])
        self.assertEqual(proc.returncode, 0, payload)
        data = payload["data"]
        self.assertEqual(data["total"], 5)
        self.assertEqual(data["count"], 5)
        self.assertFalse(data["truncated"])
        self.assertEqual(data["voices"][0]["voice"], "en-US-AriaNeural")
        self.assertEqual(data["voices"][0]["gender"], "Female")
        self.assertEqual(data["voices"][0]["personalities"], ["Positive"])
        self.assertEqual(data["voices"][0]["categories"], ["News"])

        proc, payload = self.run_cli(["voices", "--language", "zh"])
        self.assertEqual(proc.returncode, 0, payload)
        self.assertEqual(payload["data"]["total"], 3)
        self.assertEqual(
            [item["voice"] for item in payload["data"]["voices"]],
            ["zh-CN-XiaoxiaoNeural", "zh-CN-YunyangNeural", "zh-HK-HiuMaanNeural"],
        )

        proc, payload = self.run_cli(["voices", "--language", "zh-cn"])
        self.assertEqual(payload["data"]["total"], 2)

        proc, payload = self.run_cli(["voices", "--language", "zh-CN", "--gender", "male"])
        self.assertEqual(
            [item["voice"] for item in payload["data"]["voices"]],
            ["zh-CN-YunyangNeural"],
        )

        proc, payload = self.run_cli(["voices", "--search", "aria"])
        self.assertEqual(payload["data"]["total"], 1)
        self.assertEqual(payload["data"]["voices"][0]["voice"], "en-US-AriaNeural")

        proc, payload = self.run_cli(["voices", "--search", "Hong Kong"])
        self.assertEqual(payload["data"]["total"], 1)

        proc, payload = self.run_cli(["voices", "--limit", "2"])
        self.assertEqual(payload["data"]["count"], 2)
        self.assertEqual(payload["data"]["total"], 5)
        self.assertTrue(payload["data"]["truncated"])

        proc, payload = self.run_cli(["voices", "--language", "ja-JP"])
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(payload["data"]["voices"], [])
        self.assertEqual(payload["data"]["total"], 0)

    def test_speak_with_subtitles(self):
        output = self.tmp / "out.mp3"
        srt = self.tmp / "out.srt"
        proc, payload = self.run_cli(
            [
                "speak",
                "--text",
                "你好世界",
                "--voice",
                "zh-CN-XiaoxiaoNeural",
                "--output",
                str(output),
                "--subtitles",
                str(srt),
                "--rate",
                "+10%",
                "--pitch",
                "+5Hz",
            ]
        )
        self.assertEqual(proc.returncode, 0, payload)
        self.assertEqual(proc.stderr, "")
        data = payload["data"]
        self.assertEqual(data["output"], str(output.resolve()))
        self.assertEqual(data["voice"], "zh-CN-XiaoxiaoNeural")
        self.assertEqual(data["rate"], "+10%")
        self.assertEqual(data["volume"], "+0%")
        self.assertEqual(data["pitch"], "+5Hz")
        self.assertEqual(data["boundary"], "SentenceBoundary")
        self.assertEqual(data["chars"], 4)
        self.assertEqual(data["bytes"], len(b"ID3FAKEAUDIO"))
        self.assertEqual(data["subtitles"], str(srt.resolve()))
        self.assertEqual(output.read_bytes(), b"ID3FAKEAUDIO")
        self.assertIn("fake subtitle", srt.read_text(encoding="utf-8"))

        text_file = self.tmp / "text.txt"
        text_file.write_text("文件里的文本", encoding="utf-8")
        output2 = self.tmp / "out2.mp3"
        proc, payload = self.run_cli(
            [
                "speak",
                "--file",
                str(text_file),
                "--voice",
                "zh-CN-YunyangNeural",
                "--output",
                str(output2),
                "--boundary",
                "WordBoundary",
            ]
        )
        self.assertEqual(proc.returncode, 0, payload)
        self.assertEqual(payload["data"]["chars"], 6)
        self.assertEqual(payload["data"]["boundary"], "WordBoundary")
        self.assertIsNone(payload["data"]["subtitles"])
        self.assertTrue(output2.is_file())

        proc, payload = self.run_cli(
            [
                "speak",
                "--text",
                "hi",
                "--voice",
                "en-US-AriaNeural",
                "--output",
                str(output),
            ]
        )
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(payload["err"], "params.invalid")
        proc, payload = self.run_cli(
            [
                "speak",
                "--text",
                "hi",
                "--voice",
                "en-US-AriaNeural",
                "--output",
                str(output),
                "--overwrite",
            ]
        )
        self.assertEqual(proc.returncode, 0, payload)

    def test_speak_param_errors(self):
        output = self.tmp / "out.mp3"
        base = ["speak", "--voice", "en-US-AriaNeural", "--output", str(output)]
        cases = [
            ["speak", "--voice", "en-US-AriaNeural", "--output", str(output)],
            ["speak", "--text", "hi", "--output", str(output)],
            ["speak", "--text", "hi", "--voice", "", "--output", str(output)],
            ["speak", "--text", "hi", "--voice", "en-US-AriaNeural"],
            base + ["--text", "hi", "--rate", "10%"],
            base + ["--text", "hi", "--volume", "+0"],
            base + ["--text", "hi", "--pitch", "+10%"],
            base + ["--text", "hi", "--boundary", "CharBoundary"],
            base + ["--text", "hi", "--timeout", "1"],
            base,
        ]
        for args in cases:
            proc, payload = self.run_cli(args)
            self.assertEqual(proc.returncode, 2, args)
            self.assertEqual(payload["err"], "params.invalid", args)
        self.assertFalse(output.exists())

        text_file = self.tmp / "text.txt"
        text_file.write_text("hello", encoding="utf-8")
        proc, payload = self.run_cli(
            [
                "speak",
                "--text",
                "hi",
                "--file",
                str(text_file),
                "--voice",
                "en-US-AriaNeural",
                "--output",
                str(output),
            ]
        )
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(payload["err"], "params.invalid")

        proc, payload = self.run_cli(
            [
                "speak",
                "--file",
                str(self.tmp / "missing.txt"),
                "--voice",
                "en-US-AriaNeural",
                "--output",
                str(output),
            ]
        )
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(payload["err"], "tts.not_found")

        empty_file = self.tmp / "empty.txt"
        empty_file.write_text("   ", encoding="utf-8")
        proc, payload = self.run_cli(
            [
                "speak",
                "--file",
                str(empty_file),
                "--voice",
                "en-US-AriaNeural",
                "--output",
                str(output),
            ]
        )
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(payload["err"], "tts.invalid")

        proc, payload = self.run_cli(
            [
                "speak",
                "--text",
                "hi",
                "--voice",
                "en-US-AriaNeural",
                "--output",
                str(output),
                "--subtitles",
                str(output),
            ]
        )
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(payload["err"], "params.invalid")

        proc, payload = self.run_cli(
            [
                "speak",
                "--file",
                str(text_file),
                "--voice",
                "en-US-AriaNeural",
                "--output",
                str(text_file),
            ]
        )
        self.assertEqual(proc.returncode, 2)

    def test_voices_and_language_param_errors(self):
        for args in (
            ["voices", "--limit", "0"],
            ["voices", "--limit", "501"],
            ["voices", "--gender", "Other"],
        ):
            proc, payload = self.run_cli(args)
            self.assertEqual(proc.returncode, 2, args)
            self.assertEqual(payload["err"], "params.invalid", args)

    def test_network_failures(self):
        proc, payload = self.run_cli(["languages"], {"FAKE_EDGE_TTS_FAIL": "list"})
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(payload["err"], "tts.network.failed")

        proc, payload = self.run_cli(["voices"], {"FAKE_EDGE_TTS_FAIL": "list"})
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(payload["err"], "tts.network.failed")

        output = self.tmp / "fail.mp3"
        proc, payload = self.run_cli(
            [
                "speak",
                "--text",
                "hi",
                "--voice",
                "en-US-AriaNeural",
                "--output",
                str(output),
            ],
            {"FAKE_EDGE_TTS_FAIL": "stream"},
        )
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(payload["err"], "tts.network.failed")
        self.assertFalse(output.exists())

        proc, payload = self.run_cli(
            [
                "speak",
                "--text",
                "hi",
                "--voice",
                "en-US-AriaNeural",
                "--output",
                str(output),
            ],
            {"FAKE_EDGE_TTS_FAIL": "noaudio"},
        )
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(payload["err"], "tts.failed")
        self.assertFalse(output.exists())

    def test_bundled_edge_tts_package(self):
        code = (
            "import sys; sys.path.insert(0, sys.argv[1]); "
            "import edge_tts; print(edge_tts.__version__); print(edge_tts.__file__)"
        )
        proc = subprocess.run(
            [sys.executable, "-c", code, str(API.parent)],
            capture_output=True,
            text=True,
            cwd=str(self.tmp),
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        lines = proc.stdout.strip().splitlines()
        self.assertEqual(lines[0], "7.2.8")
        self.assertTrue(lines[1].startswith(str(API.parent / "edge_tts")))
        proc = subprocess.run(
            [sys.executable, str(API), "languages", "--help"],
            capture_output=True,
            text=True,
            cwd=str(self.tmp),
        )
        self.assertEqual(proc.returncode, 0)
        self.assertIn("usage:", proc.stdout)

    def test_help(self):
        for command in ("languages", "voices", "speak"):
            proc = subprocess.run(
                [sys.executable, str(self.api), command, "--help"],
                capture_output=True,
                text=True,
                cwd=str(self.tmp),
            )
            self.assertEqual(proc.returncode, 0)
            self.assertIn("usage:", proc.stdout)


if __name__ == "__main__":
    unittest.main()
