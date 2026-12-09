---
name: xhsd
allowed-tools: Bash(python3:*)
description: "从新华书店按 13 位 ISBN 检索实体书元数据，返回书名、作者、出版社、内容简介、封面和详情链接。"
---

# XHSD Metadata

对应 MyBooks 的 xhsd 元数据源，直接访问 `search.xhsd.com` 与 `item.xhsd.com`。仅支持 ISBN 查询。

## Requirements

- Python 3.10+
- 可访问 `https://search.xhsd.com` 与 `https://item.xhsd.com`

```bash
pip install -r requirements.txt
```

## Usage

```bash
<skill-installation-path>/scripts/xhsd_api.py search --isbn 9787536692930
```

参数：

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `--isbn` | string | 是 | 13 位 ISBN，可带连字符 |

## Response

```json
{
  "err": "ok",
  "data": {
    "source": "新华书店",
    "provider_key": "xinhua",
    "query": {"isbn": "9787536692930"},
    "count": 1,
    "books": [
      {
        "title": "三体",
        "authors": ["刘慈欣"],
        "publisher": "重庆出版社",
        "isbn": "9787536692930",
        "pubdate": "",
        "tags": [],
        "rating": null,
        "comments": "……",
        "cover_url": "https://...",
        "website": "https://item.xhsd.com/...",
        "source": "新华书店",
        "provider_key": "xinhua",
        "provider_value": "9787536692930"
      }
    ]
  }
}
```

- 只接受 13 位 ISBN；其他输入返回 `err` 为 `params.invalid`，退出码 2。
- 搜索列表中的候选会先校验详情页是否包含目标 ISBN，避免同关键词误匹配。
- 请求失败返回 `err` 为 `httprequest.xhsd.failed`，退出码 1。
- `count` 为 0 表示没有匹配结果。
