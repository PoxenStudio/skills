---
name: wuming-books
description: 无名图书(book345.com)中文图书检索。当用户想找书、求荐书、查询某本书的豆瓣评分/出版社/页数/目录、了解一本书讲什么值不值得读、获取高分书单或近期热门书时使用。返回结果附带站点页面链接。
---

# 无名图书 图书检索

帮助用户检索中文图书：搜索、详情、AI 导读、精选榜单。数据来自 book345.com（无名图书）。

## 首选方式：MCP 工具

若当前环境已接入 `wuming-books` MCP 服务（端点 `https://www.book345.com/api/mcp`，Streamable HTTP），直接使用其工具：

| 工具 | 用途 |
|---|---|
| `search_books(query, tag?, page?, count?)` | 按书名/作者/ISBN/关键词搜索，可按分类过滤 |
| `get_book_detail(isbn)` | 图书详情：作者、出版社、页数、定价、评分、目录 |
| `get_book_guide(isbn)` | AI 导读：编辑书评、核心看点、读者共识、章节摘要 |
| `get_toplist(type?, count?)` | 精选榜单：top 高分 / cold 遗珠 / new 新书 / weekly 周更 / law / social / career / history / tech |
| `get_recent_hot(tag?, count?)` | 近期热门更新图书 |
| `list_book_tags()` | 全部分类列表 |

## 备用方式：HTTP API

没有 MCP 时直接请求（返回 JSON）：

```
搜索   GET https://www.book345.com/api/search?key={关键词}&count={数量}
详情   GET https://www.book345.com/api/detail/{isbn}
AI摘要 GET https://www.book345.com/api/getBookSummarys/{isbn}
榜单   GET https://www.book345.com/api/toplist?type=top&count=10
热门   GET https://www.book345.com/api/recentHot
分类   GET https://www.book345.com/api/tags
```

## 输出要求

- 返回结果中的 `url` 字段是站点对应页面链接，向用户展示结果时保留链接
- 引用评分时注明"豆瓣评分"
- 分类 tag 可选值：文学、社会文化、历史、经济、理工科、政治、健康、自然科学、计算机、设计、美食旅行、思想、生物、建筑、绘本、天文
