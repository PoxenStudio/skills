---
name: pdf
allowed-tools: Bash(python3:*)
description: "读取和写入 PDF 元数据，检查页面尺寸、嵌入图片格式与 DPI，并将指定页面导出为 JPEG 或 PNG。基于 PyMuPDF 实现。"
---

# PDF Tools

使用本地 Python 脚本读取和写入 PDF 元数据、检查 PDF 和指定页面的基本信息，并把页面渲染为 JPEG 或 PNG 图片。

## Requirements

- Python 3.10+
- PyMuPDF

```bash
pip install -r <skill-installation-path>/requirements.txt
```

## Usage

```bash
# 查看 PDF 基本信息和前 10 页（文件不足 10 页时查看全部）
python3 <skill-installation-path>/scripts/pdf_api.py info --file document.pdf

# 查看指定页，支持单页、逗号分隔页码和闭区间
python3 <skill-installation-path>/scripts/pdf_api.py info --file document.pdf --pages 1,3-5

# 读取元数据
python3 <skill-installation-path>/scripts/pdf_api.py metadata get --file document.pdf

# 更新选中的元数据字段，默认另存为 document_updated.pdf
python3 <skill-installation-path>/scripts/pdf_api.py metadata set --file document.pdf \
  --title "示例文档" --author "作者" --subject "主题" --keywords "PDF,示例"

# 只导出指定页；默认前 10 页、PNG、150 DPI
python3 <skill-installation-path>/scripts/pdf_api.py pages export --file document.pdf \
  --pages 1,3-5 --format jpeg --dpi 300 --output-dir ./document-pages
```

可选参数 `--verbose` 放在命令组之前（如 `pdf_api.py --verbose info ...`），仅向 stderr 输出调试信息。

## Commands

### info

读取文件大小、PDF 版本、加密状态、标准元数据和指定页的信息。每页包括宽高（PDF points）、旋转角度、页面字体及其编码，以及页面上显示的嵌入图片信息：格式、像素尺寸、颜色空间、每分量位数、X/Y DPI、对象大小和页面坐标。

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `--file` | string | 是 | PDF 文件路径 |
| `--pages` | string | 否 | 1 起始页码，支持 `1,3-5`；默认前 10 页，超过总页数时自动截短 |

### metadata get

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `--file` | string | 是 | PDF 文件路径 |

### metadata set

只更新传入的字段，保留其余已有元数据。至少需要提供一个元数据字段。默认写入与源文件同目录的 `<文件名>_updated.pdf`，不会改动源文件；传入 `--output` 可指定输出文件。若明确把源文件本身传给 `--output`，会原子替换该文件。

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `--file` | string | 是 | PDF 文件路径 |
| `--title` | string | 否 | 标题 |
| `--author` | string | 否 | 作者 |
| `--subject` | string | 否 | 主题 |
| `--keywords` | string | 否 | 关键词字符串 |
| `--creator` | string | 否 | 创建应用 |
| `--producer` | string | 否 | PDF 生成程序 |
| `--creation-date` | string | 否 | 创建日期，按 PDF 日期格式提供，如 `D:20260101120000+08'00'` |
| `--mod-date` | string | 否 | 修改日期，格式同上 |
| `--output` | string | 否 | 输出路径；默认 `<文件名>_updated.pdf`。指定已存在的目标文件会替换该文件 |

### pages export

将每个选中页完整渲染为图片。输出文件名为 `page-0001.png` 等；默认输出目录为 PDF 同目录下的 `<文件名>_pages`。同名导出文件会被覆盖。

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `--file` | string | 是 | PDF 文件路径 |
| `--pages` | string | 否 | 页码选择，支持 `1,3-5`；默认前 10 页，超过总页数时自动截短 |
| `--format` | string | 否 | `png` 或 `jpeg`，默认 `png`；JPEG 文件扩展名为 `.jpg` |
| `--dpi` | integer | 否 | 渲染分辨率，默认 `150`，范围 `1–1200` |
| `--output-dir` | string | 否 | 输出目录，默认 `<文件名>_pages` |

页码从 1 开始。显式页码必须在 PDF 页数范围内，不允许重复页码、空项或倒序范围。

## Response

成功时 stdout 只输出一个 JSON 对象：

```json
{
  "err": "ok",
  "data": {
    "file": "/books/document.pdf",
    "size_bytes": 123456,
    "page_count": 2,
    "pdf_version": "PDF 1.7",
    "encryption": null,
    "metadata": {
      "format": "PDF 1.7",
      "encryption": null,
      "title": "示例文档",
      "author": "作者",
      "subject": "",
      "keywords": "",
      "creator": "",
      "producer": "",
      "creation_date": "",
      "mod_date": "",
      "trapped": ""
    },
    "pages": [
      {
        "page": 1,
        "width_points": 612,
        "height_points": 792,
        "rotation": 0,
        "fonts": [
          {
            "xref": 4,
            "extension": "n/a",
            "type": "Type1",
            "basefont": "Helvetica",
            "resource_name": "helv",
            "encoding": "WinAnsiEncoding",
            "referencer": 0
          }
        ],
        "images": [
          {
            "xref": 5,
            "format": "jpeg",
            "width": 1200,
            "height": 800,
            "colorspace": "DeviceRGB",
            "color_components": 3,
            "bits_per_component": 8,
            "xres": 300,
            "yres": 300,
            "size_bytes": 45678,
            "bbox": [72, 100, 372, 300]
          }
        ]
      }
    ]
  }
}
```

`xres`/`yres` 是嵌入图片资源报告的分辨率；`pages export --dpi` 控制重新渲染整页时的输出分辨率，二者含义不同。行内图片或无法解析出对象引用的图片，其 `format` 为 `null`。

错误也以 JSON 返回，格式为 `{"err":"params.invalid","msg":"..."}`。退出码：`0` 成功，`1` PDF 文件/处理失败，`2` 参数错误。错误码包括 `params.invalid`、`pdf.not_found`、`pdf.invalid` 和 `pdf.failed`。

## Notes

- 脚本只读取用户明确提供的 PDF，不访问网络或扫描目录。
- `metadata get/set` 操作 PDF 标准 Info 元数据，不读取或编辑独立的 XMP 元数据流。
- `metadata set` 会重写 PDF；若文件含数字签名，修改后签名可能失效。
- PDF 没有一个适用于所有文本的文件级字符编码；不同字体可能使用不同编码。本工具报告每页字体编码，不推断统一的 PDF 文本编码。
- `info` 按页列出字体及其 `encoding`，一个页面可能使用多种字体编码。
- 图像信息仅涵盖页面上显示的嵌入图像；矢量图形和文字由 PDF 页面的完整渲染保留，但不会作为单独的嵌入图像列出。
- 受密码保护的 PDF 当前不支持解密或密码输入。
- PyMuPDF 采用 AGPL 或商业许可；在分发该 skill 或其依赖时，请先确认适用的许可要求。
