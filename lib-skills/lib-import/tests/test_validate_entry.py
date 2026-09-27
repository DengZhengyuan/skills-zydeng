"""Exercise the validator against isolated LibVault entries."""
from __future__ import annotations

import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/validate_entry.py"
spec = importlib.util.spec_from_file_location("validate_entry", SCRIPT)
validator = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = validator
spec.loader.exec_module(validator)


class EntryValidationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="lib-entry-test-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / "images").mkdir()
        self.main = self.root / "MD - fluid-model.md"
        self.main.write_text("# Fluid model\n\nSource PDF: [[PDF - fluid-model.pdf]]\n")
        (self.root / "PDF - fluid-model.pdf").write_bytes(b"fixture")
        data = {
            "type": "reference_card", "doc_type": "paper", "title": "Fluid model",
            "first_author": [], "corresponding_authors": [], "other_authors": [],
            "year": 2026, "venue": "", "status": "未读", "ai_topics": [], "labels": [],
            "index": [], "created": "2026-09-07",
        }
        (self.root / "RC - fluid-model.md").write_text(
            "---\n" + yaml.safe_dump(data, allow_unicode=True)
            + "---\n[[MD - fluid-model]]\n[[PDF - fluid-model.pdf]]\n"
        )

    def test_model_and_layout_words_in_original_titles_are_valid(self):
        (self.root / "PDF - source_layout.pdf").write_bytes(b"fixture")
        report = validator.validate(self.root)
        self.assertTrue(report.ok, report.errors)

    def test_known_mineru_outputs_are_rejected(self):
        for filename in ["source_middle.json", "source_model.json", "source_content_list.json", "source_layout.pdf", "source_span.pdf"]:
            with self.subTest(filename=filename):
                path = self.root / filename
                path.write_text("{}")
                report = validator.validate(self.root)
                self.assertFalse(report.ok)
                self.assertTrue(any(filename in error for error in report.errors))
                path.unlink()

    def test_missing_images_detected_for_supported_markdown_forms(self):
        for markup in [
            '![](<images/a b.png>)',
            '![](images/a%20b.png "caption")',
            '![][figure]\n\n[figure]: <images/a b.png>',
            '![](images/a(b).png)',
        ]:
            with self.subTest(markup=markup):
                self.main.write_text("# Title\n\n" + markup + "\n")
                report = validator.validate(self.root)
                self.assertTrue(any("missing image" in error for error in report.errors))

    def test_valid_spaced_image_and_code_example(self):
        (self.root / "images/a b.png").write_bytes(b"fixture")
        self.main.write_text("# Title\n\n![](<images/a b.png>)\n\n~~~\n![](images/missing.png)\n~~~\n")
        report = validator.validate(self.root)
        self.assertTrue(report.ok, report.errors)

    def test_validation_is_read_only(self):
        before = {p.relative_to(self.root): p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        validator.validate(self.root)
        after = {p.relative_to(self.root): p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        self.assertEqual(before, after)


if __name__ == "__main__":
    unittest.main()
