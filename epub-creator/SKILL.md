---
name: epub-creator
allowed-tools: Bash(python3:*)
metadata: {"openclaw":{"requires":{"bins":["python3"]},"permissions":{"network":{"required":false,"scope":"本 skill 不发起任何网络请求","protocols":[]},"filesystem":{"read":"用户指定的 JSON 项目文件、Markdown/HTML 内容文件、封面图片、CSS 文件","write":"用户指定的输出 EPUB 文件"}}}}
description: "将 agent 指定的内容生成 EPUB 电子书，支持元数据、封面图、样式表、Markdown 分章和 HTML 章节。"
---

# EPUB Creator

把 agent 准备的内容生成 EPUB 文件。支持 JSON 项目文件和 Markdown 文件两种入口，可设置元数据、封面图、CSS 和章节目录。脚本不访问网络。

## Requirements

- Python 3.10+
- `EbookLib`、`lxml`、`Markdown`

```bash
pip install -r requirements.txt
```

不需要配置任何环境变量。

## Usage

### 方式一：JSON 项目文件

适合章节较多、元数据完整或混用 Markdown 与 HTML 的场景。agent 把内容和配置写进 JSON，调用一次命令生成 EPUB。

```bash
python3 <skill-installation-path>/scripts/epub_creator_api.py create \
  --project book.json
```

项目文件示例：

```json
{
  "metadata": {
    "title": "书名",
    "authors": ["作者"],
    "language": "zh-CN",
    "publisher": "出版社",
    "date": "2026-12-17",
    "description": "内容简介",
    "tags": ["小说", "示例"],
    "identifier": "urn:uuid:12345678"
  },
  "cover": "cover.jpg",
  "css": "style.css",
  "output": "book.epub",
  "chapters": [
    {
      "title": "第一章 起风",
      "content": "# 第一章 起风\n\n正文内容，支持 **Markdown**。",
      "format": "markdown"
    },
    {
      "title": "第二章 回信",
      "content_file": "chapters/chapter2.html",
      "format": "html"
    }
  ]
}
```

字段说明：

| 字段 | 必填 | 说明 |
|------|------|------|
| `metadata.title` | 是 | 书名 |
| `metadata.authors` | 否 | 作者，字符串或字符串数组 |
| `metadata.language` | 否 | 语言，默认 `zh-CN` |
| `metadata.publisher` | 否 | 出版社 |
| `metadata.date` | 否 | 出版日期 |
| `metadata.description` | 否 | 内容简介 |
| `metadata.tags` | 否 | 标签，字符串或字符串数组 |
| `metadata.identifier` | 否 | 唯一标识，缺省生成 `urn:uuid:...` |
| `cover` | 否 | 封面图片路径，支持 JPG/PNG/GIF/WEBP/SVG |
| `css` | 否 | 自定义样式表路径，会链接到每个章节 |
| `output` | 否 | 输出 EPUB 路径；命令行 `--output` 可覆盖，两处都没有时报错 |
| `chapters` | 是 | 非空章节数组 |
| `chapters[].title` | 是 | 章节标题，用于目录和自动追加的 `<h1>` |
| `chapters[].content` | 二选一 | 章节正文，默认按 Markdown 解析 |
| `chapters[].content_file` | 二选一 | 章节正文文件路径；`.html`/`.htm`/`.xhtml` 默认按 HTML，其余默认按 Markdown |
| `chapters[].format` | 否 | 显式指定 `markdown` 或 `html` |

项目文件里的 `cover`、`css`、`output`、`content_file` 相对路径按项目文件所在目录解析；命令行传入的 `--output`、`--cover`、`--css` 相对当前工作目录解析。

### 方式二：Markdown 文件分章

适合 agent 直接把一篇 Markdown 拆成多章。

```bash
python3 <skill-installation-path>/scripts/epub_creator_api.py create \
  --content book.md \
  --title "书名" \
  --author "作者" \
  --output book.epub \
  --cover cover.jpg \
  --css style.css
```

分章规则：

- 默认按一级标题 `# ` 分章，可用 `--split-level` 指定 1 到 6 级标题。
- 围栏代码块（```` ``` ```` 或 `~~~`）里的 `#` 不会被当成标题。
- 第一个匹配标题之前的内容会成为独立章节：存在匹配标题时标题为「前言」（中文）或 `Preface`（其他语言）；完全没有匹配标题时整篇作为单章，标题使用书名。
- 标题里的 Markdown 行内标记会去掉后作为章节标题和目录项，标题行本身转换成章节正文的 `<h1>`。
- 正文默认按 Markdown 转成 XHTML，支持表格、脚注、围栏代码块等扩展语法。

## Commands

### create

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `--project` | string | 二选一 | JSON 项目文件路径 |
| `--content` | string | 二选一 | Markdown 内容文件路径 |
| `--title` | string | Markdown 模式必填 | 书名 |
| `--author` | string | 否 | 作者，可重复传入 |
| `--language` | string | 否 | 语言，默认 `zh-CN` |
| `--publisher` | string | 否 | 出版社 |
| `--date` | string | 否 | 出版日期 |
| `--identifier` | string | 否 | 唯一标识，缺省生成 `urn:uuid:...` |
| `--description` | string | 否 | 内容简介 |
| `--tag` | string | 否 | 标签，可重复传入 |
| `--cover` | string | 否 | 封面图片路径 |
| `--css` | string | 否 | 自定义 CSS 文件路径 |
| `--split-level` | int | 否 | Markdown 分章标题级别，默认 1 |
| `--output` | string | 否 | 输出 EPUB 路径；项目模式缺省读项目文件里的 `output`，Markdown 模式必填 |
| `--overwrite` | flag | 否 | 输出文件已存在时允许覆盖 |

项目模式只支持 `--project`、`--output`、`--cover`、`--css`、`--overwrite`，传其他元数据参数会报 `params.invalid`。全局 `--verbose` 放在子命令前，只向 stderr 输出调试日志。

输出路径不能与输入文件相同；输出文件已存在且未传 `--overwrite` 时报参数错误。

## Response

成功返回统一信封 `{"err": "ok", "data": {...}}`：

```json
{
  "err": "ok",
  "data": {
    "output": "/books/book.epub",
    "title": "书名",
    "authors": ["作者"],
    "language": "zh-CN",
    "identifier": "urn:uuid:12345678",
    "chapters": 2,
    "chapter_titles": ["第一章 起风", "第二章 回信"],
    "cover": {
      "href": "cover.jpg",
      "media_type": "image/jpeg",
      "size": 12345
    },
    "css": "style.css",
    "size": 45678
  }
}
```

没有封面或 CSS 时 `cover`、`css` 为 `null`。

错误码与退出码：

| 错误码 | 场景 | 退出码 |
|--------|------|--------|
| `params.invalid` | 参数缺失或冲突、语言/分章级别非法、项目模式传了不支持的参数、输出路径冲突或已存在未加 `--overwrite` | 2 |
| `epub.not_found` | 项目文件、内容文件、封面或 CSS 文件不存在 | 1 |
| `epub.invalid` | 项目 JSON 结构错误、缺少必填字段、章节内容为空、封面格式无法识别 | 1 |
| `epub.failed` | 写回失败等其他 EPUB 错误 | 1 |

## Notes

- 输出固定为 EPUB 3.0，包含 `mimetype`、`META-INF/container.xml`、OPF、NCX、nav 和章节 XHTML。
- 章节正文如果已经包含 `<h1>`（Markdown 标题或 HTML 里的 h1），不会再自动追加章节标题；否则会在正文前补一个 `<h1>章节标题</h1>`。
- HTML 章节支持片段或完整 HTML 文档；完整文档会提取 `<body>` 内容写入章节。
- 封面按图片字节识别实际格式，文件名扩展名不一致时会自动使用正确扩展名；封面图登记为 `cover-image`，并生成封面页。
- 每个章节都会链接 `style.css`（传入 CSS 时），CSS 文件原样写入 EPUB。
- 目录、NCX 和 nav 按章节顺序生成，章节标题即目录标题。
- 所有文本输入按 UTF-8 读取；脚本不访问网络，不依赖任何环境变量。
