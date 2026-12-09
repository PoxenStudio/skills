---
name: youshu
allowed-tools: Bash(python3:*)
description: "从优书网检索网络小说元数据。输入书名，返回书名、作者、标签、评分、简介、首发网站和封面链接。"
---

# Youshu Metadata

对应 MyBooks 的 youshu 元数据源，直接访问 `youshu.me` 搜索并解析首条匹配结果。

## Requirements

- Python 3.10+
- 可访问 `https://www.youshu.me`

```bash
pip install -r requirements.txt
```

## Usage

```bash
<skill-installation-path>/scripts/youshu_api.py search --title "黜龙"
```

参数：

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `--title` | string | 是 | 书名 |

## Response

```json
{
  "err": "ok",
  "data": {
    "source": "优书网",
    "provider_key": "Youshu",
    "query": {"title": "黜龙"},
    "count": 1,
    "books": [
      {
        "title": "黜龙",
        "authors": ["作者名"],
        "publisher": "起点中文网",
        "isbn": "",
        "pubdate": "",
        "tags": ["仙侠", "连载"],
        "rating": 8,
        "comments": "……",
        "cover_url": "https://www.youshu.me/...",
        "website": "https://www.youshu.me/book/...",
        "source": "优书网",
        "provider_key": "Youshu",
        "provider_value": "12345"
      }
    ]
  }
}
```

- `publisher` 对应页面上的“首发网站”，不是传统出版社。
- 页面不提供出版日期，`pubdate` 为空。
- 站点可能触发 Cloudflare 验证，此时返回 `err` 为 `httprequest.youshu.failed` 并提示验证页；请稍后重试或通过可访问的代理运行。
- 请求失败返回 `err` 为 `httprequest.youshu.failed`，退出码 1。
- `count` 为 0 表示没有匹配结果。
