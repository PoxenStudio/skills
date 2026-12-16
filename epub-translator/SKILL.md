---
name: epub-translator
allowed-tools: Bash(python3:*)
metadata: {"openclaw":{"requires":{"bins":["python3"]},"permissions":{"network":{"required":false,"scope":"本 skill 不发起任何网络请求","protocols":[]},"filesystem":{"read":"用户指定的 EPUB 文件、translations JSON","write":"用户指定的输出 EPUB、segments JSON"}}}}
description: "翻译 EPUB 电子书：拆包提取正文段落，由 agent 翻译后回填译文并重新封包，保留原样式，支持段落级双语共存。"
---

# EPUB Translator

把本地 `.epub` 拆包、提取正文段落，交给 agent 翻译后再回填并重新封包。脚本不调用 LLM，不访问网络。

## Requirements

- Python 3.10+
- `EbookLib`、`lxml`

```bash
pip install -r requirements.txt
```

不需要配置任何环境变量。

## Usage

默认流程分三步：`extract` 提取段落 → agent 翻译 → `apply` 回填写回。

```bash
# 1. 查看元数据和可翻译段落规模
python3 <skill-installation-path>/scripts/epub_translator_api.py inspect --file book.epub

# 2. 提取待翻译段落
python3 <skill-installation-path>/scripts/epub_translator_api.py extract --file book.epub \
  --target-lang zh-CN --output segments.json

# 3. agent 根据 segments.json 生成 translations.json 后回填
python3 <skill-installation-path>/scripts/epub_translator_api.py apply --file book.epub \
  --translations translations.json --output book.zh-CN.epub

# 需要原文与译文对照时加 --bilingual
python3 <skill-installation-path>/scripts/epub_translator_api.py apply --file book.epub \
  --translations translations.json --output book.zh-CN.bilingual.epub --bilingual
```

通用参数 `--verbose` 放在子命令前，只向 stderr 输出调试日志。

### 翻译输入输出约定

`extract` 产出的 segments JSON：

```json
{
  "version": 1,
  "source_file": "/books/book.epub",
  "source_lang": "en",
  "target_lang": "zh-CN",
  "segments": [
    {
      "id": "OEBPS/Text/chapter1.xhtml#0",
      "doc": "OEBPS/Text/chapter1.xhtml",
      "tag": "p",
      "text": "He said ⟦b0⟧hello⟦/b0⟧ and ⟦b1⟧left⟦/b1⟧.",
      "source_hash": "sha1:...",
      "placeholders": [
        {"token": "b0", "kind": "pair", "tag": "em", "attrs": {"class": "hl"}},
        {"token": "b1", "kind": "pair", "tag": "a", "attrs": {"href": "#n1"}}
      ]
    }
  ]
}
```

agent 翻译时只改 `text`，`id` 和 `source_hash` 原样保留，占位符 `⟦b0⟧`、`⟦/b0⟧`、`⟦e0⟧` 原样保留，不增删、不改写、不调换配对。翻译结果写成 translations JSON：

```json
{
  "version": 1,
  "target_lang": "zh-CN",
  "segments": [
    {
      "id": "OEBPS/Text/chapter1.xhtml#0",
      "source_hash": "sha1:...",
      "text": "他说⟦b0⟧你好⟦/b0⟧，然后⟦b1⟧离开了⟦/b1⟧。"
    }
  ]
}
```

可以按章节或分批读取 segments 翻译，最后合并成一个 translations 文件。`apply` 默认只输出译文，替换原文块内容；传 `--bilingual` 时在每个原文块后插入对应译文块。

## Commands

### inspect

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `--file` | string | 是 | EPUB 文件路径 |

返回元数据、EPUB 版本、文档数、可翻译块数和字符数。

### extract

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `--file` | string | 是 | EPUB 文件路径 |
| `--target-lang` | string | 是 | 目标语言，如 `zh-CN` |
| `--source-lang` | string | 否 | 来源语言；缺省读元数据 `dc:language` |
| `--output` | string | 否 | segments JSON 输出路径；不传时放在 stdout 的 `data.segments` |

来源语言在参数和元数据里都读不到时报 `params.invalid`，需要显式传 `--source-lang`。

### apply

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `--file` | string | 是 | EPUB 文件路径 |
| `--translations` | string | 是 | translations JSON 路径 |
| `--target-lang` | string | 否 | 目标语言；缺省读 translations 文件里的 `target_lang` |
| `--bilingual` | flag | 否 | 段落级双语共存，默认只输出译文 |
| `--output` | string | 否 | 输出路径，默认 `<原文件名>.<target-lang>.epub` |
| `--overwrite` | flag | 否 | 输出文件已存在时允许覆盖 |
| `--dry-run` | flag | 否 | 只校验翻译文件与段落匹配情况，不写文件 |

输出路径不能与原文件相同。输出文件已存在且未传 `--overwrite` 时报参数错误。

## Response

成功返回统一信封 `{"err": "ok", "data": {...}}`。

`inspect` 示例：

```json
{
  "err": "ok",
  "data": {
    "file": "/books/book.epub",
    "opf": "OEBPS/content.opf",
    "version": "3.0",
    "documents": 12,
    "translatable_blocks": 320,
    "chars": 45678,
    "metadata": {
      "title": "Book",
      "authors": ["Author"],
      "language": "en",
      "version": "3.0"
    }
  }
}
```

`apply` 示例：

```json
{
  "err": "ok",
  "data": {
    "file": "/books/book.epub",
    "output": "/books/book.zh-CN.epub",
    "source_lang": "en",
    "target_lang": "zh-CN",
    "bilingual": false,
    "segments": 320,
    "applied": 320,
    "missing": 0,
    "degraded": [],
    "dry_run": false
  }
}
```

- `missing`：translations 中缺失的段落数，对应原文块保持不变。
- `degraded`：占位符不合法、降级为纯文本的段落 ID 列表，正常为空数组。可以修正 translations 后重跑 `apply`。
- `dry_run`：`--dry-run` 时为 `true`，不写输出文件。

错误码与退出码：

| 错误码 | 场景 | 退出码 |
|--------|------|--------|
| `params.invalid` | 参数缺失、语言格式非法、输出等于输入、输出已存在未加 `--overwrite` | 2 |
| `epub.not_found` | EPUB 文件不存在 | 1 |
| `epub.invalid` | EPUB 读取失败、结构不合法 | 1 |
| `epub.failed` | 写回失败等其他 EPUB 错误 | 1 |
| `translate.segments.invalid` | translations 文件格式错误、段落哈希不匹配 | 1 |
| `translate.failed` | 其他翻译流程错误 | 1 |

## Notes

- `apply` 会写新文件，默认不修改原 EPUB；默认输出路径为 `<原文件名>.<target-lang>.epub`，覆盖已有文件需要 `--overwrite`。
- 只替换块级元素内的文本，保留块级标签和 `class`、`style`、`id` 等属性；`<head>`、外部 CSS、`<style>`、字体、图片等非正文内容保持原样。未修改的 XHTML 按原始字节写回。
- 行内标签用占位符保留，回填时按原元素克隆属性；占位符被破坏时该段落降级为纯文本并记入 `degraded`。
- 双语模式下译文块克隆原文块属性和样式，去掉重复 `id` 并加 `lang` / `xml:lang`；表格单元格内用 `<br/>` 追加译文，不新增列；目录不重复生成条目，标题使用译文。
- 不翻译 `pre`、`code`、`script`、`style`、`svg`、`math` 及纯数字/符号块；`ruby` 译文保留外壳并移除 `rt`/`rp`。
- `alt`、`title` 等属性不翻译；元数据只把 `dc:language` 更新为目标语言，不改书名、作者、简介。
- 基于 ebooklib 写回：固定输出 EPUB3，EPUB2 输入会被升级；`nav.xhtml` 和 NCX 会按目录重新生成，导航里的额外自定义内容可能丢失；只保留 manifest 登记的条目，不支持 DRM。
- 脚本不访问网络、不调用 LLM；翻译质量与分批方式由调用方 agent 控制。
