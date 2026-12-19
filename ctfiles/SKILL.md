---
name: ctfiles
allowed-tools: Bash(python3:*)
metadata: {"clawdbot":{},"openclaw":{"requires":{"bins":["python3"]},"permissions":{"network":{"required":true,"scope":"用户提供的城通网盘分享域名、api.ctfile.com 与接口返回的 HTTPS 下载域名","protocols":["https"]},"filesystem":{"read":"不读取本地文件","write":"仅 download 写入 --output 指定的文件"},"environment":{"optional":[]}}}}
description: "解析城通网盘分享链接中的访问密码，查询分享文件信息并下载到本地；不支持账号登录。"
---

# 城通网盘文件下载

使用城通网盘分享链接和访问密码查询文件信息，或下载文件到指定路径。

## Requirements

- Python 3.10+
- `requests>=2.31.0`
- 可访问城通网盘分享站点、`api.ctfile.com` 与接口返回的 HTTPS 下载域名

```bash
pip install -r <skill-installation-path>/requirements.txt
```

## Usage

```bash
# 查询分享文件信息
python3 <skill-installation-path>/scripts/ctfiles_api.py info \
  --url "https://url89.ctfile.com/f/31084289-8644652349-2be793?pwd=8866"

# 下载到指定路径
python3 <skill-installation-path>/scripts/ctfiles_api.py download \
  --url "https://url89.ctfile.com/f/31084289-8644652349-2be793?pwd=8866" \
  --output "./68424-扎根.zip"
```

全局 `--timeout` 可设置请求超时（5–120 秒，默认 30 秒）；`--verbose` 只向 stderr 输出调试信息。stdout 始终只输出一个 JSON 对象。

### info

解析链接中的 `pwd` 或 `p` 分享访问码，并返回文件信息，不会下载或写入文件。

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `--url` | string | 是 | 城通网盘 `/f/` 分享链接；支持 `?pwd=` 或 `?p=` |

### download

下载分享文件到 `--output` 指定的位置。父目录不存在时自动创建；已存在的目标文件默认不覆盖。

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `--url` | string | 是 | 城通网盘 `/f/` 分享链接；支持 `?pwd=` 或 `?p=` |
| `--output` | string | 是 | 下载目标文件路径 |
| `--overwrite` | flag | 否 | 显式允许覆盖已存在的目标文件 |
| `--max-mb` | int | 否 | 最大下载大小，1–4096 MB，默认 2048 |

## Response

成功统一返回 `{"err": "ok", "data": {...}}`。`info` 示例：

```json
{
  "err": "ok",
  "data": {
    "file_name": "example.zip",
    "file_size": "866.04 KB",
    "file_size_bytes": 886826,
    "mime_type": "application/zip",
    "file_time": "2026-01-25"
  }
}
```

`download` 成功时 `data` 包含 `path`、`size`、`file_name`。常见错误：

| 错误码 | 场景 | 退出码 |
|--------|------|--------|
| `params.invalid` | 参数缺失、链接格式不支持或数值越界 | 2 |
| `output.exists` | 目标文件已存在且未传 `--overwrite` | 1 |
| `ctfiles.passcode` | 分享访问码不正确 | 1 |
| `ctfiles.login_required` | 站点要求账号登录 | 1 |
| `ctfiles.blocked` | 站点拒绝请求或要求未支持的验证 | 1 |
| `ctfiles.download.failed` | 解析或下载失败 | 1 |

## Notes

- 只支持城通网盘 `/f/` 分享链接；不支持账号密码登录。
- `pwd`/`p` 是分享访问码，不是城通网盘账号密码。访问码从 URL 中读取，不会回显到 JSON 或日志。
- 使用固定桌面浏览器 User-Agent；不轮换身份信息，也不绕过交互式验证码、账号登录或站点风控。站点要求人工验证时会返回错误。
- 下载通过城通网盘官方接口获取短时 HTTPS 直链；不会把分享链接或访问码转交给参考 CLI 使用的第三方 API。
- 下载写入临时文件，完整成功后再移动到目标路径；中途失败会清理临时文件。
- 请仅下载你有权访问和保存的文件，并遵守城通网盘的服务条款。
