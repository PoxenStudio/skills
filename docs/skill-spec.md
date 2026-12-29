# Skill 生成规范

本规范适用于 `PoxenStudio/skills` 仓库内新增或修改的 skill。验收标准不是"有一份说明文档"，而是 agent 能发现它、脚本能稳定执行、构建脚本能正常打包。

文中的"必须"是合并前要满足的硬要求；"建议"是默认做法，确有理由时可以例外，但要在 `SKILL.md` 的 Notes 里写清楚。

## 1. 目录结构

一个 skill 是一个独立目录，目录名就是 skill 标识。最小结构只有 `SKILL.md` 和 `manifest.json`，需要执行代码时再加 `scripts/`。

```text
<skill-name>/
├── SKILL.md              必须
├── manifest.json         必须
├── requirements.txt      有第三方依赖时
├── scripts/              有可执行逻辑时
│   └── <skill>_api.py
├── tests/                可选，复杂或易回归的 skill 建议有
├── references/           可选，按需加载的长文档
└── assets/               可选，模板、字体、示例数据
```

规则：

- 目录名、`manifest.json` 的 `skill_id`、`SKILL.md` frontmatter 的 `name` 三者必须一致。
- 命名用小写字母、数字和连字符，匹配 `^[a-z0-9][a-z0-9-]*$`。不要用下划线、空格或中文。
- 一个目录只放一个 skill，不要嵌套多个 skill。
- `docs/` 放仓库级文档，不会被打进 skill 压缩包；不要把 skill 的运行时依赖放到这里。
- 不要提交 `__pycache__/`、`.DS_Store`、`dist/` 和 `.zip`。

## 2. SKILL.md

### 2.1 Frontmatter

```yaml
---
name: epub
allowed-tools: Bash(python3:*)
description: "读写 EPUB 电子书：读取和写入元数据、按关键词查找与替换正文、替换封面。基于 ebooklib 实现。"
---
```

| 字段 | 必填 | 说明 |
|------|------|------|
| `name` | 是 | skill 标识，必须与目录名一致 |
| `description` | 是 | 做什么、什么时候用、数据源是什么；agent 主要靠它决定是否调用 |
| `allowed-tools` | 建议 | 有脚本时写 `Bash(python3:*)`；纯说明或纯 MCP 的 skill 可以省略 |
| `metadata` | 按需 | OpenClaw 权限声明，涉及环境变量、网络或文件读写时必须写，并与实际行为一致 |
| `homepage` | 按需 | 项目主页，如 `mybooks` |

写法要求：

- `description` 用中文写清楚"做什么 + 适用场景 + 数据源"，不要只写"很强大的工具"。有明确触发词时直接写出来。
- 含冒号的 `description` 用双引号包起来，避免 YAML 解析问题。
- 版本号只写在 `manifest.json`，不要在新 skill 的 frontmatter 里重复。`build.sh` 仅在缺少 manifest 时回退读取 `SKILL.md` 的 `version`。
- 不要把密钥、账号、cookie 写进 frontmatter 或正文。
- `metadata` 里的网络、文件、环境变量声明必须和脚本实际行为一致。示例可参考 `mybooks`。

### 2.2 正文结构

默认按下面的顺序组织：

1. 一级标题和一句话说明
2. `## Requirements`
3. `## Usage`
4. 命令与参数说明
5. `## Response`
6. `## Notes`

各部分要求：

- **Requirements**：Python 版本、可访问的站点、环境变量、系统依赖，以及安装命令。
- **Usage**：给出可直接复制的命令。统一写成 `python3 <skill-installation-path>/scripts/<skill>_api.py ...`，不要依赖脚本的可执行位，也不要写本机绝对路径。
- **参数说明**：用表格，列为 `参数 / 类型 / 必填 / 说明`。互斥参数、至少提供一个的参数要单独说明。
- **Response**：至少给一个成功返回的 JSON 示例，并写清楚错误码和退出码。字段含义不直观时补充说明。
- **Notes**：写副作用、破坏性操作、权限要求、网络限制、已知限制。会修改用户文件或远端数据的操作必须明确提示。

其他约定：

- 一个 skill 有多个能力时按能力分节，不要把所有参数堆在一个表格里。
- 正文控制在 500 行以内。超长的方法论、数据字典、案例移到 `references/` 或 `assets/`，并在 `SKILL.md` 里说明何时读取。
- 文中所有相对链接必须能打开。不要引用不存在的文件。
- 中文为主；命令、字段名、错误码保持英文。

## 3. manifest.json

固定使用这八个字段：

```json
{
  "skill_id": "epub",
  "name": "EPUB 电子书操作",
  "description": "基于 ebooklib 读写 EPUB 元数据、查找与替换正文、替换封面",
  "category": "文件操作",
  "version": "1.0.0",
  "author": "PoxenStudio",
  "publish_date": "2026-12-09",
  "repo_url": "https://github.com/PoxenStudio/skills",
  "license": "MIT",
}
```

| 字段 | 说明 |
|------|------|
| `skill_id` | 与目录名、frontmatter `name` 一致 |
| `name` | 面向人的名称，可以用中文 |
| `description` | 一句话摘要，含义与 `SKILL.md` 的 description 一致即可，不要求逐字相同 |
| `category` | 所属类别，必填，只能取 `找书`、`元数据`、`文件操作`、`藏书管理` 之一 |
| `version` | SemVer，版本唯一来源 |
| `author` | 仓库内 skill 填 `PoxenStudio`；引入上游 skill 时保留原作者 |
| `publish_date` | `YYYY-MM-DD`，首次发布日期；没有发版流程要求时不要每次修改都改它 |
| `repo_url` | 源码仓库地址；仓库内 skill 默认填本仓库 |
| `license` | MIT、GPL、BSD 等，与 `SKILL.md` 的 `metadata` 一致 |
| `link` | 可选的下载链接，如果提供将从指定链接下载 skill，而不是MyBooks服务器 |



`category` 类别说明：

| 类别 | 说明 | 示例 skill |
|------|------|-----------|
| `找书` | 检索并获取电子书下载资源 | `zlibrary`、`dushupai` |
| `元数据` | 检索图书或作者元数据，用于补全书籍信息 | `douban`、`baike`、`douban_author` |
| `文件操作` | 对电子书、音频、地图等文件做生成、转换或处理 | `epub`、`epub-creator`、`edge-tts` |
| `藏书管理` | 连接书库，管理书籍、阅读状态和书单 | `mybooks` |

- 文件必须是合法 UTF-8 JSON，不能有注释和尾随逗号。
- `description` 不要写换行，保持一行。
- `category` 只能填一个类别，不写多个，也不自行新增类别。

## 4. scripts

### 4.1 文件与入口

- 单一入口用 `scripts/<skill>_api.py`，多个子命令放在同一个文件里。
- 工具型或需要多个模块的 skill 可以用 `scripts/<skill>.py` 加辅助模块；面向非 API 的工具可以放 `tools/`。
- 文件以 `#!/usr/bin/env python3` 开头，Python 版本要求写进 `SKILL.md`，当前统一为 3.10+。
- 文档里的调用统一加 `python3`。如果希望直接执行脚本，必须 `chmod +x`，并在 README 或 Notes 里说明。

### 4.2 命令行

- 用 `argparse`，能力用子命令区分：`search`、`cover`、`metadata get` 等。
- 子命令用 `required=True`，必填参数显式声明；不要让 agent 猜默认行为。
- 脚本必须非交互：不调用 `input()`，不等待确认，不分页。
- 数值参数要设默认值和上限，例如 `--limit` 默认 2、最大 5。
- 会修改文件或远端数据的命令：
  - 批量或破坏性操作提供 `--dry-run`。
  - 需要落盘时提供 `--output`；默认原地修改的行为要在参数说明里写清楚。
- 可选的 `--verbose` 只向 stderr 输出调试日志，不污染 stdout。

### 4.3 输出协议

Stdout 只输出一个 JSON 对象，统一信封：

```json
{
  "err": "ok",
  "data": {}
}
```

失败时：

```json
{
  "err": "params.invalid",
  "msg": "至少提供 --title 或 --isbn"
}
```

硬性要求：

- 用 `json.dumps(payload, ensure_ascii=False, indent=2)` 输出。
- Stdout 除了这个 JSON 不能有其他内容；调试信息、进度、警告全部走 stderr。
- `err` 必须存在。成功固定为 `ok`，失败使用错误码。
- `msg` 可选，给人看的说明，不放堆栈、不泄露凭据。
- `data` 可选，放结构化结果；字段命名用小写蛇形。

错误码用点分隔的小写标识，推荐两种形式：

- `<domain>.<source>.<reason>`：如 `httprequest.baike.failed`
- `<domain>.<reason>`：如 `douban.blocked`、`epub.invalid`

常用错误码：

| 错误码 | 场景 | 退出码 |
|--------|------|--------|
| `params.invalid` | 参数缺失、互斥参数冲突、数值越界 | 2 |
| `httprequest.<source>.failed` | 上游请求失败、超时、解析失败 | 1 |
| `<domain>.not_found` | 目标资源不存在 | 1 |
| `<domain>.invalid` | 输入文件或数据格式不合法 | 1 |
| `<domain>.blocked` | 被目标站点拦截、验证码、风控 | 1 |
| `<domain>.failed` | 其他可预期的业务失败 | 1 |

退出码统一为：

- `0`：成功，stdout 是成功 JSON。
- `1`：运行时失败，包括上游失败、文件损坏、业务失败。
- `2`：参数错误。

异常处理要求：

- 预期内的错误捕获后输出错误 JSON，再 `sys.exit`。
- 不要让 Python traceback 直接打在 stdout。
- 未预期异常至少转成 `<domain>.failed`，同时把 traceback 写到 stderr，便于排查。

### 4.4 网络与文件

- 所有 HTTP 请求设置超时，通常 10–30 秒；检查状态码，限制重试次数。
- 需要抓取的站点要带正常 User-Agent，控制请求频率，不要并发轰炸。
- 环境变量统一加 skill 前缀，如 `MYBOOKS_HOST`、`OPENSTREET_MAP_HOST`。缺少必需变量时立即报错，说明缺哪个。
- 不在日志、错误信息、响应 JSON 中输出密码、cookie、token。
- 只读取用户明确给出的文件路径，不要自行扫描目录。
- 原地修改文件时先写临时文件再 `os.replace`，避免中途失败把原文件写坏。
- 覆盖已有文件必须是显式行为；批量写入提供 dry-run。

## 5. 依赖

- 优先标准库。能用标准库完成就不要新增依赖。
- 有第三方依赖时提供 `requirements.txt`，一行一个包，例如：

```text
requests>=2.31.0
beautifulsoup4>=4.12.0
lxml>=5.0.0
```

- 写最低可用版本，不要直接提交 `pip freeze` 的完整锁定结果。
- 依赖的内部接口不稳定时加主版本上限，例如 `EbookLib>=0.19,<0.20`。
- 系统级依赖（浏览器、字体、外部命令）写进 `SKILL.md` 的 Requirements，不要只写在代码注释里。
- 不要提交虚拟环境、`node_modules` 或打包后的依赖。

## 6. README 登记

新增 skill 必须在本仓库 `README.md` 的对应分类表格中登记：

| Skill | 说明 | 版本 |
|-------|------|------|
| epub | 读写 EPUB 元数据、查找与替换正文、替换封面，基于 ebooklib | 1.0.0 |

- Skill 列链接到对应目录下的 `SKILL.md`，使用相对路径，例如 `epub/SKILL.md`。
- 说明写能力和数据源，不写营销词。
- 版本必须与 `manifest.json` 一致。
- 需要环境变量的 skill，在表格下面补配置示例。
- 没有合适分类时新增 `### <分类名>` 和表格，不要硬塞进不相关的分类。

## 7. 版本与构建

版本号以 `manifest.json` 为准，按 SemVer 递增：

| 变更类型 | 版本位 | 例子 |
|----------|--------|------|
| 文档修正、bug 修复，接口不变 | PATCH | `1.0.0` → `1.0.1` |
| 新增子命令、参数或返回字段，保持兼容 | MINOR | `1.0.1` → `1.1.0` |
| 删除/重命名参数、改变默认行为或返回结构 | MAJOR | `1.1.0` → `2.0.0` |

构建：

```bash
./build.sh epub
./build.sh all
```

- 产物为 `dist/<skill>-<version>.zip`，版本从 manifest 读取。
- 打包会排除 `__pycache__` 和 `node_modules`；`dist/` 已被 `.gitignore` 忽略。
- 不要手工修改 `dist/` 里的文件，也不要提交 zip。
- 构建后检查压缩包内是否包含 `SKILL.md`、`manifest.json`、脚本和依赖文件。

## 8. 测试与验收

提交前至少完成以下检查：

| 检查项 | 做法 |
|--------|------|
| 语法 | `python3 -m py_compile scripts/<skill>_api.py` |
| 帮助 | 每个子命令执行 `--help`，确认参数和说明完整 |
| 成功路径 | 用真实或构造的输入跑通，stdout 能被 `json.loads` 解析 |
| 空结果 | 查不到数据时返回 `err=ok`、空数组或明确的业务错误 |
| 参数错误 | 缺参、互斥参数、越界值返回 `params.invalid` 和退出码 2 |
| 上游失败 | 断网、超时、404、验证码等返回对应错误码和退出码 1 |
| 文件修改 | 在副本上测试 `--dry-run`、`--output`、原地修改，确认失败时原文件不损坏 |
| 输出纪律 | 非 verbose 模式下 stderr 为空，stdout 只有 JSON |
| 一致性 | `SKILL.md`、`manifest.json`、README 的版本和命令一致 |
| 打包 | 执行 `./build.sh <skill>`，检查 zip 内容和版本号 |

复杂 skill 或容易回归的 skill 建议在 `tests/` 下补离线测试，参考 `mybooks/tests/test_mybooks_api_offline.py`。网络类 skill 的测试要控制请求量，避免反复请求真实站点。

## 9. 新建流程

1. 明确 skill 的触发场景、输入、输出、失败路径，以及它和相邻 skill 的边界。
2. 建目录，先写 `manifest.json`，确定 `skill_id`、`category` 和版本。
3. 实现脚本，先把 stdout JSON、错误码和退出码跑通。
4. 写 `SKILL.md`，补 Requirements、Usage、参数表、Response 和 Notes。
5. 在 README 对应分类登记。
6. 跑测试清单，执行 `./build.sh <skill>`，检查压缩包。
7. 最后检查有没有提交 `__pycache__`、`.DS_Store`、密钥和本机绝对路径。

## 10. 现有例外

以下 skill 的结构是历史形成的，不要求为了统一而重写；修改它们时保持原有调用方式，不要顺手改无关部分。

| Skill | 例外 |
|-------|------|
| `mybooks` | 使用 `<tool> '<json-args>'` 的单入口调用，不是子命令风格；frontmatter 用 `metadata` 声明环境变量、网络和文件权限 |
| `cangjie` | 引入的上游 skill，自带 schemas、methodology、templates 等目录，保留上游结构 |
| `openstreet-map` | 入口在 `tools/`，frontmatter 没有 `allowed-tools` |
| `wuming` | 以 MCP 工具为主、HTTP API 为备用；目录名 `wuming` 与 frontmatter `name: wuming-books` 不一致，属于历史遗留 |
| `epub` | 基于 ebooklib，写回会升级到 EPUB3；该行为已写入 Notes |

新 skill 不要模仿这些例外，除非它确实属于同一类场景，并在 `SKILL.md` 里说明原因。

## 11. 模板

### 11.1 SKILL.md

````markdown
---
name: example-skill
allowed-tools: Bash(python3:*)
description: "从示例站点检索图书元数据，支持按书名或 ISBN 查询，返回书名、作者、出版社和封面链接。"
---

# Example Metadata

一句话说明这个 skill 解决什么问题。

## Requirements

- Python 3.10+
- 可访问 `https://example.com`

```bash
pip install -r requirements.txt
```

## Usage

```bash
python3 <skill-installation-path>/scripts/example_api.py search --title "三体"
```

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `--title` | string | 否 | 书名 |
| `--isbn` | string | 否 | ISBN |

`--title` 与 `--isbn` 至少提供一个。

## Response

```json
{
  "err": "ok",
  "data": {
    "count": 1,
    "books": []
  }
}
```

- 无结果时 `count` 为 0，`books` 为空数组。
- 上游失败返回 `httprequest.example.failed`，退出码 1。
- 参数错误返回 `params.invalid`，退出码 2。

## Notes

- 只读操作，不修改本地文件。
````

### 11.2 manifest.json

```json
{
  "skill_id": "example-skill",
  "name": "Example 元数据",
  "description": "从示例站点检索图书元数据",
  "category": "元数据",
  "version": "1.0.0",
  "author": "PoxenStudio",
  "publish_date": "2026-12-11",
  "repo_url": "https://github.com/PoxenStudio/skills"
}
```

### 11.3 Python 入口

```python
#!/usr/bin/env python3
"""示例 skill 的命令行入口。"""

import argparse
import json
import sys


def emit(payload, code=0):
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    raise SystemExit(code)


def search(title, isbn):
    raise RuntimeError("尚未实现")


def main():
    parser = argparse.ArgumentParser(description="示例元数据检索")
    sub = parser.add_subparsers(dest="command", required=True)
    search_parser = sub.add_parser("search", help="按书名或 ISBN 检索")
    search_parser.add_argument("--title", default="", help="书名")
    search_parser.add_argument("--isbn", default="", help="ISBN")
    args = parser.parse_args()

    if args.command == "search":
        if not args.title and not args.isbn:
            emit({"err": "params.invalid", "msg": "至少提供 --title 或 --isbn"}, 2)
        try:
            books = search(args.title, args.isbn)
        except RuntimeError as exc:
            emit({"err": "httprequest.example.failed", "msg": str(exc)}, 1)
        emit({"err": "ok", "data": {"count": len(books), "books": books}})


if __name__ == "__main__":
    main()
```
