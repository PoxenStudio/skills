---
name: douban_author
allowed-tools: Bash(python3:*)
description: "按作者名查询豆瓣作者信息，并下载作者头像。返回作者 ID、豆瓣链接、姓名、属性、简介和头像链接，头像可保存到本地。"
---

# Douban Author

按作者名搜索豆瓣作者页，解析姓名、属性（性别、出生日期、职业等）、简介和头像链接，并支持下载头像。被 `sec.douban.com` 的工作量证明验证拦截时会自动求解。

## Requirements

- Python 3.10+
- 可访问 `https://search.douban.com`、`https://book.douban.com`、`https://sec.douban.com` 和豆瓣图片域名

```bash
pip install -r requirements.txt
```

## Usage

```bash
# 查询作者信息
<skill-installation-path>/scripts/douban_author_api.py info --name "刘慈欣"

# 下载作者头像
<skill-installation-path>/scripts/douban_author_api.py avatar --name "刘慈欣" --output-dir ./avatars
```

参数：

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `--name` | string | 是 | 作者名 |
| `--output-dir` | string | 否 | 头像保存目录，默认 `avatars` |

## Info Response

```json
{
  "err": "ok",
  "data": {
    "query": {"name": "刘慈欣"},
    "author": {
      "id": "601612",
      "name": "刘慈欣",
      "url": "https://book.douban.com/author/601612/",
      "avatar_url": "https://img9.doubanio.com/view/personage/l/public/...",
      "properties": {
        "性别": "男",
        "出生日期": "1963-06-23",
        "职业": "作者"
      },
      "bio": "刘慈欣，中国科幻小说作家……"
    }
  }
}
```

## Avatar Response

```json
{
  "err": "ok",
  "data": {
    "query": {"name": "刘慈欣"},
    "author": {
      "id": "601612",
      "name": "刘慈欣",
      "url": "https://book.douban.com/author/601612/",
      "avatar_url": "https://img9.doubanio.com/view/personage/l/public/..."
    },
    "avatar": {
      "url": "https://img9.doubanio.com/view/personage/l/public/...",
      "path": "avatars/601612.jpg"
    }
  }
}
```

- 作者搜索结果的首项必须是作者页；首项为图书或其他页面时返回 `err` 为 `douban.author.not_found`。
- 头像按作者 ID 保存为 `<id>.<ext>`，已存在时直接复用。
- 默认头像或没有头像时返回 `err` 为 `douban.author.no_avatar`。
- 搜索过于频繁返回 `err` 为 `douban.blocked`。
- 其他请求或解析失败返回 `err` 为 `httprequest.douban_author.failed`。
