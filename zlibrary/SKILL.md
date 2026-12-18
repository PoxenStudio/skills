---
name: zlibrary
allowed-tools: Bash(python3:*)
metadata: {"clawdbot":{},"openclaw":{"requires":{"bins":["python3"]},"permissions":{"network":{"required":true,"scope":"zlib.ch 入口及其跳转到的 Z-Library 镜像域、电子书下载与封面 CDN","protocols":["https"]},"filesystem":{"read":"仅 upload / upload-cover 读取用户明确给出的电子书与封面文件","write":"仅 download 写入 --output 指定的电子书文件"},"environment":{"optional":["ZLIBRARY_EMAIL","ZLIBRARY_PASSWORD","ZLIBRARY_REMIX_USERID","ZLIBRARY_REMIX_USERKEY","ZLIBRARY_BSRV","ZLIBRARY_COOKIES","ZLIBRARY_ENTRY_URL","ZLIBRARY_DNS_MODE"]}}}}
description: "独立访问 Z-Library：搜索并下载电子书到本地，上传本地电子书为草稿、编辑元数据/封面、确认发布，并可查看草稿箱与已上传审核状态。"
---

# Z-Library 独立搜书下载与上传

独立命令行技能，直接访问 Z-Library：搜索书目、下载电子书到本地文件、把本地电子书上传为草稿
（可改元数据/封面），确认后提交发布，并查看账号的草稿箱与已上传状态。

## Requirements

- Python 3.10+
- `requests>=2.31.0`、`beautifulsoup4>=4.12.0`

```bash
pip install -r requirements.txt
```

- 可访问 `https://zlib.ch/` 及其跳转后的 Z-Library 镜像域、下载/封面 CDN（仅 HTTPS）
- **上传、查看草稿箱/已上传必须提供 Z-Library 账号登录信息**；搜索/下载可尝试游客模式，但很多
  入口要求登录，建议始终配置账号
- 账号环境变量（任选一种）：
  - 邮箱 + 密码：`ZLIBRARY_EMAIL`、`ZLIBRARY_PASSWORD`（每次运行会登录换取会话，不落盘）
  - remix Cookie：`ZLIBRARY_REMIX_USERID`、`ZLIBRARY_REMIX_USERKEY`（可选 `ZLIBRARY_BSRV`）
  - 原始 Cookie：`ZLIBRARY_COOKIES`（JSON 对象或 `name=value; name2=value2` 字符串）
- 其他可选环境变量：
  - `ZLIBRARY_ENTRY_URL`：入口地址，默认 `https://zlib.ch/`
  - `ZLIBRARY_DNS_MODE`：`auto`（默认，系统 DNS 失败/被污染时 DoH）/ `system` / `doh`

```bash
export ZLIBRARY_EMAIL="you@example.com"
export ZLIBRARY_PASSWORD="your_password"
# 或者使用 Cookie：
# export ZLIBRARY_REMIX_USERID="..."
# export ZLIBRARY_REMIX_USERKEY="..."
```

> **安全提示**：凭据只通过环境变量传入，不要写入共享/全局配置文件；工具不会打印或保存密码、
> `remix_userkey`、`bsrv` 或 Cookie 原值。建议使用会话级环境变量或专用密钥管理工具。

## 权限与网络声明

- **网络访问**：只访问 `ZLIBRARY_ENTRY_URL`（默认 `https://zlib.ch/`）跳转到的 Z-Library 站点及其
  下载/封面 CDN，只使用 HTTPS；支持通过 DoH 解析被污染的系统 DNS。
- **本地文件读取**：仅 `upload`（电子书文件）与 `upload-cover`（封面图片）读取用户明确给出路径的文件；
  agent **不得**自行挑选或扫描本地文件。
- **本地文件写入**：仅 `download` 写入 `--output` 指定路径（先写 `.part-<pid>` 临时文件再原子替换；
  已有文件默认拒绝，须显式 `--overwrite`）。
- **会修改远端数据的操作**：`upload` / `upload-save` / `upload-cover` / `upload-confirm` /
  `upload-discard` 会修改 Z-Library 账号下的临时书目/公开库；`upload-confirm` 是**公开发布**，
  必须获得用户明确同意后才可执行。

## Usage

```bash
python3 <skill-installation-path>/scripts/zlibrary_api.py <command> [options]
```

全局 `--verbose`（放在子命令前）把调试日志输出到 stderr；stdout 只输出一个 JSON 对象。
全局 `--timeout` 可设置网络超时秒数（5–120，默认 30）。

常用流程：

```bash
# 入口/域名健康检查与账号额度
python3 <skill-installation-path>/scripts/zlibrary_api.py health
python3 <skill-installation-path>/scripts/zlibrary_api.py profile

# 搜索 → 拿 book_token → 下载到本地
python3 <skill-installation-path>/scripts/zlibrary_api.py search -q "The Time Machine" --extension epub
python3 <skill-installation-path>/scripts/zlibrary_api.py download --book-token <token> --output ./the-time-machine.epub

# 上传草稿（不发布）→ 改元数据/封面 → 用户确认后发布
python3 <skill-installation-path>/scripts/zlibrary_api.py upload --file /path/to/book.epub
python3 <skill-installation-path>/scripts/zlibrary_api.py upload-save --id 25189852 --title "书名" --author "作者"
python3 <skill-installation-path>/scripts/zlibrary_api.py upload-cover --id 25189852 --file /path/to/cover.jpg
python3 <skill-installation-path>/scripts/zlibrary_api.py upload-confirm --id 25189852 --confirm-publish
python3 <skill-installation-path>/scripts/zlibrary_api.py upload-discard --id 25189852

# 查看当前账号的草稿箱 / 已上传及审核状态
python3 <skill-installation-path>/scripts/zlibrary_api.py uploads
python3 <skill-installation-path>/scripts/zlibrary_api.py uploaded
```

### health

测试入口跳转、最终 origin 与 EAPI 是否可用，返回跳转链、DNS 模式和耗时。无额外参数。

### profile

查看当前登录账号的邮箱、会员状态与下载额度。需要账号登录信息。

### search

搜索 Z-Library。优先 EAPI，不可用时回退 HTML 搜索页。返回的 `book_token` 供 `download` 使用。

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `-q`, `--query` | string | 是 | 书名、作者或 ISBN 关键词 |
| `--page` | int | 否 | 页码，1–100，默认 1 |
| `--limit` | int | 否 | 每页条数，1–50，默认 20 |
| `--language` | string | 否 | 语言代码，可重复，如 `zh`、`en`、`ja` |
| `--extension` | string | 否 | 格式过滤，可重复，如 `epub`、`pdf`、`mobi` |
| `--year-from` | int | 否 | 起始年份，0–2200 |
| `--year-to` | int | 否 | 结束年份，0–2200 |
| `--order` | string | 否 | 排序：`newest` / `oldest` / `largest` / `smallest` |
| `--exact` | flag | 否 | 精确匹配 |

### download

把 `search` 返回的书同步下载到本地文件（流式写入，校验类型与大小上限）。

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `--book-token` | string | 是 | `search` 返回的 `book_token` |
| `--output` | string | 是 | 输出电子书路径，父目录不存在时自动创建 |
| `--overwrite` | flag | 否 | 输出文件已存在时允许覆盖（默认拒绝） |
| `--max-mb` | int | 否 | 下载大小上限（MB），1–4096，默认 512 |

### uploads

查看当前账号的 Z-Library 草稿箱（解析 `/book-add` 页面内嵌的临时书目列表）。无额外参数。

### uploaded

查看当前账号的已上传列表与审核状态（`accepted` 已通过 / `declined` 被拒绝 / `pending` 待审核）
及公开页链接。无额外参数。

### upload

把本地电子书上传为 Z-Library **临时书目草稿**（不自动发布）。只读取用户明确给出的文件。

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `--file` | string | 是 | 电子书路径；允许 pdf/fb2/epub/lit/mobi/djvu/djv/txt/rtf/azw/azw3/cbz |

返回草稿 `id` 与自动提取的元数据；后续用 `upload-save` 修改，或 `upload-confirm` /
`upload-discard`。单文件上限 1 GB。

### upload-save

修改草稿元数据；只传需要修改的字段，其余字段保持草稿当前值。修改后 `title` 与 `author`
不能为空。

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `--id` | string | 是 | 草稿 id（来自 `upload` / `uploads`） |
| `--title` | string | 否 | 书名 |
| `--author` | string | 否 | 作者 |
| `--publisher` | string | 否 | 出版社 |
| `--series` | string | 否 | 丛书 |
| `--volume` | string | 否 | 卷 |
| `--edition` | string | 否 | 版本 |
| `--year` | string | 否 | 年份 |
| `--pages` | string | 否 | 页数 |
| `--language` | string | 否 | 语言 |
| `--isbn` | string | 否 | ISBN，逗号分隔 |
| `--categories` | string | 否 | 分类，逗号分隔 |
| `--description` | string | 否 | 简介 |
| `--adult` / `--no-adult` | flag | 否 | 是否成人内容 |

### upload-cover

为草稿上传自定义封面。只读取用户明确给出的图片文件（jpg/jpeg/png/webp，≤ 8 MB）。

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `--id` | string | 是 | 草稿 id |
| `--file` | string | 是 | 封面图片路径 |

### upload-confirm

**公开发布草稿**：站点异步审核/发布，提交后不会立即公开，也没有撤销接口。必须先向用户展示
草稿信息并取得用户明确同意，且显式传入 `--confirm-publish`。

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `--id` | string | 是 | 草稿 id |
| `--confirm-publish` | flag | 是 | 显式确认要发布；不传会以 `params.invalid` 拒绝 |
| `--content-type` | string | 否 | 内容类型，默认 `book` |

### upload-discard

放弃并删除上传草稿（站点上的临时书目一并删除，不会发布）。

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `--id` | string | 是 | 草稿 id |

## Response

成功统一返回 `{"err": "ok", "data": {...}}`。

搜索结果示例（裁剪）：

```json
{
  "err": "ok",
  "data": {
    "books": [
      {
        "book_token": "eyJpZCI6IjEyMyIsImhhc2giOiJhYmMiLCJ0aXRsZSI6IlQifQ",
        "title": "The Time Machine",
        "author": "H. G. Wells",
        "year": "2004",
        "publisher": "",
        "language": "english",
        "extension": "epub",
        "size": "159 KB",
        "cover": "https://..."
      }
    ],
    "page": 1,
    "total_pages": 3,
    "total_items": 25,
    "source": "eapi"
  }
}
```

下载成功示例：

```json
{
  "err": "ok",
  "data": {
    "path": "/path/to/the-time-machine.epub",
    "size": 162730,
    "extension": "epub",
    "title": "The Time Machine"
  }
}
```

上传草稿示例（裁剪）：

```json
{
  "err": "ok",
  "data": {
    "id": "25189852",
    "title": "The Time Machine",
    "author": "H. G. Wells",
    "extension": "epub",
    "filesize": "159 KB",
    "status": "metadata-fetched",
    "content_type": "book"
  }
}
```

草稿箱/已上传示例（裁剪）：

```json
{
  "err": "ok",
  "data": {
    "drafts": [
      {"id": "25189852", "title": "The Time Machine", "author": "H. G. Wells",
       "extension": "epub", "status": "metadata-fetched"}
    ],
    "count": 1
  }
}
```

```json
{
  "err": "ok",
  "data": {
    "uploaded": [
      {"id": "129552261", "title": "The Time Machine", "author": "H. G. Wells",
       "extension": "epub", "filesize": "159 KB", "status": "accepted",
       "url": "https://.../book/qPMVx2k4Kr/the-time-machine.html"}
    ],
    "count": 1
  }
}
```

错误与退出码：

| 错误码 | 场景 | 退出码 |
|--------|------|--------|
| `params.invalid` | 参数缺失/越界、本地文件路径/扩展名非法、`upload-save` 未传字段、发布缺 `--confirm-publish` | 2 |
| `output.exists` | `download` 输出文件已存在且未传 `--overwrite` | 1 |
| `accounts.missing` | 未配置账号或缺少可用登录凭据 | 1 |
| `accounts.login_failed` | 邮箱/密码或 Cookie 登录失败 | 1 |
| `accounts.session_expired` | 会话失效/需要登录 | 1 |
| `entry.unreachable` / `entry.http` / `entry.too_many_redirects` | 入口跳转失败 | 1 |
| `dns.unreachable` / `dns.private` | DNS/DoH 解析失败或指向私网 | 1 |
| `challenge.unsupported` | 入口 JS 挑战无法识别 | 1 |
| `eapi.http` / `eapi.rejected` | EAPI 请求/服务端拒绝 | 1 |
| `search.http` / `search.parse` | HTML 搜索失败或页面结构变化 | 1 |
| `download.http` / `download.html` / `download.no_link` / `download.too_large` / `download.limit` | 下载失败/超限/额度不足 | 1 |
| `upload.invalid` / `upload.too_large` / `upload.auth` / `upload.rejected` / `upload.http` | 上传失败或参数不合法 | 1 |
| `zlibrary.failed` | 未预期异常（traceback 在 stderr） | 1 |

## Notes

- **独立运行**：所有 Z-Library 请求由本脚本直接发出，不依赖其他服务。
- **搜索/下载优先 EAPI**：账号登录时 EAPI 不可用会回退 HTML 搜索与 `/dl/` 下载；游客模式在部分
  入口可能被要求登录或受 IP 限额限制。
- **上传默认只存草稿**：`upload` 只创建 Z-Library 临时书目，不会公开。未发布草稿留在站点账号下
  （约 30 天后自动清理），可用 `uploads` 查看。
- **发布是公开且异步的**：`upload-confirm` 提交后站点异步审核/发布，通常需数分钟到数十分钟，
  提交成功不代表立即可见，也没有撤销接口。**必须**先获得用户明确同意后才能调用；只上传公版书
  或用户拥有分发权利的文件。
- **下载为同步流式**：写入 `--output` 时应确保磁盘空间足够；文件已存在需显式 `--overwrite`。
- **草稿箱/已上传解析**依赖 Z-Library 当前网页 HTML 结构（`/book-add` 的 `window.bookList`、
  `/users/uploads` 的 `.resItemBoxBooks` 与 `moderated_*` 标记）；站点改版时可能需要更新脚本。
- **凭据**：仅从环境变量读取，不写入磁盘、不写日志；工具不提供多账号切换。
- **Z-Library 为第三方站点**：可用性、账号条款与内容合规性由使用者自行负责；请遵守当地法律与
  版权要求。
