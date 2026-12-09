---
name: douban
allowed-tools: Bash(python3:*)
description: "从豆瓣(V2)检索图书元数据。支持按书名或 ISBN 查询，返回书名、作者、出版社、ISBN、出版日期、评分、简介、丛书和封面链接。"
---

# Douban Metadata

对应 MyBooks 的 douban_v2 元数据源，直接访问 `search.douban.com/book/subject_search`。默认会抓取前两条结果的详情页，补全作者、ISBN、出版社、出版日期、丛书和简介。

## Requirements

- Python 3.10+
- 可访问 `https://search.douban.com` 与 `https://book.douban.com`

```bash
pip install -r requirements.txt
```

## Usage

```bash
<skill-installation-path>/scripts/douban_api.py search --title "东京梦华录"
<skill-installation-path>/scripts/douban_api.py search --isbn 9787536692930 --limit 3
<skill-installation-path>/scripts/douban_api.py search --title "三体" --no-detail
```

参数：

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `--title` | string | 否 | 书名 |
| `--isbn` | string | 否 | ISBN；提供后优先用它检索 |
| `--limit` | int | 否 | 返回数量，默认 2，最大 5 |
| `--no-detail` | flag | 否 | 不抓详情页，只使用搜索结果里的字段 |

`--title` 与 `--isbn` 至少提供一个。

## Response

```json
{
  "err": "ok",
  "data": {
    "source": "豆瓣(V2)",
    "provider_key": "douban_v2",
    "query": {"title": "东京梦华录", "isbn": ""},
    "count": 1,
    "books": [
      {
        "title": "东京梦华录",
        "authors": ["孟元老"],
        "publisher": "中华书局",
        "isbn": "9787101155378",
        "pubdate": "2021-01-01",
        "tags": [],
        "rating": 9,
        "comments": "……",
        "cover_url": "https://img9.doubanio.com/view/subject/l/public/...",
        "website": "https://book.douban.com/subject/...",
        "series": "中华经典名著全本全注全译丛书",
        "source": "豆瓣(V2)",
        "provider_key": "douban_v2",
        "provider_value": "35372438"
      }
    ]
  }
}
```

- 搜索结果只提供作者、出版社、出版日期和评分；详情页信息用于补全作者、ISBN、出版社、出版日期、丛书和简介，抓取失败时回退到搜索字段。
- 默认只抓前两条结果的详情页，减少触发反爬的概率。
- 豆瓣返回错误信息时输出 `err` 为 `douban.blocked`，退出码 1。
- 其他请求或解析失败输出 `err` 为 `httprequest.douban.failed`，退出码 1。
- `count` 为 0 表示没有匹配结果。
