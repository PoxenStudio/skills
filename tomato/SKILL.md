---
name: tomato
allowed-tools: Bash(python3:*)
description: "从番茄小说检索网络小说元数据：按书名搜索或按书籍 ID 查询，返回书名、作者、标签、连载状态、章节数、字数、简介和封面链接。"
---

# Tomato Novel Metadata

番茄小说的元数据源，对应 MyBooks 的 `TomatoNovel` provider。

## Requirements

- Python 3.10+
- 可访问 `https://fanqienovel.com` 和 `https://api-lf.fanqiesdk.com`
- 可选环境变量 `TOMATO_COOKIE`：遇到安全验证时传入浏览器 Cookie

```bash
pip install -r requirements.txt
```

`TOMATO_COOKIE` 可以传完整 Cookie，也可以只传 `install_id` 的值，脚本会自动补成 `install_id=...`。

## Usage

```bash
# 按书名搜索，默认给前两条结果补详情页
python3 <skill-installation-path>/scripts/tomato_api.py search --title "吞噬星空"

# 加上作者缩小范围，只返回一条
python3 <skill-installation-path>/scripts/tomato_api.py search \
  --title "吞噬星空" --author "封烟画眉" --limit 1

# 只看搜索结果，不抓详情页
python3 <skill-installation-path>/scripts/tomato_api.py search \
  --title "吞噬星空" --no-detail

# 按书籍 ID 查询
python3 <skill-installation-path>/scripts/tomato_api.py detail \
  --book-id 7682975630035536920
```

通用参数 `--verbose` 放在子命令前，调试日志输出到 stderr。

### search

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `--title` | string | 是 | 书名 |
| `--author` | string | 否 | 作者，与书名一起提交给搜索接口 |
| `--limit` | int | 否 | 返回数量，默认 2，最大 10 |
| `--no-detail` | flag | 否 | 不抓取详情页 |

默认给前两条结果抓详情页，补全标签、连载状态、章节数和字数。详情页请求失败不会让整次搜索失败，失败信息只写到 stderr。

### detail

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `--book-id` | string | 是 | 番茄小说书籍 ID，纯数字 |

## Response

```json
{
  "err": "ok",
  "data": {
    "source": "番茄小说",
    "provider_key": "TomatoNovel",
    "query": {
      "title": "吞噬星空",
      "author": ""
    },
    "count": 1,
    "books": [
      {
        "title": "穿越吞噬：开局百倍基因特殊生命",
        "authors": ["封烟画眉"],
        "publisher": "",
        "isbn": "",
        "pubdate": "",
        "tags": ["男频衍生", "衍生", "同人", "穿越", "开局"],
        "rating": 8.5,
        "comments": "本书又名……",
        "cover_url": "https://p3-novel-sign.byteimg.com/novel-pic/...",
        "website": "https://fanqienovel.com/page/7682975630035536920",
        "source": "番茄小说",
        "provider_key": "TomatoNovel",
        "provider_value": "7682975630035536920",
        "status": "连载中",
        "chapter_count": 198,
        "word_count": 499345
      }
    ]
  }
}
```

`detail` 返回结构相同，`query` 为 `{"book_id": "..."}`。

- `provider_value` 是番茄小说书籍 ID。
- `status` 为 `连载中` 或 `已完结`；识别不了时为空字符串。
- `chapter_count`、`word_count` 在未抓详情页时为 `null`。
- `rating` 来自搜索接口；只调 `detail` 时可能为 `null`。
- 番茄小说没有 ISBN、出版社和出版日期，对应字段返回空字符串，不要写入占位 ISBN。

## Notes

- 搜索接口会返回模糊结果，尤其书名不完整时。请结合标题和作者判断，不要默认第一条就是目标书。
- 搜索默认只补前两条详情页，避免一次请求过多页面。需要更多时用 `--limit` 配合多次查询。
- `--no-detail` 时封面来自搜索接口的缩略图 CDN，部分网络环境下可能无法直接下载；需要可用封面时保留默认的详情抓取。
- 详情页封面链接带签名，可能过期；要长期保存封面时在拿到结果后尽快下载。
- 搜索或详情返回 403/429 时，通常是触发安全验证。设置 `TOMATO_COOKIE` 后重试；只传 `install_id` 的值也可以。
- 搜索接口和页面结构都可能变动。解析失败时优先返回搜索接口的数据，详情字段为 `null`。
- 只读操作，不修改本地文件。
- 解析逻辑参考 Talebook 的 tomato 插件。
- 退出码：0 成功，1 请求或数据失败，2 参数错误。错误码为 `params.invalid`、`httprequest.tomato.failed`、`tomato.verify_required`、`tomato.not_found`、`tomato.failed`。
