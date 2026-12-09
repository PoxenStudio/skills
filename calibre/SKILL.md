---
name: calibre
allowed-tools: Bash(python3:*)
description: "通过 Google Books 与 Amazon.com 检索图书元数据。支持按 ISBN 或书名查询，返回书名、作者、出版社、ISBN、出版时间、简介、评分和封面链接。"
---

# Calibre Metadata

对应 MyBooks 的 calibre 元数据源，直接访问 Google Books API 与 Amazon.com 搜索页，不需要安装 calibre。

## Requirements

- Python 3.10+
- 可访问 `https://www.googleapis.com`（Google Books）
- 可访问 `https://www.amazon.com`（Amazon；可能触发验证码或地区限制）

```bash
pip install -r requirements.txt
```

## Usage

```bash
# 按 ISBN 查 Google Books
<skill-installation-path>/scripts/calibre_api.py search --isbn 9787536692930 --source google

# 按书名查 Amazon
<skill-installation-path>/scripts/calibre_api.py search --title "The Three-Body Problem" --source amazon

# 自动选择：有 ISBN 走 Google，有书名走 Amazon，两者都给则合并
<skill-installation-path>/scripts/calibre_api.py search --title "三体" --isbn 9787536692930
```

参数：

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `--title` | string | 否 | 书名，`auto`/`amazon` 模式需要 |
| `--isbn` | string | 否 | ISBN，`auto`/`google` 模式需要 |
| `--source` | string | 否 | `auto`（默认）、`google`、`amazon` |
| `--limit` | int | 否 | 返回数量，默认 3，最大 10 |

`--title` 与 `--isbn` 至少提供一个。

## Response

```json
{
  "err": "ok",
  "data": {
    "source": "Calibre",
    "provider_key": "Calibre",
    "query": {"title": "三体", "isbn": "", "source": "auto"},
    "count": 1,
    "books": [
      {
        "title": "三体",
        "authors": ["刘慈欣"],
        "publisher": "重庆出版社",
        "isbn": "9787536692930",
        "pubdate": "2008-01-01",
        "tags": ["Fiction"],
        "rating": 8.8,
        "comments": "……",
        "cover_url": "https://books.google.com/books/content?id=...",
        "website": "https://books.google.com/books?id=...",
        "source": "Google Books",
        "provider_key": "google",
        "provider_value": "abc123"
      }
    ]
  }
}
```

- Google Books 评分原为 0–5，输出时已乘以 2 转为 0–10。
- Google Books 与 Amazon 在部分地区需要代理才能访问；单一来源失败时会继续尝试另一个来源。
- Amazon 的出版社、出版日期、ISBN 与简介需要访问详情页补齐；被验证码拦截时只返回搜索页已有字段。
- 请求失败返回 `err` 为 `httprequest.calibre.failed`，退出码 1。
- `count` 为 0 表示没有匹配结果。
