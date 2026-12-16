import base64
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from ebooklib import epub
from lxml import etree

API = Path(__file__).resolve().parents[1] / "scripts" / "epub_creator_api.py"
PNG_BYTES = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


def read_zip_text(path, name):
    with zipfile.ZipFile(path) as archive:
        return archive.read(name).decode("utf-8")


def zip_names(path):
    with zipfile.ZipFile(path) as archive:
        return archive.namelist()


def find_zip_file(path, suffix):
    for name in zip_names(path):
        if name.endswith(suffix):
            return name
    return ""


def parse_xhtml(text):
    parser = etree.XMLParser(recover=True, resolve_entities=False)
    return etree.fromstring(text.encode("utf-8"), parser)


class CreatorTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_cli(self, args):
        proc = subprocess.run(
            [sys.executable, str(API), *args],
            capture_output=True,
            text=True,
        )
        payload = json.loads(proc.stdout)
        return proc, payload

    def write_project(self, project, name="project.json"):
        path = self.tmp / name
        path.write_text(
            json.dumps(project, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return path

    def base_project(self):
        (self.tmp / "cover.png").write_bytes(PNG_BYTES)
        (self.tmp / "style.css").write_text(
            "body { font-family: serif; }", encoding="utf-8"
        )
        (self.tmp / "ch2.html").write_text(
            '<h1>第二章 HTML</h1><p class="x">HTML <strong>内容</strong></p>',
            encoding="utf-8",
        )
        return {
            "metadata": {
                "title": "生成测试书",
                "authors": ["作者甲", "作者乙"],
                "language": "zh-CN",
                "publisher": "测试出版社",
                "date": "2026-12-17",
                "description": "这是一本测试书",
                "tags": ["测试", "示例"],
                "identifier": "urn:uuid:12345678",
            },
            "cover": "cover.png",
            "css": "style.css",
            "output": "out.epub",
            "chapters": [
                {
                    "title": "第一章 Markdown",
                    "content": "# 第一章 Markdown\n\n正文 **加粗** 和 `code`。\n\n- 项目一\n- 项目二",
                    "format": "markdown",
                },
                {"title": "第二章 HTML", "content_file": "ch2.html"},
            ],
        }

    def test_create_from_project(self):
        project = self.write_project(self.base_project())
        proc, payload = self.run_cli(["create", "--project", str(project)])
        self.assertEqual(proc.returncode, 0, payload)
        self.assertEqual(proc.stderr, "")
        self.assertEqual(payload["err"], "ok")
        data = payload["data"]
        self.assertEqual(data["title"], "生成测试书")
        self.assertEqual(data["authors"], ["作者甲", "作者乙"])
        self.assertEqual(data["language"], "zh-CN")
        self.assertEqual(data["identifier"], "urn:uuid:12345678")
        self.assertEqual(data["chapters"], 2)
        self.assertEqual(data["chapter_titles"], ["第一章 Markdown", "第二章 HTML"])
        self.assertEqual(data["cover"]["href"], "cover.png")
        self.assertEqual(data["cover"]["media_type"], "image/png")
        self.assertEqual(data["css"], "style.css")
        output = self.tmp / "out.epub"
        self.assertEqual(data["output"], str(output.resolve()))
        self.assertTrue(output.is_file())
        self.assertEqual(data["size"], output.stat().st_size)

        with zipfile.ZipFile(output) as archive:
            first = archive.infolist()[0]
            self.assertEqual(first.filename, "mimetype")
            self.assertEqual(first.compress_type, zipfile.ZIP_STORED)
            self.assertEqual(archive.read("mimetype"), b"application/epub+zip")
        opf_name = find_zip_file(output, ".opf")
        opf = read_zip_text(output, opf_name)
        self.assertIn('version="3.0"', opf)
        self.assertIn("<dc:title>生成测试书</dc:title>", opf)
        self.assertIn("<dc:language>zh-CN</dc:language>", opf)
        self.assertIn("<dc:publisher>测试出版社</dc:publisher>", opf)
        self.assertIn("<dc:date>2026-12-17</dc:date>", opf)
        self.assertIn("<dc:description>这是一本测试书</dc:description>", opf)
        self.assertIn("<dc:subject>测试</dc:subject>", opf)
        self.assertIn("<dc:subject>示例</dc:subject>", opf)
        self.assertIn("作者甲", opf)
        self.assertIn("作者乙", opf)
        self.assertIn("urn:uuid:12345678", opf)
        self.assertIn('properties="cover-image"', opf)
        self.assertIn("style.css", opf)

        css_name = find_zip_file(output, "style.css")
        with zipfile.ZipFile(output) as archive:
            self.assertEqual(
                archive.read(css_name),
                "body { font-family: serif; }".encode("utf-8"),
            )
            self.assertEqual(archive.read(find_zip_file(output, "cover.png")), PNG_BYTES)
        cover_page = read_zip_text(output, find_zip_file(output, "cover.xhtml"))
        self.assertIn('src="cover.png"', cover_page)
        chapter1 = read_zip_text(output, find_zip_file(output, "chapter-001.xhtml"))
        self.assertIn('<link href="style.css" rel="stylesheet" type="text/css"/>', chapter1)
        self.assertIn("<h1>第一章 Markdown</h1>", chapter1)
        self.assertIn("<strong>加粗</strong>", chapter1)
        self.assertIn("<code>code</code>", chapter1)
        self.assertIn("<li>项目一</li>", chapter1)
        chapter2 = read_zip_text(output, find_zip_file(output, "chapter-002.xhtml"))
        self.assertIn('<p class="x">HTML <strong>内容</strong></p>', chapter2)
        self.assertEqual(chapter2.count("<h1>"), 1)
        nav = read_zip_text(output, find_zip_file(output, "nav.xhtml"))
        self.assertIn("第一章 Markdown", nav)
        self.assertIn("第二章 HTML", nav)

        loaded = epub.EpubReader(str(output), options={}).load()
        self.assertEqual([item.title for item in loaded.toc], ["第一章 Markdown", "第二章 HTML"])
        self.assertEqual(
            [value for value, _ in loaded.get_metadata("DC", "creator")],
            ["作者甲", "作者乙"],
        )
        item_names = [item.get_name() for item in loaded.items]
        self.assertIn("chapter-001.xhtml", item_names)
        self.assertIn("chapter-002.xhtml", item_names)
        self.assertIn("cover.png", item_names)

    def test_create_from_markdown_split_and_fence(self):
        markdown_text = """前言内容，没有标题。

# 第一章 雨

第一段。

```python
# 这不是标题
print("hi")
```

## 小节

小节内容。

# 第二章 风

风来了。
"""
        md_path = self.tmp / "book.md"
        md_path.write_text(markdown_text, encoding="utf-8")
        (self.tmp / "cover.png").write_bytes(PNG_BYTES)
        (self.tmp / "style.css").write_text("p { color: #333; }", encoding="utf-8")
        output = self.tmp / "md.epub"
        proc, payload = self.run_cli(
            [
                "create",
                "--content",
                str(md_path),
                "--title",
                "风雨记",
                "--author",
                "张三",
                "--tag",
                "小说",
                "--cover",
                str(self.tmp / "cover.png"),
                "--css",
                str(self.tmp / "style.css"),
                "--output",
                str(output),
            ]
        )
        self.assertEqual(proc.returncode, 0, payload)
        self.assertEqual(proc.stderr, "")
        data = payload["data"]
        self.assertEqual(data["title"], "风雨记")
        self.assertEqual(data["authors"], ["张三"])
        self.assertEqual(data["language"], "zh-CN")
        self.assertEqual(data["chapter_titles"], ["前言", "第一章 雨", "第二章 风"])
        self.assertEqual(data["chapters"], 3)
        self.assertTrue(data["identifier"].startswith("urn:uuid:"))
        self.assertEqual(data["cover"]["href"], "cover.png")
        self.assertTrue(output.is_file())

        chapter1 = read_zip_text(output, find_zip_file(output, "chapter-001.xhtml"))
        self.assertIn("<h1>前言</h1>", chapter1)
        self.assertIn("前言内容，没有标题。", chapter1)
        chapter2 = read_zip_text(output, find_zip_file(output, "chapter-002.xhtml"))
        self.assertIn("<h1>第一章 雨</h1>", chapter2)
        self.assertIn("# 这不是标题", chapter2)
        self.assertIn('<code class="language-python">', chapter2)
        self.assertIn("<h2>小节</h2>", chapter2)
        self.assertIn('<link href="style.css" rel="stylesheet" type="text/css"/>', chapter2)
        nav = read_zip_text(output, find_zip_file(output, "nav.xhtml"))
        for title in ("前言", "第一章 雨", "第二章 风"):
            self.assertIn(title, nav)

        loaded = epub.EpubReader(str(output), options={}).load()
        self.assertEqual(
            [item.title for item in loaded.toc], ["前言", "第一章 雨", "第二章 风"]
        )
        self.assertEqual(loaded.get_metadata("DC", "subject")[0][0], "小说")

    def test_markdown_no_heading_and_language(self):
        md_path = self.tmp / "plain.md"
        md_path.write_text("Just one paragraph.", encoding="utf-8")
        output = self.tmp / "plain.epub"
        proc, payload = self.run_cli(
            [
                "create",
                "--content",
                str(md_path),
                "--title",
                "Plain Book",
                "--language",
                "en-US",
                "--output",
                str(output),
            ]
        )
        self.assertEqual(proc.returncode, 0, payload)
        self.assertEqual(payload["data"]["chapter_titles"], ["Plain Book"])
        self.assertEqual(payload["data"]["language"], "en-US")
        self.assertIsNone(payload["data"]["cover"])
        chapter = read_zip_text(output, find_zip_file(output, "chapter-001.xhtml"))
        self.assertIn('<html xmlns="http://www.w3.org/1999/xhtml"', chapter)
        self.assertIn('lang="en-US"', chapter)
        self.assertIn("<h1>Plain Book</h1>", chapter)

    def test_markdown_preamble_english_and_split_level_2(self):
        md_path = self.tmp / "parts.md"
        md_path.write_text(
            "Intro text.\n\n# Part\n\npart intro\n\n## Ch1\n\nA\n\n## Ch2\n\nB\n",
            encoding="utf-8",
        )
        output = self.tmp / "parts.epub"
        proc, payload = self.run_cli(
            [
                "create",
                "--content",
                str(md_path),
                "--title",
                "Parts",
                "--language",
                "en",
                "--split-level",
                "2",
                "--output",
                str(output),
            ]
        )
        self.assertEqual(proc.returncode, 0, payload)
        self.assertEqual(
            payload["data"]["chapter_titles"],
            ["Preface", "Ch1", "Ch2"],
        )
        chapter1 = read_zip_text(output, find_zip_file(output, "chapter-001.xhtml"))
        self.assertIn("Intro text.", chapter1)
        self.assertIn("Part", chapter1)
        chapter2 = read_zip_text(output, find_zip_file(output, "chapter-002.xhtml"))
        self.assertIn("<h1>Ch1</h1>", chapter2)

    def test_cover_detected_by_bytes_and_no_cover(self):
        cover_path = self.tmp / "cover.jpg"
        cover_path.write_bytes(PNG_BYTES)
        project = self.base_project()
        project["cover"] = "cover.jpg"
        project_path = self.write_project(project)
        proc, payload = self.run_cli(["create", "--project", str(project_path)])
        self.assertEqual(proc.returncode, 0, payload)
        self.assertEqual(payload["data"]["cover"]["href"], "cover.png")
        self.assertEqual(payload["data"]["cover"]["media_type"], "image/png")
        self.assertTrue(
            any(name.endswith("cover.png") for name in zip_names(self.tmp / "out.epub"))
        )

        no_cover = self.base_project()
        no_cover.pop("cover")
        no_cover["output"] = "nocover.epub"
        no_cover["css"] = ""
        project2 = self.write_project(no_cover, "project2.json")
        proc, payload = self.run_cli(["create", "--project", str(project2)])
        self.assertEqual(proc.returncode, 0, payload)
        self.assertIsNone(payload["data"]["cover"])
        self.assertIsNone(payload["data"]["css"])
        output2 = self.tmp / "nocover.epub"
        self.assertFalse(any(name.endswith("cover.xhtml") for name in zip_names(output2)))

    def test_html_full_document_and_h1_handling(self):
        html_path = self.tmp / "full.html"
        html_path.write_text(
            "<!DOCTYPE html><html><head><title>x</title></head><body>"
            "<h1>自带标题</h1><p>正文段落</p></body></html>",
            encoding="utf-8",
        )
        html_path2 = self.tmp / "fragment.html"
        html_path2.write_text("<p>只有段落</p>", encoding="utf-8")
        project = {
            "metadata": {"title": "HTML 测试"},
            "output": "html.epub",
            "chapters": [
                {"title": "章节一", "content_file": "full.html"},
                {"title": "章节二", "content_file": "fragment.html"},
            ],
        }
        project_path = self.write_project(project)
        proc, payload = self.run_cli(["create", "--project", str(project_path)])
        self.assertEqual(proc.returncode, 0, payload)
        output = self.tmp / "html.epub"
        chapter1 = read_zip_text(output, find_zip_file(output, "chapter-001.xhtml"))
        self.assertEqual(chapter1.count("<h1>"), 1)
        self.assertIn("<h1>自带标题</h1>", chapter1)
        self.assertIn("正文段落", chapter1)
        chapter2 = read_zip_text(output, find_zip_file(output, "chapter-002.xhtml"))
        self.assertIn("<h1>章节二</h1>", chapter2)
        self.assertIn("<p>只有段落</p>", chapter2)

    def test_project_validation_and_output_guards(self):
        missing_project = self.tmp / "nope.json"
        proc, payload = self.run_cli(["create", "--project", str(missing_project)])
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(payload["err"], "epub.not_found")

        bad_json = self.tmp / "bad.json"
        bad_json.write_text("{not json", encoding="utf-8")
        proc, payload = self.run_cli(["create", "--project", str(bad_json)])
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(payload["err"], "epub.invalid")

        project = self.base_project()
        project["metadata"].pop("title")
        path = self.write_project(project, "no_title.json")
        proc, payload = self.run_cli(["create", "--project", str(path)])
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(payload["err"], "epub.invalid")

        project = self.base_project()
        project["chapters"] = []
        path = self.write_project(project, "no_chapters.json")
        proc, payload = self.run_cli(["create", "--project", str(path)])
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(payload["err"], "epub.invalid")

        project = self.base_project()
        project["chapters"][0].pop("content")
        project["chapters"][0]["content_file"] = "missing.md"
        path = self.write_project(project, "missing_content.json")
        proc, payload = self.run_cli(["create", "--project", str(path)])
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(payload["err"], "epub.not_found")

        project = self.base_project()
        project["chapters"][0]["content_file"] = "x.md"
        project["chapters"][0]["content"] = "inline"
        path = self.write_project(project, "both_content.json")
        proc, payload = self.run_cli(["create", "--project", str(path)])
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(payload["err"], "epub.invalid")

        project = self.base_project()
        project["cover"] = "missing.png"
        path = self.write_project(project, "missing_cover.json")
        proc, payload = self.run_cli(["create", "--project", str(path)])
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(payload["err"], "epub.not_found")

        bad_cover = self.tmp / "bad.jpg"
        bad_cover.write_text("not an image", encoding="utf-8")
        project = self.base_project()
        project["cover"] = "bad.jpg"
        path = self.write_project(project, "bad_cover.json")
        proc, payload = self.run_cli(["create", "--project", str(path)])
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(payload["err"], "epub.invalid")

        project = self.base_project()
        project["css"] = "missing.css"
        path = self.write_project(project, "missing_css.json")
        proc, payload = self.run_cli(["create", "--project", str(path)])
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(payload["err"], "epub.not_found")

        project = self.base_project()
        project["output"] = "same_output.json"
        path = self.write_project(project, "same_output.json")
        proc, payload = self.run_cli(["create", "--project", str(path)])
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(payload["err"], "params.invalid")

        project = self.base_project()
        path = self.write_project(project, "existing.json")
        existing = self.tmp / "out.epub"
        existing.write_text("existing", encoding="utf-8")
        proc, payload = self.run_cli(["create", "--project", str(path)])
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(payload["err"], "params.invalid")
        proc, payload = self.run_cli(["create", "--project", str(path), "--overwrite"])
        self.assertEqual(proc.returncode, 0, payload)

    def test_cli_params_and_help(self):
        md_path = self.tmp / "a.md"
        md_path.write_text("# A\n\ntext", encoding="utf-8")
        output = self.tmp / "a.epub"

        proc, payload = self.run_cli(["create", "--content", str(md_path)])
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(payload["err"], "params.invalid")

        proc, payload = self.run_cli(
            ["create", "--content", str(md_path), "--title", "T"]
        )
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(payload["err"], "params.invalid")

        proc, payload = self.run_cli(
            [
                "create",
                "--content",
                str(md_path),
                "--title",
                "T",
                "--output",
                str(output),
                "--split-level",
                "7",
            ]
        )
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(payload["err"], "params.invalid")

        proc, payload = self.run_cli(
            [
                "create",
                "--content",
                str(md_path),
                "--title",
                "T",
                "--output",
                str(output),
                "--language",
                "zh_CN",
            ]
        )
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(payload["err"], "params.invalid")

        project_path = self.write_project(self.base_project())
        proc, payload = self.run_cli(
            ["create", "--project", str(project_path), "--title", "override"]
        )
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(payload["err"], "params.invalid")

        proc, payload = self.run_cli(
            [
                "create",
                "--project",
                str(project_path),
                "--content",
                str(md_path),
            ]
        )
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(payload["err"], "params.invalid")

        proc, payload = self.run_cli(
            ["create", "--content", str(md_path), "--title", "T", "--output", str(output)]
        )
        self.assertEqual(proc.returncode, 0, payload)
        self.assertEqual(proc.stderr, "")
        self.assertEqual(payload["err"], "ok")

        proc = subprocess.run(
            [sys.executable, str(API), "create", "--help"],
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc.returncode, 0)
        self.assertIn("usage:", proc.stdout)


if __name__ == "__main__":
    unittest.main()
