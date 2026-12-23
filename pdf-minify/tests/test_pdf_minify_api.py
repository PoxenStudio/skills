import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import fitz


SCRIPT = Path(__file__).parents[1] / "scripts" / "pdf_minify_api.py"


class PdfMinifyApiTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.root = Path(self.temp_dir.name)
        self.input_pdf = self.root / "sample.pdf"
        doc = fitz.open()
        page = doc.new_page(width=72, height=144)
        page.insert_text((8, 24), "PDF minify test")
        doc.save(self.input_pdf)
        doc.close()

    def run_cli(self, *args):
        return subprocess.run(
            [sys.executable, str(SCRIPT), *map(str, args)],
            capture_output=True,
            text=True,
            check=False,
        )

    def test_creates_output_without_modifying_input(self):
        output_dir = self.root / "compressed"
        result = self.run_cli(self.input_pdf, "--max-width", "144", "--output-dir", output_dir)

        payload = json.loads(result.stdout)
        output_pdf = output_dir / "sample_minify.pdf"
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(payload["err"], "ok")
        self.assertEqual(Path(payload["data"]["output_file"]), output_pdf.resolve())
        self.assertGreater(payload["data"]["output_size_bytes"], 0)
        self.assertTrue(self.input_pdf.is_file())
        output_doc = fitz.open(output_pdf)
        self.addCleanup(output_doc.close)
        self.assertEqual(len(output_doc), 1)

    def test_invalid_quality_returns_parameter_error(self):
        result = self.run_cli(self.input_pdf, "--quality", "101")

        self.assertEqual(result.returncode, 2)
        self.assertEqual(json.loads(result.stdout)["err"], "params.invalid")

    def test_missing_input_returns_json_error(self):
        missing = self.root / "missing.pdf"
        result = self.run_cli(missing)

        self.assertEqual(result.returncode, 1)
        self.assertEqual(json.loads(result.stdout)["err"], "pdf.not_found")

    def test_invalid_pdf_returns_json_error(self):
        invalid_pdf = self.root / "invalid.pdf"
        invalid_pdf.write_text("not a PDF", encoding="utf-8")
        result = self.run_cli(invalid_pdf)

        self.assertEqual(result.returncode, 1)
        self.assertEqual(json.loads(result.stdout)["err"], "pdf.invalid")

    def test_dry_run_reports_preview_without_claiming_pdf_output(self):
        output_dir = self.root / "previews"
        result = self.run_cli(
            self.input_pdf,
            "--dry-run-pages",
            "1",
            "--output-dir",
            output_dir,
        )

        payload = json.loads(result.stdout)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIsNone(payload["data"]["output_file"])
        self.assertTrue((output_dir / "sample_preview_0001.png").is_file())


if __name__ == "__main__":
    unittest.main()
