---
name: pdf-minify
allowed-tools: Bash(python3:*)
description: "精简本地 PDF 文件：按页面渲染、缩放并重新编码，支持黑白/灰度、对比度与去噪处理、删除页面和检查嵌入图片。用户想减小扫描版或图片型 PDF 体积时使用。"
---

# PDF Minify

精简本地 PDF 文件，支持页面重采样、图像处理及有损或无损编码。处理会将页面栅格化，因此适用于扫描件和图片型 PDF。

## Requirements

- Python 3.10+
- PyMuPDF、Pillow、tqdm
- 可选：`opencv-python`，仅 `--inpaint` 需要；`jbig2enc` 命令可选，用于尝试更小的黑白编码

```bash
pip install -r <skill-installation-path>/requirements.txt
```

## Usage

```bash
# 默认按 150 DPI 渲染，输出到 ./output/document_minify.pdf
python3 <skill-installation-path>/scripts/pdf_minify_api.py document.pdf

# 黑白扫描件压缩；--output-dir 指定输出目录
python3 <skill-installation-path>/scripts/pdf_minify_api.py scan.pdf --bw --output-dir ./compressed

# 彩色页面转灰度，设置 JPEG/JPEG 2000 质量
python3 <skill-installation-path>/scripts/pdf_minify_api.py book.pdf --gray --quality 65

# 检查嵌入图片的编码、分辨率、尺寸和颜色模式，不生成压缩文件
python3 <skill-installation-path>/scripts/pdf_minify_api.py book.pdf --inspect

# 仅导出前 2 页处理预览，不生成 PDF
python3 <skill-installation-path>/scripts/pdf_minify_api.py book.pdf --bw --dry-run-pages 2
```

## Parameters

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `input_pdf` | path | 是 | 输入 PDF 文件 |
| `--inspect` | flag | 否 | 最多报告 5 种不同的嵌入图片信息，不生成压缩文件 |
| `--max-width` | int | 否 | 指定每页渲染目标宽度（像素），按比例缩放；未指定时通常按 150 DPI 渲染 |
| `--bw` | flag | 否 | 用 Otsu 阈值将页面转换为黑白二值图 |
| `--gray` | flag | 否 | 转换为灰度；中间灰阶占比低于 15% 的页面自动二值化 |
| `--auto` | flag | 否 | 基于直方图自动校正页面对比度 |
| `--quality` | int | 否 | 编码质量 1–100，默认 75；越低通常文件越小、有损痕迹越明显 |
| `--lossless` | flag | 否 | 使用可逆 JPEG 2000 编码；需要 Pillow 支持 JPEG 2000，可能增大文件 |
| `--max-brightness` | int | 否 | `--gray` 下将高于此亮度（0–255）的像素设为白色 |
| `--output-dir` | path | 否 | 输出目录，默认当前目录下的 `output` |
| `--dry-run-pages` | int | 否 | 只输出前 N 个保留页面的 PNG 预览；默认 0，即生成 PDF |
| `--skip-pages` | string | 否 | 跳过页面图像增强处理，逗号分隔的 1 起始页码，支持负数倒数；页面仍会重渲染和重新编码 |
| `--drop-pages` | string | 否 | 从输出中删除指定页面，格式同 `--skip-pages` |
| `--blur` | float | 否 | 处理前应用高斯模糊，默认 0 |
| `--dilate` | float | 否 | 加粗文字笔画，默认 0；支持 0.25 像素步进 |
| `--closing` | flag | 否 | 以超采样闭运算连接小断笔、填补细小缺口 |
| `--inpaint` | flag | 否 | 使用 OpenCV 检测并修复文字笔画小缺口，需要 `opencv-python` |
| `--dct-denoise` | int | 否 | 对包含 JPEG 图像的页面应用 3×3 中值滤波；范围 0–3，默认 0 |

`--bw` 与 `--gray` 互斥。`--max-brightness` 仅能与 `--gray` 配合使用。压缩结果始终另存，不覆盖输入文件。

## Response

成功时 stdout 输出单个 JSON 对象，处理日志位于 `data.messages`：

```json
{
  "err": "ok",
  "data": {
    "input_file": "/books/document.pdf",
    "source_size_bytes": 1234567,
    "output_file": "/workspace/output/document_minify.pdf",
    "output_size_bytes": 234567,
    "messages": ["Saved minified PDF: /workspace/output/document_minify.pdf"]
  }
}
```

`--inspect` 和 `--dry-run-pages` 不生成 PDF，`output_file` 与 `output_size_bytes` 为 `null`；检查信息或预览路径会出现在 `messages` 中。

- 输入不存在：`pdf.not_found`，退出码 `1`。
- PDF 无效：`pdf.invalid`，退出码 `1`。
- 命令行参数错误或参数值越界：`params.invalid`，退出码 `2`。
- 其他处理失败：`pdf-minify.failed`，退出码 `1`。
- 成功：`err` 为 `ok`，退出码 `0`。

## Notes

- 页面将被渲染为图像后重新生成 PDF；输出不保留可搜索文本、矢量内容、原始图层、批注、表单或数字签名。需要保留这些内容时，不要使用此工具。
- 默认有损压缩可能引入画质损失。建议先用 `--dry-run-pages` 查看预览，必要时提高质量、调整 `--max-width`，或使用 `--lossless`。
- `--skip-pages` 只跳过图像增强，不保留页面原始对象或编码。`--drop-pages` 会从结果中永久删除页面。
- 目录中已存在同名输出 PDF 或预览图片时会被覆盖；源 PDF 不会被覆盖。
- 只读取用户明确提供的文件，不访问网络或扫描目录。
- minifier 源自 MyBooks 项目的 `tools/pdf/minify_pdf.py` 及 `pdf_image_processor.py`，遵循 BSD 2-Clause；许可文本随 skill 提供。PyMuPDF 采用 AGPL 或商业许可，分发该 skill 或其依赖时请确认许可要求。
