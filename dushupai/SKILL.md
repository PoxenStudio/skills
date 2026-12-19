---
name: dushupai
allowed-tools: Bash(python3:*)
metadata: {"clawdbot":{},"openclaw":{"requires":{"bins":["python3"]},"permissions":{"network":{"required":true,"scope":"www.dushupai.com、城通网盘分享页、api.ctfile.com、h5.ctfile.com 与城通文件下载域名","protocols":["https"]},"filesystem":{"read":"不读取本地文件","write":"不写入本地文件"}}}}
description: "从读书派检索电子书并获取下载链接，支持城通网盘分享链接解析为下载直链。输入书名、作者或 ISBN 关键词，返回书籍列表、网盘链接和城通直链。"
---

# 读书派电子书下载链接

访问 `www.dushupai.com` 检索电子书，进入下载页提取网盘链接，并把城通网盘分享链接解析为可直接下载的直链。

## Requirements

- Python 3.10+
- 可访问 `https://www.dushupai.com`、城通网盘分享页、`https://api.ctfile.com`、`https://h5.ctfile.com` 及直链所在下载域名
- 无需账号、Cookie 或环境变量

```bash
pip install -r requirements.txt
```

## Usage

```bash
# 搜索书籍
python3 <skill-installation-path>/scripts/dushupai_api.py search --query "扎根" --limit 5

# 获取指定书籍的网盘链接
python3 <skill-installation-path>/scripts/dushupai_api.py links --book-id 68424

# 获取链接并把城通网盘分享链接解析为下载直链
python3 <skill-installation-path>/scripts/dushupai_api.py links --book-id 68424 --resolve

# 单独解析城通网盘分享链接
python3 <skill-installation-path>/scripts/dushupai_api.py resolve --url "https://url89.ctfile.com/f/31084289-8644652349-2be793?pwd=8866"
```

全局参数放在子命令前：`--verbose` 把调试日志输出到 stderr；`--timeout` 设置网络超时秒数（5–120，默认 20）。stdout 只输出一个 JSON 对象。

### search

按关键词搜索读书派书籍。

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `-q`, `--query` | string | 是 | 书名、作者或 ISBN 关键词 |
| `--page` | int | 否 | 起始页码，1–100，默认 1 |
| `--limit` | int | 否 | 返回数量，1–50，默认 10 |

### links

获取指定书籍下载页的网盘链接。`--resolve` 会继续解析城通网盘分享链接。

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `--book-id` | string | 是 | 书籍 ID，来自 `search` 的 `book_id` |
| `--resolve` | flag | 否 | 把城通网盘分享链接解析为下载直链并附带文件信息 |

### resolve

把城通网盘分享链接解析为下载直链。脚本会自动完成城通网盘的 ALTCHA 工作量证明校验，无需登录。

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `--url` | string | 是 | 城通网盘分享链接，支持 `?pwd=` 或 `?p=` |

## Response

`search` 成功示例：

```json
{
  "err": "ok",
  "data": {
    "query": "扎根",
    "page": 1,
    "total": 467,
    "count": 3,
    "books": [
      {
        "book_id": "48133",
        "title": "扎根",
        "author": "[法] 西蒙娜·薇依",
        "pubdate": "2024-07-19",
        "cover_url": "https://...",
        "url": "https://www.dushupai.com/book-content-48133.html"
      }
    ]
  }
}
```

`links` 成功示例（裁剪）：

```json
{
  "err": "ok",
  "data": {
    "book_id": "68424",
    "title": "扎根",
    "download_page": "https://www.dushupai.com/download-book-68424.html",
    "links": [
      {
        "source": "诚通网盘下载",
        "provider": "ctfile",
        "passcode": "8866",
        "url": "https://url89.ctfile.com/f/31084289-8644652349-2be793?pwd=8866",
        "ctfile_url": "https://url89.ctfile.com/f/31084289-8644652349-2be793?p=8866"
      },
      {
        "source": "迅雷网盘下载",
        "provider": "xunlei",
        "passcode": "2wvq",
        "url": "https://pan.xunlei.com/s/..."
      }
    ],
    "count": 2
  }
}
```

带 `--resolve` 时，`provider` 为 `ctfile` 的条目会追加 `direct_url`、`file_name`、`file_size`、`file_size_bytes`、`mime_type`。

`resolve` 成功示例（裁剪）：

```json
{
  "err": "ok",
  "data": {
    "share_url": "https://url89.ctfile.com/f/31084289-8644652349-2be793?pwd=8866",
    "ctfile_url": "https://url89.ctfile.com/f/31084289-8644652349-2be793?p=8866",
    "passcode": "8866",
    "file_name": "68424-扎根.zip",
    "file_size": "866.04 KB",
    "file_size_bytes": 886826,
    "mime_type": "application/zip",
    "file_time": "2026-01-25",
    "direct_url": "https://122-usw-data.tv002.com/..."
  }
}
```

错误与退出码：

| 错误码 | 场景 | 退出码 |
|--------|------|--------|
| `params.invalid` | 参数缺失、越界或格式不合法 | 2 |
| `httprequest.dushupai.failed` | 读书派请求失败、超时或状态码异常 | 1 |
| `dushupai.not_found` | 下载页没有可用网盘链接 | 1 |
| `dushupai.ctfile.unsupported` | 不是可解析的城通网盘链接 | 1 |
| `dushupai.ctfile.passcode` | 城通网盘提取码无效 | 1 |
| `dushupai.ctfile.captcha_failed` | 城通网盘人机校验失败 | 1 |
| `dushupai.ctfile.login_required` | 城通网盘要求登录 | 1 |
| `dushupai.ctfile.failed` | 城通网盘接口或直链获取失败 | 1 |
| `dushupai.failed` | 未预期异常 | 1 |

## Notes

- 只读操作，不下载文件、不写本地文件。
- `links` 返回的 `url` 保留读书派原始分享链接；`ctfile_url` 把 `pwd=` 规范为 `p=`，便于后续解析。
- `direct_url` 是城通网盘游客直链，带时效签名和限速参数，过期后重新执行 `resolve` 即可。
- 仅支持城通网盘的 `/f/` 文件分享链接；迅雷、夸克等其他网盘只返回原始分享链接。
- 解析依赖读书派与城通网盘当前网页和接口结构，站点改版时可能需要更新脚本。
- 第三方站点可用性与内容合规性由使用者自行负责，请遵守当地法律与版权要求。
