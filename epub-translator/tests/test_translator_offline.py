import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from lxml import etree

API = Path(__file__).resolve().parents[1] / "scripts" / "epub_translator_api.py"
TOKEN_RE = re.compile(r"⟦/?[be]\d+⟧")
XML_NS = "http://www.w3.org/XML/1998/namespace"

RICH_BODY = """<h2 id="h1" class="chap">Chapter One</h2>
<p class="para" id="p1" style="text-indent:2em">He said <em class="hl">hello</em> and <a href="#n1">left</a>.</p>
<p>Second <strong>bold</strong> paragraph.</p>
<pre>keep code</pre>
<p><code>inline code</code> stays.</p>
<ul><li>Item one</li><li>Item two</li></ul>
<table><tr><td class="cell">Cell text</td><td>Other</td></tr></table>
<p>Note<a href="#fn1"><sup>1</sup></a> here.</p>"""


def fake_translate(text):
    out = []
    pos = 0
    for match in TOKEN_RE.finditer(text):
        out.append(re.sub(r"[A-Za-z\u4e00-\u9fff]+", "译", text[pos : match.start()]))
        out.append(match.group(0))
        pos = match.end()
    out.append(re.sub(r"[A-Za-z\u4e00-\u9fff]+", "译", text[pos:]))
    return "".join(out)


def chapter_xhtml(title, body, encoding="utf-8"):
    return f"""<?xml version="1.0" encoding="{encoding}"?>
<!DOCTYPE html>
<html xmlns="http://www.w3.org/1999/xhtml">
<head><title>{title}</title><link rel="stylesheet" href="../Styles/style.css" type="text/css"/></head>
<body>
{body}
</body>
</html>"""


def make_epub(
    path,
    version="3.0",
    language="en",
    include_language=True,
    encoding="utf-8",
    chapters=None,
    nav_link=True,
):
    chapters = chapters or [
        {"id": "ch1", "href": "Text/chapter1.xhtml", "title": "Chapter One", "body": RICH_BODY}
    ]
    language_line = f"<dc:language>{language}</dc:language>" if include_language else ""
    manifest_items = []
    spine_items = []
    nav_links = []
    nav_points = []
    for chapter in chapters:
        chapter_id = chapter["id"]
        href = chapter["href"]
        title = chapter["title"]
        manifest_items.append(
            f'<item id="{chapter_id}" href="{href}" media-type="application/xhtml+xml"/>'
        )
        spine_items.append(f'<itemref idref="{chapter_id}"/>')
        nav_links.append(f'<li><a href="{href}">{title}</a></li>')
        nav_points.append(
            f'<navPoint id="np-{chapter_id}" playOrder="{len(nav_points) + 1}">'
            f"<navLabel><text>{title}</text></navLabel>"
            f'<content src="{href}"/></navPoint>'
        )
    nav_manifest = (
        '<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>'
        if version.startswith("3")
        else ""
    )
    modified_meta = (
        '<meta property="dcterms:modified">2026-01-01T00:00:00Z</meta>'
        if version.startswith("3")
        else ""
    )
    opf = f"""<?xml version="1.0" encoding="utf-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="{version}" unique-identifier="bookid">
<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
<dc:identifier id="bookid">urn:uuid:test</dc:identifier>
<dc:title>Test Book</dc:title>
<dc:creator>Author</dc:creator>
{language_line}
{modified_meta}
</metadata>
<manifest>
{nav_manifest}
<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>
<item id="css" href="Styles/style.css" media-type="text/css"/>
{"".join(manifest_items)}
</manifest>
<spine toc="ncx">{"".join(spine_items)}</spine>
</package>"""
    nav = f"""<?xml version="1.0" encoding="utf-8"?>
<!DOCTYPE html>
<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops">
<head><title>Contents</title></head>
<body><nav epub:type="toc"><ol>{"".join(nav_links)}</ol></nav></body></html>"""
    ncx = f"""<?xml version="1.0" encoding="utf-8"?>
<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">
<head><meta name="dtb:uid" content="urn:uuid:test"/></head>
<docTitle><text>Test Book</text></docTitle>
<navMap>{"".join(nav_points)}</navMap>
</ncx>"""
    container = """<?xml version="1.0" encoding="UTF-8"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
<rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles></container>"""
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("mimetype", "application/epub+zip", compress_type=zipfile.ZIP_STORED)
        archive.writestr("META-INF/container.xml", container)
        archive.writestr("OEBPS/content.opf", opf)
        if version.startswith("3"):
            archive.writestr("OEBPS/nav.xhtml", nav)
        archive.writestr("OEBPS/toc.ncx", ncx)
        archive.writestr(
            "OEBPS/Styles/style.css",
            "p.para { color: #333; } em.hl { font-weight: bold; }",
        )
        for chapter in chapters:
            data = chapter_xhtml(chapter["title"], chapter["body"], encoding=encoding)
            archive.writestr(
                f"OEBPS/{chapter['href']}",
                data.encode(encoding),
            )


def read_zip_text(path, name):
    with zipfile.ZipFile(path) as archive:
        return archive.read(name).decode("utf-8")


def parse_xhtml_text(text):
    parser = etree.XMLParser(recover=True, resolve_entities=False)
    return etree.fromstring(text.encode("utf-8"), parser)


class TranslatorTest(unittest.TestCase):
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

    def make_book(self, **kwargs):
        path = self.tmp / "book.epub"
        make_epub(path, **kwargs)
        return path

    def extract_segments(self, book):
        output = self.tmp / "segments.json"
        proc, payload = self.run_cli(
            ["extract", "--file", str(book), "--target-lang", "zh-CN", "--output", str(output)]
        )
        self.assertEqual(proc.returncode, 0, payload)
        self.assertEqual(proc.stderr, "")
        return json.loads(output.read_text(encoding="utf-8"))

    def write_translations(self, segments_payload, transform=fake_translate, target="zh-CN"):
        translations = {
            "version": 1,
            "target_lang": target,
            "segments": [
                {
                    "id": segment["id"],
                    "source_hash": segment["source_hash"],
                    "text": transform(segment["text"]),
                }
                for segment in segments_payload["segments"]
            ],
        }
        path = self.tmp / "translations.json"
        path.write_text(json.dumps(translations, ensure_ascii=False, indent=2), encoding="utf-8")
        return path, translations

    def test_inspect_and_extract(self):
        book = self.make_book()
        proc, payload = self.run_cli(["inspect", "--file", str(book)])
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(proc.stderr, "")
        data = payload["data"]
        self.assertEqual(payload["err"], "ok")
        self.assertEqual(data["metadata"]["title"], "Test Book")
        self.assertEqual(data["metadata"]["language"], "en")
        self.assertEqual(data["translatable_blocks"], 9)
        self.assertGreater(data["chars"], 0)

        segments_payload = self.extract_segments(book)
        self.assertEqual(segments_payload["source_lang"], "en")
        self.assertEqual(segments_payload["target_lang"], "zh-CN")
        segments = segments_payload["segments"]
        self.assertEqual(len(segments), 9)
        self.assertEqual(segments[0]["id"], "OEBPS/Text/chapter1.xhtml#0")
        self.assertEqual(segments[0]["tag"], "h2")
        self.assertTrue(all("keep code" not in segment["text"] for segment in segments))

        para = next(segment for segment in segments if segment["tag"] == "p" and "He said" in segment["text"])
        self.assertEqual(
            para["text"],
            "He said ⟦b0⟧hello⟦/b0⟧ and ⟦b1⟧left⟦/b1⟧.",
        )
        self.assertEqual(para["placeholders"][0]["attrs"], {"class": "hl"})
        self.assertEqual(para["placeholders"][1]["attrs"], {"href": "#n1"})
        code_seg = next(segment for segment in segments if "stays" in segment["text"])
        self.assertIn("⟦e0⟧", code_seg["text"])
        note_seg = next(segment for segment in segments if "Note" in segment["text"])
        self.assertIn("⟦e0⟧", note_seg["text"])

        proc, payload = self.run_cli(
            ["extract", "--file", str(book), "--target-lang", "zh-CN"]
        )
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(len(payload["data"]["segments"]), 9)

    def test_apply_translated_only_preserves_style_and_toc(self):
        chapters = [
            {"id": "ch1", "href": "Text/chapter1.xhtml", "title": "Chapter One", "body": RICH_BODY},
            {"id": "ch2", "href": "Text/chapter2.xhtml", "title": "Chapter Two", "body": '<p class="c2">Chapter two text.</p>'},
        ]
        book = self.make_book(chapters=chapters)
        segments_payload = self.extract_segments(book)
        ch1_segments = [
            segment
            for segment in segments_payload["segments"]
            if segment["doc"].endswith("chapter1.xhtml")
        ]
        translations = {
            "version": 1,
            "target_lang": "zh-CN",
            "segments": [
                {
                    "id": segment["id"],
                    "source_hash": segment["source_hash"],
                    "text": fake_translate(segment["text"]),
                }
                for segment in ch1_segments
            ],
        }
        trans_path = self.tmp / "translations.json"
        trans_path.write_text(json.dumps(translations, ensure_ascii=False, indent=2), encoding="utf-8")
        output = self.tmp / "out.epub"
        proc, payload = self.run_cli(
            [
                "apply",
                "--file",
                str(book),
                "--translations",
                str(trans_path),
                "--output",
                str(output),
            ]
        )
        self.assertEqual(proc.returncode, 0, payload)
        self.assertEqual(proc.stderr, "")
        self.assertEqual(payload["data"]["applied"], len(ch1_segments))
        self.assertEqual(payload["data"]["missing"], 1)
        self.assertEqual(payload["data"]["degraded"], [])
        self.assertTrue(output.is_file())

        with zipfile.ZipFile(book) as src_zip, zipfile.ZipFile(output) as out_zip:
            self.assertEqual(
                out_zip.read("OEBPS/Styles/style.css"),
                src_zip.read("OEBPS/Styles/style.css"),
            )
            self.assertEqual(
                out_zip.read("OEBPS/Text/chapter2.xhtml"),
                src_zip.read("OEBPS/Text/chapter2.xhtml"),
            )
        chapter = read_zip_text(output, "OEBPS/Text/chapter1.xhtml")
        self.assertIn('href="../Styles/style.css"', chapter)
        self.assertIn('<p class="para" id="p1" style="text-indent:2em">', chapter)
        self.assertIn('<em class="hl">译</em>', chapter)
        self.assertIn('<a href="#n1">译</a>', chapter)
        self.assertIn("<pre>keep code</pre>", chapter)
        self.assertIn('<code>inline code</code>', chapter)
        self.assertIn("<h2 id=\"h1\" class=\"chap\">译 译</h2>", chapter)
        self.assertIn("<dc:language>zh-CN</dc:language>", read_zip_text(output, "OEBPS/content.opf"))
        self.assertIn("译 译", read_zip_text(output, "OEBPS/nav.xhtml"))
        self.assertIn("译 译", read_zip_text(output, "OEBPS/toc.ncx"))

        from ebooklib import epub

        reader = epub.EpubReader(str(output), options={})
        loaded = reader.load()
        self.assertEqual(loaded.toc[0].title, "译 译")

    def test_apply_bilingual(self):
        book = self.make_book()
        segments_payload = self.extract_segments(book)
        trans_path, _ = self.write_translations(segments_payload)
        output = self.tmp / "bilingual.epub"
        proc, payload = self.run_cli(
            [
                "apply",
                "--file",
                str(book),
                "--translations",
                str(trans_path),
                "--output",
                str(output),
                "--bilingual",
            ]
        )
        self.assertEqual(proc.returncode, 0, payload)
        self.assertTrue(payload["data"]["bilingual"])
        root = parse_xhtml_text(read_zip_text(output, "OEBPS/Text/chapter1.xhtml"))
        ns = {"x": "http://www.w3.org/1999/xhtml"}

        p1 = root.find(".//x:p[@id='p1']", ns)
        self.assertIsNotNone(p1)
        self.assertIn("He said", "".join(p1.itertext()))
        clone = p1.getnext()
        self.assertEqual(etree.QName(clone).localname, "p")
        self.assertEqual(clone.get("class"), "para")
        self.assertEqual(clone.get("style"), "text-indent:2em")
        self.assertIsNone(clone.get("id"))
        self.assertEqual(clone.get("lang"), "zh-CN")
        self.assertEqual(clone.get(f"{{{XML_NS}}}lang"), "zh-CN")
        self.assertEqual(len(clone.findall(".//x:em", ns)), 1)
        self.assertEqual(clone.find(".//x:a", ns).get("href"), "#n1")

        cells = root.findall(".//x:td", ns)
        self.assertEqual(len(cells), 2)
        self.assertEqual(cells[0].get("class"), "cell")
        self.assertIsNotNone(cells[0].find("x:br", ns))
        span = cells[0].find("x:span", ns)
        self.assertIsNotNone(span)
        self.assertEqual(span.get("lang"), "zh-CN")
        self.assertIn("译", "".join(span.itertext()))

        headings = root.findall(".//x:h2", ns)
        self.assertEqual(len(headings), 2)
        self.assertEqual(headings[0].get("id"), "h1")
        self.assertIsNone(headings[1].get("id"))
        self.assertEqual(headings[1].get("lang"), "zh-CN")

        items = root.findall(".//x:li", ns)
        self.assertEqual(len(items), 4)
        self.assertIn("<pre>keep code</pre>", read_zip_text(output, "OEBPS/Text/chapter1.xhtml"))
        self.assertIn("译 译", read_zip_text(output, "OEBPS/nav.xhtml"))

    def test_degraded_placeholder_fallback(self):
        book = self.make_book()
        segments_payload = self.extract_segments(book)
        translations = {
            "version": 1,
            "target_lang": "zh-CN",
            "segments": [],
        }
        bad_ids = []
        for segment in segments_payload["segments"]:
            text = fake_translate(segment["text"])
            if "He said" in segment["text"]:
                text = "译文丢失标签"
                bad_ids.append(segment["id"])
            elif "Second" in segment["text"]:
                text = "⟦b0⟧译文没有闭合"
                bad_ids.append(segment["id"])
            translations["segments"].append(
                {
                    "id": segment["id"],
                    "source_hash": segment["source_hash"],
                    "text": text,
                }
            )
        trans_path = self.tmp / "translations.json"
        trans_path.write_text(json.dumps(translations, ensure_ascii=False, indent=2), encoding="utf-8")
        output = self.tmp / "degraded.epub"
        proc, payload = self.run_cli(
            [
                "apply",
                "--file",
                str(book),
                "--translations",
                str(trans_path),
                "--output",
                str(output),
            ]
        )
        self.assertEqual(proc.returncode, 0, payload)
        self.assertEqual(sorted(payload["data"]["degraded"]), sorted(bad_ids))
        root = parse_xhtml_text(read_zip_text(output, "OEBPS/Text/chapter1.xhtml"))
        ns = {"x": "http://www.w3.org/1999/xhtml"}
        p1 = root.find(".//x:p[@id='p1']", ns)
        self.assertEqual(p1.get("class"), "para")
        self.assertEqual(p1.get("style"), "text-indent:2em")
        self.assertEqual("".join(p1.itertext()), "译文丢失标签")
        self.assertIsNone(p1.find(".//x:em", ns))

    def test_hash_mismatch_and_missing(self):
        book = self.make_book()
        segments_payload = self.extract_segments(book)
        trans_path, translations = self.write_translations(segments_payload)
        bad = dict(translations)
        bad_segments = [dict(item) for item in translations["segments"]]
        bad_segments[0]["source_hash"] = "sha1:deadbeef"
        bad["segments"] = bad_segments
        bad_path = self.tmp / "bad.json"
        bad_path.write_text(json.dumps(bad, ensure_ascii=False, indent=2), encoding="utf-8")
        output = self.tmp / "bad.epub"
        proc, payload = self.run_cli(
            [
                "apply",
                "--file",
                str(book),
                "--translations",
                str(bad_path),
                "--output",
                str(output),
            ]
        )
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(payload["err"], "translate.segments.invalid")
        self.assertFalse(output.exists())

        partial = dict(translations)
        partial["segments"] = translations["segments"][:1]
        partial_path = self.tmp / "partial.json"
        partial_path.write_text(json.dumps(partial, ensure_ascii=False, indent=2), encoding="utf-8")
        output2 = self.tmp / "partial.epub"
        proc, payload = self.run_cli(
            [
                "apply",
                "--file",
                str(book),
                "--translations",
                str(partial_path),
                "--output",
                str(output2),
            ]
        )
        self.assertEqual(proc.returncode, 0, payload)
        self.assertEqual(payload["data"]["applied"], 1)
        self.assertEqual(payload["data"]["missing"], 8)
        self.assertTrue(output2.is_file())

    def test_param_errors_and_output_guards(self):
        book = self.make_book()
        segments_payload = self.extract_segments(book)
        trans_path, _ = self.write_translations(segments_payload)

        proc, payload = self.run_cli(["extract", "--file", str(book)])
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(payload["err"], "params.invalid")

        proc, payload = self.run_cli(
            ["extract", "--file", str(book), "--target-lang", "zh_CN"]
        )
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(payload["err"], "params.invalid")

        no_lang_book = self.tmp / "nolanguage.epub"
        make_epub(no_lang_book, include_language=False)
        proc, payload = self.run_cli(
            ["extract", "--file", str(no_lang_book), "--target-lang", "zh-CN"]
        )
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(payload["err"], "params.invalid")

        proc, payload = self.run_cli(
            [
                "apply",
                "--file",
                str(book),
                "--translations",
                str(trans_path),
                "--output",
                str(book),
            ]
        )
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(payload["err"], "params.invalid")

        output = self.tmp / "exists.epub"
        output.write_text("existing", encoding="utf-8")
        proc, payload = self.run_cli(
            [
                "apply",
                "--file",
                str(book),
                "--translations",
                str(trans_path),
                "--output",
                str(output),
            ]
        )
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(payload["err"], "params.invalid")
        proc, payload = self.run_cli(
            [
                "apply",
                "--file",
                str(book),
                "--translations",
                str(trans_path),
                "--output",
                str(output),
                "--overwrite",
            ]
        )
        self.assertEqual(proc.returncode, 0, payload)

        proc, payload = self.run_cli(
            [
                "apply",
                "--file",
                str(book),
                "--translations",
                str(self.tmp / "missing.json"),
            ]
        )
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(payload["err"], "translate.segments.invalid")

        proc, payload = self.run_cli(["inspect", "--file", str(self.tmp / "nope.epub")])
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(payload["err"], "epub.not_found")

        proc, payload = self.run_cli(
            [
                "apply",
                "--file",
                str(book),
                "--translations",
                str(trans_path),
                "--target-lang",
                "zh_CN",
            ]
        )
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(payload["err"], "params.invalid")

    def test_gbk_encoding_roundtrip(self):
        chapters = [
            {
                "id": "ch1",
                "href": "Text/chapter1.xhtml",
                "title": "第一章",
                "body": '<p class="cn">你好，世界。</p>',
            }
        ]
        book = self.make_book(
            chapters=chapters,
            language="zh",
            encoding="gbk",
        )
        segments_payload = self.extract_segments(book)
        self.assertEqual(segments_payload["source_lang"], "zh")
        self.assertEqual(segments_payload["segments"][0]["text"], "你好，世界。")
        trans_path, _ = self.write_translations(segments_payload, target="en-US")
        output = self.tmp / "gbk.epub"
        proc, payload = self.run_cli(
            [
                "apply",
                "--file",
                str(book),
                "--translations",
                str(trans_path),
                "--output",
                str(output),
            ]
        )
        self.assertEqual(proc.returncode, 0, payload)
        with zipfile.ZipFile(output) as archive:
            raw = archive.read("OEBPS/Text/chapter1.xhtml")
        text = raw.decode("gbk")
        self.assertIn('encoding="gbk"', text)
        self.assertIn('<p class="cn">译，译。</p>', text)

    def test_epub2_upgrade(self):
        book = self.make_book(version="2.0")
        segments_payload = self.extract_segments(book)
        trans_path, _ = self.write_translations(segments_payload)
        output = self.tmp / "epub2.epub"
        proc, payload = self.run_cli(
            [
                "apply",
                "--file",
                str(book),
                "--translations",
                str(trans_path),
                "--output",
                str(output),
            ]
        )
        self.assertEqual(proc.returncode, 0, payload)
        opf = read_zip_text(output, "OEBPS/content.opf")
        self.assertIn('version="3.0"', opf)
        self.assertIn("译 译", read_zip_text(output, "OEBPS/Text/chapter1.xhtml"))
        from ebooklib import epub

        loaded = epub.EpubReader(str(output), options={}).load()
        self.assertTrue(loaded.items)

    def test_nested_inline_and_ruby(self):
        chapters = [
            {
                "id": "ch1",
                "href": "Text/chapter1.xhtml",
                "title": "Inline",
                "body": (
                    '<p class="n">A <span class="outer">B <em class="inner">C</em> D</span> E</p>\n'
                    '<p class="r"><ruby>漢字<rp>(</rp><rt>かんじ</rt><rp>)</rp></ruby>のテスト</p>'
                ),
            }
        ]
        book = self.make_book(chapters=chapters)
        segments_payload = self.extract_segments(book)
        first = segments_payload["segments"][0]
        self.assertEqual(
            first["text"],
            "A ⟦b0⟧B ⟦b1⟧C⟦/b1⟧ D⟦/b0⟧ E",
        )
        second = segments_payload["segments"][1]
        self.assertEqual(second["text"], "⟦b0⟧漢字⟦/b0⟧のテスト")
        trans_path, _ = self.write_translations(segments_payload)
        output = self.tmp / "nested.epub"
        proc, payload = self.run_cli(
            [
                "apply",
                "--file",
                str(book),
                "--translations",
                str(trans_path),
                "--output",
                str(output),
            ]
        )
        self.assertEqual(proc.returncode, 0, payload)
        self.assertEqual(payload["data"]["degraded"], [])
        root = parse_xhtml_text(read_zip_text(output, "OEBPS/Text/chapter1.xhtml"))
        ns = {"x": "http://www.w3.org/1999/xhtml"}
        para = root.find(".//x:p[@class='n']", ns)
        outer = para.find("x:span", ns)
        self.assertEqual(outer.get("class"), "outer")
        inner = outer.find("x:em", ns)
        self.assertEqual(inner.get("class"), "inner")
        ruby = root.find(".//x:ruby", ns)
        self.assertIsNotNone(ruby)
        self.assertIsNone(ruby.find("x:rt", ns))
        self.assertIsNone(ruby.find("x:rp", ns))
        self.assertEqual("".join(ruby.itertext()), "译")

    def test_no_network_dependency(self):
        book = self.make_book()
        proc, payload = self.run_cli(
            ["extract", "--file", str(book), "--target-lang", "zh-CN"]
        )
        self.assertEqual(proc.returncode, 0, payload)
        self.assertEqual(payload["err"], "ok")

        segments_payload = self.extract_segments(book)
        trans_path, _ = self.write_translations(segments_payload)
        output = self.tmp / "offline.epub"
        proc, payload = self.run_cli(
            [
                "apply",
                "--file",
                str(book),
                "--translations",
                str(trans_path),
                "--output",
                str(output),
            ]
        )
        self.assertEqual(proc.returncode, 0, payload)
        self.assertTrue(output.is_file())

        proc, payload = self.run_cli(
            ["apply", "--file", str(book), "--translations", str(trans_path), "--dry-run"]
        )
        self.assertEqual(proc.returncode, 0, payload)
        self.assertTrue(payload["data"]["dry_run"])

        proc, payload = self.run_cli(
            ["translate", "--file", str(book), "--target-lang", "zh-CN"]
        )
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(payload["err"], "params.invalid")

    def test_output_discipline_and_help(self):
        book = self.make_book()
        proc, payload = self.run_cli(["inspect", "--file", str(book)])
        self.assertEqual(proc.stderr, "")
        self.assertEqual(payload["err"], "ok")
        for command in ("inspect", "extract", "apply"):
            proc = subprocess.run(
                [sys.executable, str(API), command, "--help"],
                capture_output=True,
                text=True,
            )
            self.assertEqual(proc.returncode, 0)
            self.assertIn("usage:", proc.stdout)


if __name__ == "__main__":
    unittest.main()
