---
name: baike
allowed-tools: Bash(python3:*)
description: "从百度百科检索图书元数据。输入书名或词条名，返回书名、作者、出版社、ISBN、出版时间、简介和封面链接。"
---

# Baidu Baike Metadata

直接访问 `baike.baidu.com`，把图书词条整理成统一 JSON。适合在入库、补全元数据前快速核对中文书信息。

## Requirements

- Python 3.10+
- 可访问 `https://baike.baidu.com`

```bash
pip install -r requirements.txt
```

## Usage

```bash
<skill-installation-path>/scripts/baike_api.py search --title "三体"
```

参数：

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `--title` | string | 是 | 书名或百度百科词条名 |

## Response

```json
{
  "err": "ok",
  "data": {
    "source": "百度百科",
    "provider_key": "BaiduBaike",
    "query": {"title": "三体"},
    "count": 1,
    "books": [
      {
        "title": "三体",
        "authors": ["刘慈欣"],
        "publisher": "重庆出版社",
        "isbn": "9787536692930",
        "pubdate": "2008-01-01",
        "tags": [],
        "rating": null,
        "comments": "……",
        "cover_url": "https://bkimg.cdn.bcebos.com/...",
        "website": "https://baike.baidu.com/item/三体",
        "source": "百度百科",
        "provider_key": "BaiduBaike",
        "provider_value": "三体"
      }
    ]
  }
}
```

- `count` 为 0 表示没有匹配词条，`books` 为空数组。
- 请求失败返回 `err` 为 `httprequest.baike.failed`，退出码 1。
- 百度百科可能触发验证码或返回消歧义页，脚本会给出对应错误信息。
- `pubdate` 统一为 `YYYY-MM-DD`；百科只提供年份时补成 `YYYY-01-01`。
