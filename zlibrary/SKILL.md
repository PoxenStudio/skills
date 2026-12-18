---
name: zlibrary
allowed-tools: Bash(python3:*)
metadata: {"clawdbot":{},"openclaw":{"requires":{"bins":["python3"],"env":["MYBOOKS_HOST","MYBOOKS_USER","MYBOOKS_PASSWORD"]},"permissions":{"network":{"required":true,"scope":"仅访问用户配置的 MYBOOKS_HOST（由 MyBooks 的 zlibrary 外置工具再访问 Z-Library）","protocols":["http","https"]},"filesystem":{"read":"仅 upload / upload-cover 读取用户明确给出的电子书与封面文件","write":"none"}}}}
description: "通过 MyBooks 的 zlibrary 外置工具搜索 Z-Library、下载并入库电子书，以及把本地电子书上传为 Z-Library 草稿并确认发布。支持查看工具配置与入口健康、号池账号额度、下载队列进度与取消，以及上传草稿的元数据编辑、封面、放弃和发布（需管理员权限）。"
---

# Z-Library 搜书入库与上传

本 skill 是 MyBooks 外置工具 `zlibrary` 的 REST 客户端，用于让 agent 搜索 Z-Library、
把选中的书下载入库，以及把用户明确给出的电子书上传为 Z-Library 草稿（默认不发布）。
所有操作都需要 MyBooks 管理员账号，并且 MyBooks 已安装并启用 `zlibrary` 外置工具。

## Requirements

- Python 3.10+
- `requests>=2.31.0`

```bash
pip install -r requirements.txt
```

- 可访问用户自己配置的 `MYBOOKS_HOST`
- MyBooks 管理员账号，并已安装/启用 **zlibrary 外置工具 0.4.0 或更高版本**
  （上传相关子命令依赖 0.4.0 的 `upload` 路由；0.3.1 只有搜索/下载/号池路由）
- 下载使用 Z-Library 的号池或游客模式；**上传必须有已登录的 Z-Library 号池账号**，
  游客不能上传。账号在 MyBooks 工具页（工具设置/账号区）配置
- 上传草稿前，电子书文件由用户明确给出路径；agent 不得自行挑选或扫描本地文件

环境变量：

```bash
export MYBOOKS_HOST="http://127.0.0.1:8082"
export MYBOOKS_USER="admin"
export MYBOOKS_PASSWORD="your_password"
export MYBOOKS_SSL_VERIFY="false"   # 如服务器使用自签名证书，设为 false
# 明文 http 仅允许回环/内网地址（如 192.168.x.x）；公网地址必须用 https
# 确需对非内网地址使用明文 http 时：export MYBOOKS_ALLOW_INSECURE_HTTP="true"
```

> **安全提示**：请勿将凭据写入共享或全局配置文件（如 `~/.openclaw/.env`），以避免凭据被其他
> agent 或进程意外读取。建议通过会话级环境变量或专用密钥管理工具传入凭据。

## 权限与网络声明

- **网络访问（必需）**：本 skill 只访问用户配置的 `MYBOOKS_HOST`，不直接访问 Z-Library 或其他第三方
  站点；搜索/下载/上传请求由 MyBooks 的 `zlibrary` 外置工具在服务端完成。凭据只以表单形式 POST 到
  `MYBOOKS_HOST/api/user/sign_in`，登录请求不跟随重定向。
- **管理员权限**：zlibrary 外置工具的所有路由都要求管理员登录态。
- **本地文件读取**：只有 `upload`（电子书文件）和 `upload-cover`（封面图片）会读取用户明确给出路径的
  文件并发送到 `MYBOOKS_HOST`；agent **不得**自行挑选文件上传。
- **本地文件写入**：无（下载由 MyBooks 服务端直接入库，不落本地路径）。
- **会修改数据的操作**：`download`（下载并入库到 MyBooks 书库）；`upload` / `upload-save` /
  `upload-cover` / `upload-confirm` / `upload-discard`（在 Z-Library 账号下创建/修改/发布/删除
  临时书目）。`upload-confirm` 是**公开发布**，必须由用户明确决定后才可执行。

## Usage

```bash
python3 <skill-installation-path>/scripts/zlibrary_api.py <command> [options]
```

全局 `--verbose` 放在子命令前，只向 stderr 输出调试日志；stdout 只输出一个 JSON 对象。

常用流程：

```bash
# 查看工具配置 / 入口健康 / 号池账号
python3 <skill-installation-path>/scripts/zlibrary_api.py config
python3 <skill-installation-path>/scripts/zlibrary_api.py health
python3 <skill-installation-path>/scripts/zlibrary_api.py accounts

# 搜索 → 取 book_token → 下载入库（异步任务）
python3 <skill-installation-path>/scripts/zlibrary_api.py search -q "The Time Machine" --extension epub
python3 <skill-installation-path>/scripts/zlibrary_api.py download --book-token a1b2c3d4e5f60718
python3 <skill-installation-path>/scripts/zlibrary_api.py progress

# 上传本地电子书为草稿（不发布）→ 修改元数据/封面 → 需要发布时由用户明确确认
python3 <skill-installation-path>/scripts/zlibrary_api.py upload --file /path/to/book.epub
python3 <skill-installation-path>/scripts/zlibrary_api.py upload-save --token <token> --title "书名" --author "作者"
python3 <skill-installation-path>/scripts/zlibrary_api.py upload-cover --token <token> --file /path/to/cover.jpg
python3 <skill-installation-path>/scripts/zlibrary_api.py upload-confirm --token <token> --confirm-publish --rights-confirmed
python3 <skill-installation-path>/scripts/zlibrary_api.py upload-discard --token <token>
```

### config

读取 zlibrary 工具配置与公开设置（账号敏感字段由服务端掩码）。无额外参数。

### health

探测入口跳转、最终域名和 EAPI 是否可用，返回跳转链与 DNS/DoH 信息。无额外参数。

### accounts

列出号池账号的掩码信息、状态、额度与服务端尝试统计（只读，不会刷新额度）。
无额外参数；需要刷新额度请在 MyBooks 工具页操作。

### search

搜索 Z-Library。结果里的 `book_token` 是后续 `download` 使用的服务端缓存 token。

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `-q`, `--query` | string | 是 | 书名、作者或 ISBN 关键词 |
| `--page` | int | 否 | 页码，1–100，默认 1 |
| `--language` | string | 否 | 语言代码，可重复，如 `zh`、`en`、`ja` |
| `--extension` | string | 否 | 格式过滤，可重复，如 `epub`、`pdf`、`mobi` |
| `--year-from` | int | 否 | 起始年份，0–2200 |
| `--year-to` | int | 否 | 结束年份，0–2200 |
| `--order` | string | 否 | 排序：`newest` / `oldest` / `largest` / `smallest` |
| `--exact` | flag | 否 | 精确匹配 |

### download

把搜索结果下载并自动入库到 MyBooks 书库（服务端异步任务，返回 `job_id`）。

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `--book-token` | string | 是 | `search` 返回的 `book_token` |
| `--account-id` | string | 否 | 指定号池账号 id（默认自动轮换） |

### progress

查看下载/入库任务列表与进度。无额外参数。

### cancel

取消指定的下载任务（不传 `--job-id` 时服务端会取消全部，本 skill 强制要求指定）。

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `--job-id` | string | 是 | `download` 返回的 `job_id` |

### uploads

列出当前 MyBooks 进程内存里的上传草稿（已发布/已放弃的草稿不在列表）。无额外参数。

### upload

把本地电子书上传为 Z-Library **临时书目草稿**（不自动发布）。只读取用户明确给出的文件。

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `--file` | string | 是 | 用户明确给出的电子书路径；允许 pdf/fb2/epub/lit/mobi/djvu/djv/txt/rtf/azw/azw3/cbz |
| `--account-id` | string | 否 | 指定号池账号 id（上传不消耗下载额度，额度耗尽的账号也可用） |

单文件上限由 MyBooks 服务端配置（默认 300 MB，可通过 `ZLIBRARY_UPLOAD_MAX_MB` 调整，站点上限 1 GB）。
返回 `token` 与草稿元数据（自动从文件提取，可缺省后用 `upload-save` 修改）。

### upload-save

修改草稿元数据；只传需要修改的字段，其余字段保持草稿当前值。修改后的草稿最终
`title` 与 `author` 不能为空。

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `--token` | string | 是 | `upload` 返回的草稿 token |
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

为草稿上传自定义封面。只读取用户明确给出的图片文件。

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `--token` | string | 是 | `upload` 返回的草稿 token |
| `--file` | string | 是 | 封面图片路径（jpg/jpeg/png/webp，建议 ≤ 8 MB） |

### upload-confirm

**公开发布草稿**：确认后站点异步审核/发布，提交后不会立即公开，也没有撤销接口。
必须先向用户展示草稿信息并获得用户明确同意，且同时传入两个确认开关。

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `--token` | string | 是 | `upload` 返回的草稿 token |
| `--confirm-publish` | flag | 是 | 显式确认要发布；不传会以 `params.invalid` 拒绝 |
| `--rights-confirmed` | flag | 是 | 确认你有权分发这本书（公版或自有版权）；不传会以 `params.invalid` 拒绝 |

### upload-discard

放弃并删除上传草稿（站点上的临时书目一并删除，不会发布）。

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `--token` | string | 是 | `upload` 返回的草稿 token |

## Response

成功统一返回 `{"err": "ok", "data": {...}}`（服务端有提示时带 `msg`）。

搜索结果示例（裁剪）：

```json
{
  "err": "ok",
  "data": {
    "books": [
      {
        "book_token": "a1b2c3d4e5f60718",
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
    "source": "eapi",
    "origin": "https://..."
  }
}
```

下载入队示例：

```json
{
  "err": "ok",
  "data": {"job_id": "a1b2c3d4e5f60718", "queued": false},
  "msg": "下载任务已加入队列"
}
```

上传草稿示例（裁剪）：

```json
{
  "err": "ok",
  "data": {
    "token": "a1b2c3d4e5f60718",
    "draft": {
      "token": "a1b2c3d4e5f60718",
      "status": "draft",
      "title": "The Time Machine",
      "author": "H. G. Wells",
      "publisher": "",
      "series": "",
      "volume": "",
      "edition": "",
      "year": "2004",
      "pages": "0",
      "language": "english",
      "isbn": "",
      "categories": [],
      "description": "",
      "adult": false,
      "content_type": "book",
      "extension": "epub",
      "filesize": 162730,
      "filesize_string": "159 KB",
      "cover": "https://...",
      "status": "metadata-fetched",
      "href": "/book/xxxx/the-time-machine.html",
      "created_at": 1797580000.0
    }
  },
  "msg": "草稿已创建（尚未发布）"
}
```

确认发布示例：

```json
{
  "err": "ok",
  "data": {
    "token": "a1b2c3d4e5f60718",
    "status": "submitted",
    "href": "/book/xxxx/the-time-machine.html"
  }
}
```

错误与退出码：

| 错误码 | 场景 | 退出码 |
|--------|------|--------|
| `params.invalid` | 参数缺失/越界、环境变量缺失、本地文件不存在或不支持扩展名、发布缺确认开关 | 2 |
| `params.missing` | 服务端缺少必填参数（如未选文件） | 2 |
| `httprequest.mybooks.failed` | 连接 MyBooks 失败或返回非 JSON | 1 |
| `httprequest.mybooks.login_failed` | MyBooks 登录失败 | 1 |
| `user.need_login` | 登录态失效（自动重登录后仍失败） | 1 |
| `permission` | 账号不是管理员或无权限 | 1 |
| `accounts.none` / `accounts.invalid` / `accounts.exhausted` | 没有可用的 Z-Library 号池账号 | 1 |
| `upload.invalid` | 扩展名不支持、空文件或元数据不合法 | 1 |
| `upload.too_large` | 文件/封面超过服务端上限 | 1 |
| `upload.auth` | Z-Library 账号登录态无效 | 1 |
| `upload.rejected` | Z-Library 拒绝了上传请求（如文件重复） | 1 |
| `upload.not_found` | 草稿不存在、已提交或过期 | 1 |
| `upload.confirm_required` / `upload.rights_required` | 发布缺少服务端确认标记 | 1 |
| `upload.http` | 上传请求网络/响应异常 | 1 |
| `entry.unreachable` / `entry.http` / `challenge.unsupported` / `eapi.http` / `search.http` / `search.parse` / `download.*` | 服务端访问 Z-Library 或下载失败 | 1 |
| `task.limit` / `task.not_running` | 下载队列已满 / 没有可取消的任务 | 1 |
| `zlibrary.failed` | 未预期异常（traceback 在 stderr） | 1 |

## Notes

- **下载是异步的**：`download` 成功后只是入队，需用 `progress` 查看 `status`/`progress`/`book_id`；
  下载完成后 MyBooks 会自动 `import_file` 入库，临时目录会被清理。下载也可能通过号池额度或游客限额失败。
- **上传默认只存草稿**：`upload` 只创建 Z-Library 临时书目，不会公开。草稿 token 与临时书目/账号的映射
  保存在 MyBooks 进程内存中（最多 50 个、24 小时过期）；重启 MyBooks 后未发布草稿仍留在站点账号的
  临时书目里（约 30 天自动过期），但 `uploads` 不再列出。
- **发布是公开且异步的**：`upload-confirm` 会将书提交到 Z-Library 公开库，站点异步审核/发布（通常需数分钟
  到数十分钟），submit 成功不代表立即公开，也没有撤销接口。**必须**先获得用户明确同意后才能调用，
  且应同时传入 `--confirm-publish` 与 `--rights-confirmed`。只上传公版书或用户拥有分发权利的文件。
- **文件限制**：电子书格式见 `upload`；封面仅 jpg/jpeg/png/webp；服务端默认单文件上限 300 MB
  （可由 `ZLIBRARY_UPLOAD_MAX_MB` 调整）。下载大小上限由工具设置 `max_mb` 决定（默认 200 MB）。
- **凭据边界**：`MYBOOKS_USER` / `MYBOOKS_PASSWORD` 只发送到 `MYBOOKS_HOST` 的 `/api/user/sign_in`；
  本 skill 不读取、不保存 Z-Library 账号密码，号池由 MyBooks 服务端管理。
- **Z-Library 为第三方站点**：可用性、账号条款与内容合规性由使用者自行负责；多账号轮换可能违反站点条款。
- 本 skill 只通过 MyBooks 的 `zlibrary` 外置工具工作，不直接解析/访问 Z-Library；若工具未安装或版本低于
  0.4.0，`upload` 相关命令会返回 `params.invalid`/404 类错误，请先在 MyBooks 管理端安装并重启服务。
