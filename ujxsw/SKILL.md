---
name: ujxsw
allowed-tools: Bash(python3:*)
description: "从悠久小说网检索网络小说元数据。输入书名，返回书名、作者、出版时间、封面和详情链接。"
---

# Ujxsw Metadata

对应 MyBooks 的 ujxsw 元数据源，直接访问 `wap.ujxsw.org` 手机站搜索接口。

## Requirements

- Python 3.10+
- 可访问 `http://wap.ujxsw.org`（站点目前只提供 http）

```bash
pip install -r requirements.txt
```

## Usage

```bash
<skill-installation-path>/scripts/ujxsw_api.py search --title "大魔王"
<skill-installation-path>/scripts/ujxsw_api.py search --title "大魔王" --limit 3
```

参数：

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `--title` | string | 是 | 书名 |
| `--isbn` | string | 否 | 可选，原样回填到结果 |
| `--limit` | int | 否 | 返回数量，默认 2，最大 5 |

## Response

```json
{
  "err": "ok",
  "data": {
    "source": "悠久小说网",
    "provider_key": "Ujxsw",
    "query": {"title": "大魔王"},
    "count": 2,
    "books": [
      {
        "title": "大魔王",
        "authors": ["作者名"],
        "publisher": "",
        "isbn": "",
        "pubdate": "2024-01-01",
        "tags": [],
        "rating": null,
        "comments": "",
        "cover_url": "http://wap.ujxsw.org/...",
        "website": "http://wap.ujxsw.org/book/...",
        "source": "悠久小说网",
        "provider_key": "Ujxsw",
        "provider_value": "bookbox-id"
      }
    ]
  }
}
```

- 站点只提供书名、作者、时间和封面，`publisher`、`tags`、`comments`、`rating` 为空。
- 请求失败返回 `err` 为 `httprequest.ujxsw.failed`，退出码 1。
- `count` 为 0 表示没有匹配结果。
