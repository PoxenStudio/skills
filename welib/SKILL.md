---
name: welib
allowed-tools: Bash(python3:*)
metadata: {"clawdbot":{},"openclaw":{"requires":{"bins":["python3"]},"permissions":{"network":{"required":true,"scope":"https://welib.gl/ 搜索、登录、账户和电子书下载","protocols":["https"]},"filesystem":{"read":"不读取本地数据","write":"仅 download 写入 --output 指定的电子书文件"},"environment":{"optional":["WELIB_EMAIL","WELIB_PASSWORD","WELIB_COOKIES","WELIB_ENTRY_URL"]}}}}
description: "登录 https://welib.gl/，按标题、作者、ISBN 或 32 位 MD5 搜索书籍，并安全下载到本地。遇到 hCaptcha 时使用浏览器登录后提供 WELIB_COOKIES。"
---

# WeLib 书籍搜索与下载

独立 Python 命令行技能。支持 WeLib 登录、常用搜索条件、MD5 精确查询和流式下载。

## Requirements

- Python 3.10+
- `requests>=2.31.0`
- `beautifulsoup4>=4.12.0`

```bash
pip install -r <skill-installation-path>/requirements.txt
```

## Credentials

任选一种：

```bash
export WELIB_EMAIL="you@example.com"
export WELIB_PASSWORD="your_password"
```

或从浏览器开发者工具复制当前 WeLib 会话 Cookie：

```bash
export WELIB_COOKIES="session=value; other=value"
# 或 JSON：{"session":"value","other":"value"}
```

可选 `WELIB_ENTRY_URL`（默认 `https://welib.gl/`）。凭据只从环境变量读取，不写入文件、不输出日志。

WeLib 会出现 hCaptcha。密码登录遇到 CAPTCHA 时会返回 `accounts.captcha_required`；此时请在真实浏览器中完成登录并导出 Cookie。

## Usage

```bash
python3 <skill-installation-path>/scripts/welib_api.py health
python3 <skill-installation-path>/scripts/welib_api.py login
python3 <skill-installation-path>/scripts/welib_api.py profile
python3 <skill-installation-path>/scripts/welib_api.py search --query "The Time Machine"
python3 <skill-installation-path>/scripts/welib_api.py search --title "The Time Machine" --author "H. G. Wells"
python3 <skill-installation-path>/scripts/welib_api.py search --isbn "9781596871753"
python3 <skill-installation-path>/scripts/welib_api.py search --md5 "982ef6c76d15f9136625322ff98e40e6"
python3 <skill-installation-path>/scripts/welib_api.py download --book-token "<token>" --output ./book.epub
```

搜索参数包括 `--query`、`--title`、`--author`、`--isbn`、`--md5`、`--language`、`--extension`、`--year-from`、`--year-to`、`--order`、`--page` 和 `--limit`。

成功响应统一为：

```json
{"err":"ok","data":{}}
```

失败响应统一为：

```json
{"err":"accounts.captcha_required","msg":"..."}
```

## Safety

- 不接受非 32 位十六进制 MD5。
- 下载前拒绝已存在的目标文件，除非 `--overwrite`。
- 流式下载到同目录临时文件并原子替换。
- 下载链接必须为 HTTPS；拒绝私网、环回、link-local 地址和重定向到登录页。
