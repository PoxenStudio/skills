---
name: epub
allowed-tools: Bash(python3:*)
description: "读写 EPUB 电子书：读取和写入元数据（含 mybooks 批注/漂流瓶扩展检测）、按关键词查找与替换正文、替换封面。基于 ebooklib 实现。"
---

# EPUB Tools

对本地 `.epub` 文件做元数据读写、正文查找替换和封面替换，不依赖 calibre。

## Requirements

- Python 3.10+
- `ebooklib`（会连带安装 `lxml`、`six`）

```bash
pip install -r requirements.txt
```

## Usage

```bash
# 读取元数据
python3 <skill-installation-path>/scripts/epub_api.py metadata get --file book.epub

# 写入元数据，只传需要修改的字段
python3 <skill-installation-path>/scripts/epub_api.py metadata set --file book.epub \
  --title "三体" --author "刘慈欣" --publisher "重庆出版社" \
  --language zh-CN --date 2008-01-01 \
  --identifier "urn:isbn:9787536692930" \
  --description "……" --tag 科幻 --tag 小说

# 查找正文
python3 <skill-installation-path>/scripts/epub_api.py text search --file book.epub --query "三体"

# 替换正文：--dry-run 只统计，--output 另存
python3 <skill-installation-path>/scripts/epub_api.py text replace --file book.epub \
  --query "旧文本" --with "新文本" --dry-run
python3 <skill-installation-path>/scripts/epub_api.py text replace --file book.epub \
  --query "旧文本" --with "新文本" --output new.epub

# 替换封面
python3 <skill-installation-path>/scripts/epub_api.py cover set --file book.epub --image cover.png
```

通用参数 `--verbose` 放在子命令前，用于向 stderr 输出调试日志。

## Commands

### metadata get

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `--file` | string | 是 | EPUB 文件路径 |

返回书名、作者、出版社、语言、日期、标识、简介、标签、修改时间、版本、封面信息，以及检测到的扩展列表 `extensions`（含 mybooks 批注、漂流瓶扩展时给出 `name`、`label`、`count`）。

### metadata set

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `--file` | string | 是 | EPUB 文件路径 |
| `--title` | string | 否 | 书名 |
| `--author` | string | 否 | 作者，可重复传多个 |
| `--publisher` | string | 否 | 出版社 |
| `--language` | string | 否 | 语言，如 `zh-CN` |
| `--date` | string | 否 | 出版日期 |
| `--identifier` | string | 否 | 唯一标识，如 `urn:isbn:...` |
| `--description` | string | 否 | 内容简介 |
| `--tag` | string | 否 | 标签，可重复传多个 |
| `--output` | string | 否 | 另存路径，默认原地修改 |

至少传一个元数据字段。`--author` 和 `--tag` 会整体替换原有列表。

### text search

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `--file` | string | 是 | EPUB 文件路径 |
| `--query` | string | 是 | 查找文本 |
| `--ignore-case` | flag | 否 | 忽略大小写 |
| `--max-snippets` | int | 否 | 每个文件的上下文条数，默认 3 |

### text replace

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `--file` | string | 是 | EPUB 文件路径 |
| `--query` | string | 是 | 待替换文本 |
| `--with` | string | 是 | 替换后的文本 |
| `--regex` | flag | 否 | 把 `--query` 当作正则，`--with` 支持 `\1` 反向引用 |
| `--ignore-case` | flag | 否 | 忽略大小写 |
| `--dry-run` | flag | 否 | 只统计，不写入 |
| `--output` | string | 否 | 另存路径，默认原地修改 |

### cover set

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `--file` | string | 是 | EPUB 文件路径 |
| `--image` | string | 是 | 新封面图片，支持 JPG/PNG/GIF/WEBP/SVG |
| `--output` | string | 否 | 另存路径，默认原地修改 |

## Response

```json
{
  "err": "ok",
  "data": {
    "file": "/books/book.epub",
    "opf": "OEBPS/content.opf",
    "documents": 42,
    "metadata": {
      "title": "三体",
      "titles": ["三体"],
      "authors": ["刘慈欣"],
      "publisher": "重庆出版社",
      "language": "zh-CN",
      "date": "2008-01-01",
      "identifier": "urn:isbn:9787536692930",
      "identifiers": [{"id": "bookid", "value": "urn:isbn:9787536692930"}],
      "description": "……",
      "tags": ["科幻"],
      "modified": "2026-12-09T12:00:00Z",
      "version": "3.0",
      "cover": {
        "href": "OEBPS/Images/cover.jpg",
        "media_type": "image/jpeg",
        "size": 123456
      },
      "extensions": [
        {"name": "annotations", "label": "批注", "count": 5},
        {"name": "bottles", "label": "漂流瓶", "count": 3}
      ]
    }
  }
}
```

`extensions` 为空数组表示未检测到扩展。

正文查找返回：

```json
{
  "err": "ok",
  "data": {
    "file": "/books/book.epub",
    "query": "三体",
    "ignore_case": false,
    "matched_files": 1,
    "match_count": 2,
    "matches": [
      {
        "file": "OEBPS/Text/chapter1.xhtml",
        "count": 2,
        "snippets": ["……三体……"]
      }
    ]
  }
}
```

正文替换返回：

```json
{
  "err": "ok",
  "data": {
    "file": "/books/book.epub",
    "query": "旧文本",
    "replacement": "新文本",
    "dry_run": false,
    "matched_files": 1,
    "replaced": 2,
    "matches": [{"file": "OEBPS/Text/chapter1.xhtml", "count": 2}],
    "output": "/books/new.epub"
  }
}
```

封面替换返回：

```json
{
  "err": "ok",
  "data": {
    "file": "/books/book.epub",
    "cover": {
      "href": "OEBPS/Images/cover.png",
      "media_type": "image/png",
      "size": 98765,
      "added": false
    },
    "output": "/books/book.epub"
  }
}
```

## Notes

- 扩展检测读取 `mybooks/social.json` 的 `annotations`/`bottles` 数量，缺失时回退到 `mybooks/extension.json` 的 `stats`；任一数量大于 0 才在 `extensions` 中列出。
- 查找和替换只处理正文 XHTML，排除 `nav`；自动跳过 `<script>`、`<style>` 内容。被标签拆开的词（如 `三<em>体</em>`）不会匹配。
- 写回时保留原 OPF 所在目录；未改动的 XHTML 按原始字节写回，不套用 ebooklib 的章节模板。OPF 位于压缩包根目录的 EPUB 会被整理到 `EPUB/` 目录。
- `nav.xhtml` 和 NCX 会由 ebooklib 根据目录重新生成，导航里的额外自定义内容可能丢失。
- ebooklib 写回时固定输出 EPUB3（`version="3.0"`），EPUB2 输入也会被升级；原 `<meta name="cover">` 会转成 `properties="cover-image"`。
- 只保留 manifest 中登记的条目，未登记文件（DRM 加密信息、签名等）不会保留，不要用于带 DRM 的书籍。
- `--author` 会清空旧作者及其 `refines` 信息（role、file-as）后重建。
- 封面扩展名变化时会同步更新 manifest 与正文中的图片引用。
- 退出码：0 成功，1 EPUB 处理失败，2 参数错误。错误码为 `params.invalid`、`epub.not_found`、`epub.invalid`、`epub.failed`。
