---
name: neodb
allowed-tools: Bash(python3:*)
description: "从 NeoDB 检索图书元数据。支持按书名或 ISBN 查询，返回书名、作者、出版社、出版年份、评分、简介和封面链接。"
---

# NeoDB Metadata

对应 MyBooks 的 neodb 元数据源，直接解析 `neodb.social` 的图书搜索结果。

## Requirements

- Python 3.10+
- 可访问 `https://neodb.social`

```bash
pip install -r requirements.txt
```

## Usage

```bash
<skill-installation-path>/scripts/neodb_api.py search --title "三体"
<skill-installation-path>/scripts/neodb_api.py search --isbn 9787536692930 --limit 3
```

参数：

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `--title` | string | 否 | 书名 |
| `--isbn` | string | 否 | ISBN；提供后优先用它检索 |
| `--limit` | int | 否 | 返回数量，默认 1，最大 10 |

`--title` 与 `--isbn` 至少提供一个。

## Response

```json
{
  "err": "ok",
  "data": {
    "source": "NeoDB",
    "provider_key": "neodb",
    "query": {"title": "三体", "isbn": ""},
    "count": 1,
    "books": [
      {
        "title": "三体",
        "authors": ["刘慈欣"],
        "publisher": "重庆出版社",
        "isbn": "",
        "pubdate": "2008-01-01",
        "tags": [],
        "rating": 8.6,
        "comments": "……",
        "cover_url": "https://neodb.social/...",
        "website": "https://neodb.social/book/...",
        "source": "NeoDB",
        "provider_key": "neodb",
        "provider_value": "https://neodb.social/book/..."
      }
    ]
  }
}
```

- NeoDB 搜索结果只稳定提供出版年份，`pubdate` 会补成 `YYYY-01-01`。
- 请求失败返回 `err` 为 `httprequest.neodb.failed`，退出码 1。
- `count` 为 0 表示没有匹配结果。
