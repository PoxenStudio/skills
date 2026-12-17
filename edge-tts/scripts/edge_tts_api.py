#!/usr/bin/env python3
"""Edge TTS skill 的命令行入口：查询语言/声音列表、文本合成语音。"""

import argparse
import asyncio
import json
import logging
import os
import re
import sys
from pathlib import Path

import aiohttp

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import edge_tts
from edge_tts import exceptions as tts_exceptions

LOG = logging.getLogger("edge_tts")

RATE_RE = re.compile(r"^[+-]\d{1,4}%$")
PITCH_RE = re.compile(r"^[+-]\d{1,4}Hz$")
DEFAULT_TIMEOUT = 60


class ParamsError(Exception):
    """命令行参数不合法。"""


class TtsError(Exception):
    def __init__(self, message, code="tts.failed"):
        super().__init__(message)
        self.code = code


class JsonArgumentParser(argparse.ArgumentParser):
    def error(self, message):
        print(
            json.dumps(
                {"err": "params.invalid", "msg": message},
                ensure_ascii=False,
                indent=2,
            )
        )
        raise SystemExit(2)


def emit(payload, code=0):
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    raise SystemExit(code)


def _voice_entry(voice):
    tags = voice.get("VoiceTag") or {}
    return {
        "voice": voice.get("ShortName", ""),
        "language": voice.get("Locale", ""),
        "locale_name": voice.get("LocaleName", ""),
        "gender": voice.get("Gender", ""),
        "friendly_name": voice.get("FriendlyName", ""),
        "status": voice.get("Status", ""),
        "personalities": list(tags.get("VoicePersonalities") or []),
        "categories": list(tags.get("ContentCategories") or []),
    }


def _normalize_language(value):
    return (value or "").strip().replace("_", "-").lower()


def _match_language(locale, wanted):
    locale_key = _normalize_language(locale)
    wanted_key = _normalize_language(wanted)
    if not wanted_key:
        return True
    if locale_key == wanted_key:
        return True
    return locale_key.split("-", 1)[0] == wanted_key


async def _fetch_voices(proxy):
    try:
        voices = await edge_tts.list_voices(proxy=proxy)
    except asyncio.TimeoutError as exc:
        raise TtsError("获取声音列表超时", "tts.network.failed") from exc
    except aiohttp.ClientError as exc:
        raise TtsError(f"获取声音列表失败: {exc}", "tts.network.failed") from exc
    except tts_exceptions.EdgeTTSException as exc:
        raise TtsError(f"获取声音列表失败: {exc}", "tts.network.failed") from exc
    except OSError as exc:
        raise TtsError(f"获取声音列表失败: {exc}", "tts.network.failed") from exc
    if not isinstance(voices, list) or not voices:
        raise TtsError("声音列表为空", "tts.network.failed")
    result = [_voice_entry(voice) for voice in voices if voice.get("ShortName")]
    if not result:
        raise TtsError("声音列表为空", "tts.network.failed")
    return result


def list_languages(proxy=None):
    voices = asyncio.run(_fetch_voices(proxy))
    grouped = {}
    for voice in voices:
        item = grouped.setdefault(
            voice["language"],
            {
                "language": voice["language"],
                "locale_name": voice["locale_name"],
                "voices": 0,
                "female": 0,
                "male": 0,
            },
        )
        item["voices"] += 1
        if voice["gender"] == "Female":
            item["female"] += 1
        elif voice["gender"] == "Male":
            item["male"] += 1
        if not item["locale_name"] and voice["locale_name"]:
            item["locale_name"] = voice["locale_name"]
    languages = [grouped[key] for key in sorted(grouped)]
    return {
        "languages": languages,
        "count": len(languages),
        "total_voices": len(voices),
    }


def list_voices(language=None, gender=None, search=None, limit=50, proxy=None):
    voices = asyncio.run(_fetch_voices(proxy))
    matched = []
    search_key = (search or "").strip().lower()
    gender_key = (gender or "").strip().lower()
    for voice in voices:
        if language and not _match_language(voice["language"], language):
            continue
        if gender_key and voice["gender"].lower() != gender_key:
            continue
        if search_key and search_key not in voice["voice"].lower() and search_key not in voice["friendly_name"].lower():
            continue
        matched.append(voice)
    matched.sort(key=lambda item: (item["language"], item["voice"]))
    limited = matched[:limit]
    return {
        "voices": limited,
        "count": len(limited),
        "total": len(matched),
        "truncated": len(matched) > len(limited),
    }


def _read_text_file(path):
    target = Path(path).expanduser()
    if not target.is_file():
        raise TtsError(f"文本文件不存在: {target}", "tts.not_found")
    try:
        text = target.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise TtsError(f"文本文件读取失败: {exc}", "tts.invalid") from exc
    if not text.strip():
        raise TtsError(f"文本文件为空: {target}", "tts.invalid")
    return text


def _validate_adjust(value, pattern, label):
    if value is None:
        return "+0%" if label != "pitch" else "+0Hz"
    value = value.strip()
    if not pattern.match(value):
        expected = "+10%" if label != "pitch" else "+10Hz"
        raise ParamsError(f"{label} 格式非法，示例 {expected}: {value}")
    return value


def _write_atomic(path, data):
    target = Path(path)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        temp = target.with_name(target.name + ".tmp")
        temp.write_bytes(data)
        os.replace(temp, target)
    except OSError as exc:
        raise TtsError(f"写入文件失败: {exc}", "tts.failed") from exc


async def _synthesize(text, voice, rate, volume, pitch, boundary, proxy, timeout):
    communicate = edge_tts.Communicate(
        text,
        voice,
        rate=rate,
        volume=volume,
        pitch=pitch,
        boundary=boundary,
        proxy=proxy,
        connect_timeout=min(10, timeout),
        receive_timeout=timeout,
    )
    submaker = edge_tts.SubMaker()
    audio = bytearray()
    try:
        async for chunk in communicate.stream():
            if chunk["type"] == "audio":
                audio.extend(chunk["data"])
            elif chunk["type"] in ("WordBoundary", "SentenceBoundary"):
                submaker.feed(chunk)
    except asyncio.TimeoutError as exc:
        raise TtsError("语音合成超时", "tts.network.failed") from exc
    except aiohttp.ClientError as exc:
        raise TtsError(f"语音合成失败: {exc}", "tts.network.failed") from exc
    except tts_exceptions.NoAudioReceived as exc:
        raise TtsError(
            f"未收到音频，请确认 voice 有效: {voice}",
            "tts.failed",
        ) from exc
    except tts_exceptions.EdgeTTSException as exc:
        raise TtsError(f"语音合成失败: {exc}", "tts.network.failed") from exc
    except OSError as exc:
        raise TtsError(f"语音合成失败: {exc}", "tts.network.failed") from exc
    if not audio:
        raise TtsError(
            f"未收到音频，请确认 voice 有效: {voice}",
            "tts.failed",
        )
    try:
        subtitles = submaker.get_srt()
    except Exception:
        subtitles = ""
    return bytes(audio), subtitles


def speak(
    text=None,
    text_file=None,
    voice=None,
    output=None,
    rate=None,
    volume=None,
    pitch=None,
    boundary="SentenceBoundary",
    subtitles=None,
    timeout=DEFAULT_TIMEOUT,
    overwrite=False,
    proxy=None,
):
    if not voice or not voice.strip():
        raise ParamsError("--voice 不能为空")
    if not output:
        raise ParamsError("--output 不能为空")
    if boundary not in ("SentenceBoundary", "WordBoundary"):
        raise ParamsError("--boundary 只支持 SentenceBoundary 或 WordBoundary")
    if not 5 <= timeout <= 300:
        raise ParamsError("--timeout 必须在 5 到 300 之间")
    rate_value = _validate_adjust(rate, RATE_RE, "rate")
    volume_value = _validate_adjust(volume, RATE_RE, "volume")
    pitch_value = _validate_adjust(pitch, PITCH_RE, "pitch")
    if text and text_file:
        raise ParamsError("--text 与 --file 只能二选一")
    if text_file:
        content = _read_text_file(text_file)
    elif text is not None and text.strip():
        content = text
    else:
        raise ParamsError("必须提供 --text 或 --file")
    output_path = Path(output).expanduser().resolve()
    if text_file and Path(text_file).expanduser().resolve() == output_path:
        raise ParamsError("--output 不能与 --file 相同")
    subtitles_path = Path(subtitles).expanduser().resolve() if subtitles else None
    if subtitles_path is not None and subtitles_path == output_path:
        raise ParamsError("--subtitles 不能与 --output 相同")
    if output_path.exists() and not overwrite:
        raise ParamsError(
            f"输出文件已存在，如需覆盖请加 --overwrite: {output_path}"
        )
    if subtitles_path is not None and subtitles_path.exists() and not overwrite:
        raise ParamsError(
            f"字幕文件已存在，如需覆盖请加 --overwrite: {subtitles_path}"
        )
    effective_proxy = proxy or os.environ.get("EDGE_TTS_PROXY", "").strip() or None
    audio, srt = asyncio.run(
        _synthesize(
            content,
            voice.strip(),
            rate_value,
            volume_value,
            pitch_value,
            boundary,
            effective_proxy,
            timeout,
        )
    )
    _write_atomic(output_path, audio)
    srt_path = None
    if subtitles_path is not None:
        _write_atomic(subtitles_path, srt.encode("utf-8"))
        srt_path = str(subtitles_path)
    LOG.debug("合成完成: %s（%s 字节）", output_path, len(audio))
    return {
        "output": str(output_path),
        "voice": voice.strip(),
        "rate": rate_value,
        "volume": volume_value,
        "pitch": pitch_value,
        "boundary": boundary,
        "chars": len(content),
        "bytes": len(audio),
        "subtitles": srt_path,
    }


def build_parser():
    parser = JsonArgumentParser(description="Edge TTS：查询语言/声音列表、文本合成语音")
    parser.add_argument("--verbose", action="store_true", help="输出调试日志到 stderr")
    groups = parser.add_subparsers(
        dest="command",
        required=True,
        parser_class=JsonArgumentParser,
    )

    languages = groups.add_parser("languages", help="列出可用语言")
    languages.add_argument("--proxy", help="请求代理，如 http://127.0.0.1:7890")

    voices = groups.add_parser("voices", help="列出可用声音")
    voices.add_argument("--language", help="语言过滤，如 zh-CN 或 zh")
    voices.add_argument("--gender", help="性别过滤：Female 或 Male")
    voices.add_argument("--search", help="按声音名或友好名关键词过滤")
    voices.add_argument("--limit", type=int, default=50, help="返回条数，默认 50，最大 500")
    voices.add_argument("--proxy", help="请求代理，如 http://127.0.0.1:7890")

    speech = groups.add_parser("speak", help="把文本合成为 MP3")
    source = speech.add_mutually_exclusive_group(required=True)
    source.add_argument("--text", help="待合成文本")
    source.add_argument("--file", help="待合成文本文件路径，按 UTF-8 读取")
    speech.add_argument("--voice", required=True, help="声音名，如 zh-CN-YunyangNeural")
    speech.add_argument("--output", required=True, help="输出 MP3 路径")
    speech.add_argument("--rate", help="语速调整，如 +10%%，默认 +0%%")
    speech.add_argument("--volume", help="音量调整，如 +10%%，默认 +0%%")
    speech.add_argument("--pitch", help="音调调整，如 +10Hz，默认 +0Hz")
    speech.add_argument(
        "--boundary",
        default="SentenceBoundary",
        help="字幕切分粒度：SentenceBoundary 或 WordBoundary，默认句级",
    )
    speech.add_argument("--subtitles", help="导出 SRT 字幕路径")
    speech.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT, help="接收超时秒数，默认 60")
    speech.add_argument("--overwrite", action="store_true", help="允许覆盖已存在的输出文件")
    speech.add_argument("--proxy", help="请求代理，如 http://127.0.0.1:7890")
    return parser


def main():
    args = build_parser().parse_args()
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.WARNING,
        format="[%(levelname)s] %(message)s",
        stream=sys.stderr,
    )
    try:
        if args.command == "languages":
            data = list_languages(proxy=args.proxy)
        elif args.command == "voices":
            if not 1 <= args.limit <= 500:
                raise ParamsError("--limit 必须在 1 到 500 之间")
            if args.gender and args.gender.strip().lower() not in ("female", "male"):
                raise ParamsError("--gender 只支持 Female 或 Male")
            data = list_voices(
                language=args.language,
                gender=args.gender,
                search=args.search,
                limit=args.limit,
                proxy=args.proxy,
            )
        elif args.command == "speak":
            data = speak(
                text=args.text,
                text_file=args.file,
                voice=args.voice,
                output=args.output,
                rate=args.rate,
                volume=args.volume,
                pitch=args.pitch,
                boundary=args.boundary,
                subtitles=args.subtitles,
                timeout=args.timeout,
                overwrite=args.overwrite,
                proxy=args.proxy,
            )
        else:
            raise ParamsError("未知命令")
        emit({"err": "ok", "data": data})
    except ParamsError as exc:
        emit({"err": "params.invalid", "msg": str(exc)}, 2)
    except TtsError as exc:
        emit({"err": exc.code, "msg": str(exc)}, 1)
    except KeyboardInterrupt:
        emit({"err": "tts.failed", "msg": "已中断"}, 1)
    except Exception as exc:
        LOG.exception("未处理的错误")
        emit({"err": "tts.failed", "msg": str(exc)}, 1)


if __name__ == "__main__":
    main()
