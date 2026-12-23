# MyBooks Skills

本仓库是 [MyBooks](https://github.com/PoxenStudio/mybooks) 生态下的 agent skills 集合，用于书库管理、图书元数据检索和阅读相关操作。

## MyBooks 生态

- **[MyBooks](https://github.com/PoxenStudio/mybooks)**：个人书库管理系统，负责电子书与实体书的存储、分类、搜索、元数据管理和阅读进度管理。
- **[MyReader](https://github.com/PoxenStudio/MyReader)**：与 MyBooks 深度绑定的电子书阅读器，用于阅读 MyBooks 书库中的书籍。
- **[MyNexus](https://github.com/PoxenStudio/MyNexus)**：你的阅读搭子。
- **[MyNovel2EPUB](https://github.com/PoxenStudio/MyNovel2EPUB)**：专注于将本地或者电子书库MyBooks上的文本小说。
- **[pdftools](https://github.com/PoxenStudio/pdftools)**：PDF 转 EPUB 转换等PDF处理工具。
- **[Koreader plugin](https://github.com/PoxenStudio/mybooks-koreader-plugin)**：MyBooks KoReader 插件, 用于与 Koreader 集成。
- **[MyDict](https://github.com/PoxenStudio/mydict)**：MyBooks 词典服务, 用于在 MyReader 中使用字典, 可以自定义词典。
- **[MyMoments](https://github.com/PoxenStudio/MyMoments)**：家庭记事服务。
- **[MyBrowser](https://github.com/PoxenStudio/MyBrowser)**：基于Chromium定制的MyBrowser 浏览器

## Skills

### 书库操作

| Skill | 说明 | 版本 |
|-------|------|------|
| [mybooks](mybooks/SKILL.md) | 连接 MyBooks 书库，搜索/管理书籍、更新元数据、管理阅读状态和书单、上传电子书、TTS 有声书等 | 1.1.0 |

使用 `mybooks` 前需要配置：

```bash
export MYBOOKS_HOST="http://127.0.0.1:8082"
export MYBOOKS_USER="admin"
export MYBOOKS_PASSWORD="your_password"
```

### 电子书获取

| Skill | 说明 | 版本 |
|-------|------|------|
| [zlibrary](zlibrary/SKILL.md) | 独立访问 Z-Library：搜索并下载电子书到本地，上传电子书草稿、编辑元数据/封面并确认发布，查看草稿箱与已上传状态 | 1.0.0 |
| [dushupai](dushupai/SKILL.md) | 从读书派检索电子书，获取网盘链接并把城通网盘分享链接解析为下载直链 | 1.0.0 |
| [ctfiles](ctfiles/SKILL.md) | 查询城通网盘分享文件信息并使用分享访问码下载到本地，不支持账号登录 | 1.0.0 |

使用 `zlibrary` 前需要配置 Z-Library 账号（邮箱密码或 remix Cookie）：

```bash
export ZLIBRARY_EMAIL="you@example.com"
export ZLIBRARY_PASSWORD="your_password"
# 或者：export ZLIBRARY_REMIX_USERID="..." ZLIBRARY_REMIX_USERKEY="..."
```

### 电子书处理

| Skill | 说明 | 版本 |
|-------|------|------|
| [epub](epub/SKILL.md) | 读写 EPUB 元数据、查找与替换正文、替换封面，基于 ebooklib | 1.0.0 |
| [epub-translator](epub-translator/SKILL.md) | 拆包提取 EPUB 正文段落，由 agent 翻译后回填译文并重新封包，保留原样式，支持段落级双语共存 | 1.0.0 |
| [epub-creator](epub-creator/SKILL.md) | 将 agent 指定的内容生成 EPUB，支持 JSON 项目文件或 Markdown 分章，可配置元数据、封面图、CSS 和章节目录 | 1.0.0 |
| [pdf](pdf/SKILL.md) | 读取和写入 PDF 元数据，检查页面与嵌入图片信息，并将指定页面导出为 JPEG/PNG | 1.0.0 |
| [pdf-minify](pdf-minify/SKILL.md) | 通过页面渲染、缩放、图像处理与重新编码来精简扫描版和图片型 PDF | 1.0.0 |

### 语音合成

| Skill | 说明 | 版本 |
|-------|------|------|
| [edge-tts](edge-tts/SKILL.md) | 内置 PoxenStudio 维护的 edge-tts，查询语言和声音列表，把文本合成为 MP3 并可导出 SRT 字幕 | 1.0.0 |

### 图书元数据

以下 skills 均可独立运行，返回统一结构的 JSON：书名、作者、出版社、ISBN、出版日期、标签、评分、简介、封面和详情链接。数据源没有的字段返回空字符串或 `null`。

| Skill | 数据源 | 说明 | 版本 |
|-------|--------|------|------|
| [douban](douban/SKILL.md) | 豆瓣(V2) | 按书名或 ISBN 检索，默认抓取前两条详情页补全信息，支持下载封面 | 1.1.0 |
| [baike](baike/SKILL.md) | 百度百科 | 按书名检索中文图书词条 | 1.0.0 |
| [tomato](tomato/SKILL.md) | 番茄小说 | 按书名或书籍 ID 检索网络小说，返回标签、连载状态、章节数、字数和封面链接 | 1.0.0 |
| [calibre](calibre/SKILL.md) | Google Books / Amazon | 按 ISBN 或书名检索，Google 评分转 0–10 | 1.0.0 |
| [neodb](neodb/SKILL.md) | NeoDB | 按书名或 ISBN 检索 | 1.0.0 |
| [ujxsw](ujxsw/SKILL.md) | 悠久小说网 | 按书名检索网络小说 | 1.0.0 |
| [xhsd](xhsd/SKILL.md) | 新华书店 | 仅支持 13 位 ISBN，适合实体书 | 1.0.0 |
| [youshu](youshu/SKILL.md) | 优书网 | 按书名检索网络小说，包含标签和评分 | 1.0.0 |

元数据类 skill 的依赖见各自目录下的 `requirements.txt`，调用方式见对应的 `SKILL.md`。

### 作者信息

| Skill | 数据源 | 说明 | 版本 |
|-------|--------|------|------|
| [douban_author](douban_author/SKILL.md) | 豆瓣 | 按作者名查询作者信息、简介和属性，并下载头像 | 1.0.0 |

### 地图工具

| Skill | 说明 | 版本 |
|-------|------|------|
| [openstreet-map](openstreet-map/SKILL.md) | 用 OpenStreetMap 做地点地理编码，或为多个地点生成带标注的地图图片 | 1.0.0 |

## 文档

- [Skill 生成规范](docs/skill-spec.md)

## 构建

`build.sh` 会把 skill 打包到 `dist/`，包名带版本号。也可以用根目录的 `Makefile`：

```bash
make build                 # 打包全部 skills，等价于 ./build.sh all
make build SKILL=mybooks   # 只打包指定 skill
make build-mybooks         # 同上，按 skill 名构建
make list                  # 列出可构建的 skills
make clean                 # 删除 dist/
```

直接调用 `build.sh`：

```bash
./build.sh all        # 打包全部 skills
./build.sh mybooks    # 只打包指定 skill
```

输出示例：

```text
dist/mybooks-1.1.0.zip
dist/baike-1.0.0.zip
```

版本号优先读取 `manifest.json` 的 `version`，没有 manifest 时读取 `SKILL.md` frontmatter 的 `version`。打包时会排除 `__pycache__` 和 `node_modules`。

每个 skill 目录包含：

- `SKILL.md`：能力和调用说明
- `manifest.json`：skill 元数据
- `scripts/`：可执行脚本
- `requirements.txt`：Python 依赖（部分 skill 提供）

## 许可证

MIT
