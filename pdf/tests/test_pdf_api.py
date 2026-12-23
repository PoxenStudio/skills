import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import pymupdf


SCRIPT = Path(__file__).parents[1] / "scripts" / "pdf_api.py"


class PdfApiTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.root = Path(self.temp_dir.name)
        self.pdf_path = self.root / "sample.pdf"
        self._create_pdf(self.pdf_path)

    def _create_pdf(self, path, pages=2, with_image=True):
        doc = pymupdf.open()
        for index in range(pages):
            page = doc.new_page(width=72, height=144)
            if index == 0:
                page.insert_text((8, 20), "PDF sample")
                if with_image:
                    image = pymupdf.Pixmap(
                        pymupdf.csRGB, pymupdf.IRect(0, 0, 30, 15), False
                    )
                    image.clear_with(255)
                    page.insert_image(
                        pymupdf.Rect(8, 30, 38, 45),
                        stream=image.tobytes("png"),
                    )
        doc.set_metadata(
            {
                "title": "Original title",
                "author": "Original author",
                "subject": "Original subject",
            }
        )
        doc.save(path)
        doc.close()

    def run_cli(self, *args):
        return subprocess.run(
            [sys.executable, str(SCRIPT), *map(str, args)],
            capture_output=True,
            text=True,
            check=False,
        )

    def run_json(self, *args):
        result = self.run_cli(*args)
        self.assertNotEqual(result.returncode, 2, result.stderr)
        self.assertTrue(result.stdout, result.stderr)
        return result, json.loads(result.stdout)

    def test_info_defaults_to_first_ten_capped_at_document_length(self):
        result, payload = self.run_json("info", "--file", self.pdf_path)

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(payload["err"], "ok")
        self.assertEqual(payload["data"]["page_count"], 2)
        self.assertEqual(
            [page["page"] for page in payload["data"]["pages"]], [1, 2]
        )
        self.assertEqual(payload["data"]["metadata"]["title"], "Original title")
        self.assertEqual(
            payload["data"]["pages"][0]["fonts"][0]["encoding"], "WinAnsiEncoding"
        )
        self.assertEqual(payload["data"]["pages"][0]["images"][0]["format"], "png")
        self.assertEqual(payload["data"]["pages"][0]["images"][0]["width"], 30)
        self.assertEqual(payload["data"]["pages"][0]["images"][0]["xres"], 96)
        self.assertEqual(
            payload["data"]["pages"][0]["images"][0]["bits_per_component"], 8
        )

    def test_info_accepts_explicit_page_selection(self):
        third_page_pdf = self.root / "three-pages.pdf"
        self._create_pdf(third_page_pdf, pages=5)

        result, payload = self.run_json(
            "info", "--file", third_page_pdf, "--pages", "2,4-5"
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            [page["page"] for page in payload["data"]["pages"]], [2, 4, 5]
        )

    def test_invalid_page_selections_return_parameter_error(self):
        for page_spec in ("0", "11", "2,2", "5-3", "1,,2"):
            with self.subTest(page_spec=page_spec):
                result = self.run_cli(
                    "info", "--file", self.pdf_path, "--pages", page_spec
                )
                self.assertEqual(result.returncode, 2)
                self.assertEqual(json.loads(result.stdout)["err"], "params.invalid")

    def test_metadata_set_preserves_unspecified_fields_and_source(self):
        result, payload = self.run_json(
            "metadata",
            "set",
            "--file",
            self.pdf_path,
            "--title",
            "Updated title",
        )

        expected_output = self.root / "sample_updated.pdf"
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(payload["data"]["output"], str(expected_output.resolve()))
        self.assertTrue(expected_output.is_file())
        self.assertEqual(
            pymupdf.open(self.pdf_path).metadata["title"], "Original title"
        )
        updated_doc = pymupdf.open(expected_output)
        self.addCleanup(updated_doc.close)
        self.assertEqual(updated_doc.metadata["title"], "Updated title")
        self.assertEqual(updated_doc.metadata["author"], "Original author")

    def test_metadata_set_can_atomically_update_source_when_explicit(self):
        result, payload = self.run_json(
            "metadata",
            "set",
            "--file",
            self.pdf_path,
            "--title",
            "In-place title",
            "--output",
            self.pdf_path,
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(payload["data"]["output"], str(self.pdf_path.resolve()))
        updated_doc = pymupdf.open(self.pdf_path)
        self.addCleanup(updated_doc.close)
        self.assertEqual(updated_doc.metadata["title"], "In-place title")

    def test_metadata_set_requires_at_least_one_field(self):
        result = self.run_cli("metadata", "set", "--file", self.pdf_path)

        self.assertEqual(result.returncode, 2)
        self.assertEqual(json.loads(result.stdout)["err"], "params.invalid")

    def test_metadata_get_handles_empty_optional_fields(self):
        blank_pdf = self.root / "blank.pdf"
        doc = pymupdf.open()
        doc.new_page()
        doc.save(blank_pdf)
        doc.close()

        result, payload = self.run_json("metadata", "get", "--file", blank_pdf)

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(payload["err"], "ok")
        self.assertEqual(payload["data"]["metadata"]["title"], "")
        self.assertIsNone(payload["data"]["metadata"]["encryption"])

    def test_export_writes_png_and_jpeg_at_requested_dpi(self):
        for image_format, signature in (
            ("png", b"\x89PNG\r\n\x1a\n"),
            ("jpeg", b"\xff\xd8\xff"),
        ):
            with self.subTest(image_format=image_format):
                output_dir = self.root / image_format
                result, payload = self.run_json(
                    "pages",
                    "export",
                    "--file",
                    self.pdf_path,
                    "--pages",
                    "2",
                    "--format",
                    image_format,
                    "--dpi",
                    "100",
                    "--output-dir",
                    output_dir,
                )

                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(payload["data"]["exported"], 1)
                image_path = Path(payload["data"]["files"][0]["file"])
                self.assertEqual(image_path.read_bytes()[: len(signature)], signature)
                pixmap = pymupdf.Pixmap(image_path)
                self.assertEqual((pixmap.width, pixmap.height), (100, 200))

    def test_invalid_dpi_and_missing_file_return_json_errors(self):
        result = self.run_cli(
            "pages",
            "export",
            "--file",
            self.pdf_path,
            "--dpi",
            "0",
        )
        self.assertEqual(result.returncode, 2)
        self.assertEqual(json.loads(result.stdout)["err"], "params.invalid")

        result = self.run_cli(
            "pages",
            "export",
            "--file",
            self.pdf_path,
            "--dpi",
            "1201",
        )
        self.assertEqual(result.returncode, 2)
        self.assertEqual(json.loads(result.stdout)["err"], "params.invalid")

        missing = self.root / "missing.pdf"
        result = self.run_cli("info", "--file", missing)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(json.loads(result.stdout)["err"], "pdf.not_found")

        invalid_pdf = self.root / "invalid.pdf"
        invalid_pdf.write_text("not a PDF", encoding="utf-8")
        result = self.run_cli("metadata", "get", "--file", invalid_pdf)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(json.loads(result.stdout)["err"], "pdf.invalid")

    def test_info_handles_page_without_images(self):
        no_image_pdf = self.root / "no-image.pdf"
        self._create_pdf(no_image_pdf, with_image=False)

        result, payload = self.run_json(
            "info", "--file", no_image_pdf, "--pages", "2"
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(payload["data"]["pages"][0]["images"], [])


if __name__ == "__main__":
    unittest.main()
