"""Read-only acceptance and draft checks against disposable, synthetic vaults."""
import importlib.util
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

import yaml

LIB = Path(__file__).resolve().parents[2]
SCRIPT = LIB / "lib-import/scripts/validate_entry.py"
spec = importlib.util.spec_from_file_location("acceptance_validator", SCRIPT)
validator = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = validator
spec.loader.exec_module(validator)


class AcceptanceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.source = self.root / "01 Sources/Fixture"
        self.image_dir = self.source / "images"
        self.image_dir.mkdir(parents=True)
        self.index = self.root / "02 Index/Doc Types/Doc Types Index.md"
        self.index.parent.mkdir(parents=True)
        self.index.write_text("test index")
        self.profile = self.root / "LIBVAULT-PROFILE.json"
        self.profile.write_text('{"profile":"print-reading-v1"}')
        self.pdf = self.source / "PDF - A.pdf"
        self.pdf.write_bytes(b"test fixture")
        self.main = self.source / "MD - A.md"
        self.main.write_text("# A\n\n- **Source PDF:** [[PDF - A.pdf#page=1|Original]]\n")
        self.rc = self.source / "RC - A.md"
        self.card_links = "[[MD - A]]\n[[PDF - A.pdf]]\n"
        self.write_card("paper")

    def write_card(self, kind, modern=True, **updates):
        schema = validator.schema_for(kind, "print-reading-v1" if modern else None)
        fields = dict.fromkeys(schema["required"])
        fields.update({key: [] for key in schema["lists"]})
        fields.update(type="reference_card", doc_type=kind, title="A")
        if modern:
            fields["reading_plan"] = "精读"
        elif "status" in fields:
            fields["status"] = "在读"
        fields.update(updates)
        self.rc.write_text("---\n" + yaml.safe_dump(fields, allow_unicode=True)
                           + "---\n" + self.card_links)

    def check(self, **kwargs):
        return validator.validate(self.source, strict=True, **kwargs)

    def assert_problem(self, reason):
        report = self.check()
        self.assertFalse(report.ok, report.as_dict())
        self.assertIn(reason, "\n".join(report.errors))

    def test_draft_and_acceptance_cli_do_not_change_source(self):
        self.pdf.unlink()
        self.rc.write_text(self.rc.read_text().replace("[[PDF - A.pdf]]", ""))
        before = {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        for args, expected in [([], 0), (["--strict"], 1)]:
            proc = subprocess.run([sys.executable, "-B", str(SCRIPT), "--source-dir",
                                   str(self.source), "--json", *args], capture_output=True, text=True)
            self.assertEqual(proc.returncode, expected, proc.stderr)
            data = json.loads(proc.stdout)
            self.assertEqual(data["ok"], not expected)
            self.assertIn("no PDF or DOCX", str(data["errors" if expected else "warnings"]))
        self.assertEqual(before, {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()})

    def test_local_image_paths_and_protected_examples(self):
        (self.image_dir / "a b(1).png").write_bytes(b"image")
        self.main.write_text(self.main.read_text() + """
![](<./images/a b(1).png>)

![](images/a%20b(1).png "caption")

![][fig]

[fig]: <images/a b(1).png>

`![](images/no.png)`

~~~
![](other/images/no.png)
~~~
""")
        self.assertTrue(self.check().ok, self.check().errors)

    def test_missing_and_invalid_paths_include_chapters(self):
        other = self.source.parent / "other"
        other.mkdir()
        outside = other / "plot.png"
        outside.write_bytes(b"image")
        (self.image_dir / "link.png").symlink_to(outside)
        chapter = self.source / "chap.01 - A.md"
        for target in ["./images/missing.png", "../other/plot.png", "images/%2e%2e/plot.png",
                       "images/link.png", "https://example.org/plot.png", "images/raw space.png"]:
            with self.subTest(target=target):
                chapter.write_text(f"![]({target})")
                self.assert_problem(chapter.name)

    def test_source_pdf_must_be_after_title_and_belong_to_same_document(self):
        other = self.source.parent / "other"
        other.mkdir()
        (other / self.pdf.name).write_bytes(b"wrong paper")
        for value in ["# Title\n", "Source PDF: [[PDF - A.pdf]]\n# Title",
                      "# A\n\n`Source PDF: [[PDF - A.pdf]]`\n",
                      "# A\n\n# Appendix\n\nSource PDF: [[PDF - A.pdf]]",
                      "# A\n\nSource PDF: [[missing.pdf]]",
                      "# A\n\nSource PDF: [[01 Sources/other/PDF - A.pdf]]",
                      "# A\n\nSource PDF: [Original](https://example.org/PDF-A.pdf)"]:
            with self.subTest(value=value):
                self.main.write_text(value)
                self.assert_problem("Source PDF")
        self.main.write_text("# A\n\n[Source PDF](<PDF - A.pdf>)")
        self.assertTrue(self.check().ok, self.check().errors)

    def test_rc_source_and_main_links_are_separate_from_body_checks(self):
        self.card_links = "[[MD - A]]\n`[[PDF - A.pdf]]`\n"
        self.write_card("paper")
        self.assert_problem("does not link original")
        self.card_links = "[Original](PDF%20-%20A.pdf)\n"
        self.write_card("paper")
        self.assert_problem("main Markdown")
        self.card_links += "[本文](<MD - A.md>)\n[网站](https://example.org/)\n"
        self.write_card("paper")
        self.assertTrue(self.check().ok, self.check().errors)

    def test_primary_pdf_not_silently_replaced_by_supplement(self):
        extra = self.source / "PDF - A - SI.pdf"
        extra.write_bytes(b"additional source")
        self.card_links += "[[PDF - A - SI.pdf]]"
        self.write_card("paper")
        self.main.write_text("# A\n\nSource PDF: [[PDF - A - SI.pdf]]")
        self.assert_problem("primary file")

    def test_book_chapters_are_checked_both_ways(self):
        self.write_card("book")
        self.assert_problem("missing chapter files")
        (self.source / "chap.01 - A.md").write_text("chapter one")
        self.assert_problem("missing chapter link")
        self.main.write_text("# Book\n\n[[chap.01 - A]]\n[[chap.02 - A]]")
        self.assert_problem("invalid chapter link")
        (self.source / "chap.02 - A.md").write_text("chapter two")
        self.assertTrue(self.check().ok, self.check().errors)

    def test_docx_proposal_needs_no_source_pdf(self):
        self.pdf.rename(self.source / "DOCX - A.docx")
        self.main.write_text("# Proposal")
        self.card_links = "[[MD - A]]\n[[DOCX - A.docx]]"
        self.write_card("proposal")
        self.assertTrue(self.check().ok, self.check().errors)

    def test_index_selection_uses_current_profile(self):
        legacy = self.index.with_name("Custom.md")
        self.index.rename(legacy)
        self.assert_problem("Doc Types Index.md")
        self.assertFalse(self.check(index_page="02 Index/Doc Types/Custom.md").ok)
        self.profile.unlink()
        self.write_card("paper", modern=False)
        self.assert_problem("Reference Cards.md")
        self.assertTrue(self.check(index_page="02 Index/Doc Types/Custom.md").ok)

    def test_invalid_plan_type_yields_a_validation_error(self):
        self.write_card("paper", reading_plan=["暂存"])
        self.assert_problem("reading_plan")

    def test_real_reference_templates_for_all_types_are_accepted(self):
        """Catch schema drift between the RC examples and lib-import."""
        for profile in ["print-reading-v1", "legacy"]:
            if profile == "legacy":
                self.profile.unlink()
                self.index.rename(self.index.with_name("Reference Cards.md"))
            reference = LIB / "lib-rc/references" / f"{profile}.md"
            cards = re.findall(r"```yaml\n(.*?)\n```", reference.read_text(), re.S)
            seen = set()
            for card in cards:
                self.rc.write_text(card + "\n" + self.card_links)
                data, _ = validator.parse_frontmatter(self.rc)
                kind = data["doc_type"]
                seen.add(kind)
                with self.subTest(profile=profile, doc_type=kind):
                    if kind in {"book", "manual"}:
                        (self.source / "chap.01 - A.md").write_text("chapter text")
                        self.main.write_text("# A\n\n[[chap.01 - A]]")
                    else:
                        self.main.write_text("# A\n\nSource PDF: [[PDF - A.pdf]]")
                    result = self.check()
                    self.assertTrue(result.ok, result.errors)
            self.assertEqual(seen, set(validator.SCHEMAS))


if __name__ == "__main__":
    unittest.main()
