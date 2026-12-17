---
name: edge-tts
allowed-tools: Bash(python3:*)
metadata: {"openclaw":{"requires":{"bins":["python3"]},"permissions":{"network":{"required":true,"scope":"访问微软 Edge 语音服务的在线声音列表和语音合成接口","protocols":["https"]},"filesystem":{"read":"用户指定的文本文件","write":"用户指定的 MP3 与 SRT 输出文件"},"environment":{"optional":["EDGE_TTS_PROXY"]}}}}
description: "把文本合成为 MP3 语音，使用 PoxenStudio 维护的 edge-tts 版本；支持查询可用语言列表和声音列表，可导出 SRT 字幕。适合有声书、朗读音频和配音场景。"
---

# Edge TTS

把文本合成为 MP3，并可导出 SRT 字幕。语音列表和合成都走微软 Edge 在线 TTS 服务，依赖 PoxenStudio 维护的 `edge-tts`。

## Requirements

- Python 3.10+
- 可访问 `speech.platform.bing.com` 和 `api.msedgeservices.com`
- `aiohttp`、`certifi`、`tabulate`、`typing-extensions`

```bash
pip install -r requirements.txt
```

`edge-tts` 已直接内置在 `scripts/edge_tts/`，来自 PoxenStudio 维护的 fork（版本 7.2.8，`develop` 分支），不需要再安装 `edge-tts`。脚本优先加载内置版本，不受本机 site-packages 里旧版影响。

可选环境变量 `EDGE_TTS_PROXY`：请求代理地址，如 `http://127.0.0.1:7890`；命令行 `--proxy` 优先。

## Usage

```bash
# 查看可用语言
python3 <skill-installation-path>/scripts/edge_tts_api.py languages

# 查看中文声音
python3 <skill-installation-path>/scripts/edge_tts_api.py voices --language zh-CN

# 合成为 MP3 并导出字幕
python3 <skill-installation-path>/scripts/edge_tts_api.py speak \
  --text "这是一段测试文本。" \
  --voice zh-CN-XiaoxiaoNeural \
  --output speech.mp3 \
  --subtitles speech.srt

# 长文本从文件读取
python3 <skill-installation-path>/scripts/edge_tts_api.py speak \
  --file chapter.txt --voice zh-CN-YunyangNeural --output chapter.mp3
```

全局 `--verbose` 放在子命令前，只向 stderr 输出调试日志。

### languages

列出可用语言，按语言代码排序，并给出每种语言的声音数量和男女声数量。没有额外参数。

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `--proxy` | string | 否 | 请求代理 |

### voices

列出可用声音，可按语言、性别和关键词过滤。

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `--language` | string | 否 | 语言过滤，完整代码如 `zh-CN` 精确匹配；只写主语言如 `zh` 时匹配所有 `zh-*` |
| `--gender` | string | 否 | 性别过滤：`Female` 或 `Male`，大小写不敏感 |
| `--search` | string | 否 | 按声音名或友好名做子串匹配，大小写不敏感 |
| `--limit` | int | 否 | 返回条数，默认 50，范围 1 到 500 |
| `--proxy` | string | 否 | 请求代理 |

返回的 `total` 是过滤后的总数，`truncated` 表示是否被 `--limit` 截断。查不到匹配声音时返回空数组和 `total: 0`，`err` 仍为 `ok`。

### speak

把文本合成为 MP3。

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `--text` | string | 二选一 | 待合成文本 |
| `--file` | string | 二选一 | 待合成文本文件，按 UTF-8 读取 |
| `--voice` | string | 是 | 声音名，如 `zh-CN-XiaoxiaoNeural`，可先用 `voices` 查询 |
| `--output` | string | 是 | 输出 MP3 路径，父目录不存在时自动创建 |
| `--rate` | string | 否 | 语速调整，格式 `+10%` 或 `-10%`，默认 `+0%` |
| `--volume` | string | 否 | 音量调整，格式 `+10%` 或 `-10%`，默认 `+0%` |
| `--pitch` | string | 否 | 音调调整，格式 `+10Hz` 或 `-10Hz`，默认 `+0Hz` |
| `--boundary` | string | 否 | 字幕切分粒度：`SentenceBoundary`（默认）或 `WordBoundary` |
| `--subtitles` | string | 否 | 导出 SRT 字幕路径；不传则不生成字幕 |
| `--timeout` | int | 否 | 接收超时秒数，默认 60，范围 5 到 300 |
| `--overwrite` | flag | 否 | 输出或字幕文件已存在时允许覆盖 |
| `--proxy` | string | 否 | 请求代理 |

`--text` 与 `--file` 只能二选一。`--output` 已存在且未传 `--overwrite` 时报参数错误；`--subtitles` 同样处理。`--output` 不能与 `--file`、`--subtitles` 相同。

## Response

成功返回统一信封 `{"err": "ok", "data": {...}}`。

`languages` 示例：

```json
{
  "err": "ok",
  "data": {
    "languages": [
      {
        "language": "zh-CN",
        "locale_name": "Chinese (Mandarin, Simplified)",
        "voices": 6,
        "female": 2,
        "male": 4
      }
    ],
    "count": 1,
    "total_voices": 6
  }
}
```

`voices` 示例：

```json
{
  "err": "ok",
  "data": {
    "voices": [
      {
        "voice": "zh-CN-XiaoxiaoNeural",
        "language": "zh-CN",
        "locale_name": "Chinese (Mandarin, Simplified)",
        "gender": "Female",
        "friendly_name": "Microsoft Xiaoxiao Online (Natural) - Chinese (Mainland)",
        "status": "GA",
        "personalities": ["Warm"],
        "categories": ["News", "Novel"]
      }
    ],
    "count": 1,
    "total": 6,
    "truncated": true
  }
}
```

`speak` 示例：

```json
{
  "err": "ok",
  "data": {
    "output": "/books/speech.mp3",
    "voice": "zh-CN-XiaoxiaoNeural",
    "rate": "+0%",
    "volume": "+0%",
    "pitch": "+0Hz",
    "boundary": "SentenceBoundary",
    "chars": 14,
    "bytes": 19296,
    "subtitles": "/books/speech.srt"
  }
}
```

没有生成字幕时 `subtitles` 为 `null`。

错误码与退出码：

| 错误码 | 场景 | 退出码 |
|--------|------|--------|
| `params.invalid` | 参数缺失或冲突、`--rate`/`--volume`/`--pitch` 格式非法、`--limit`/`--timeout` 越界、输出文件已存在未加 `--overwrite` | 2 |
| `tts.not_found` | `--file` 指定的文本文件不存在 | 1 |
| `tts.invalid` | 文本文件无法读取或内容为空 | 1 |
| `tts.network.failed` | 声音列表或语音合成请求失败、超时、服务返回 403/5xx | 1 |
| `tts.failed` | 未收到音频（常见原因是声音名无效）、写文件失败等其他错误 | 1 |

## Notes

- 需要联网。语音列表每次调用都实时请求微软服务，返回结果可能随服务端调整变化。
- `scripts/edge_tts/` 是 PoxenStudio fork 的内置副本，已切换到有效的合成接口；不要替换成本机 site-packages 里的旧版，也不要删掉内置目录。许可证文件在 `scripts/edge_tts/LICENSE` 和 `scripts/edge_tts/gpl-3.0.txt`。
- 合成结果只支持 MP3 输出；`--subtitles` 生成的是句子级或词级 SRT，取决于 `--boundary`。
- 写文件先写临时文件再 `os.replace`，中途失败不会留下半截音频；失败时不创建输出文件。
- 声音列表和合成接口没有账户体系，不需要 API Key；不要在文本里放入隐私或敏感信息。
- 单次调用处理一段文本；长文本用 `--file` 传入，脚本不做分章和拼接。
