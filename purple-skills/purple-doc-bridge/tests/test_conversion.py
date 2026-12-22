"""Regression checks using isolated notes, templates and real DOCX packages."""
from __future__ import annotations

import contextlib
import importlib.util
import io
import shutil
import struct
import sys
import tempfile
import unittest
import zipfile
import zlib
from pathlib import Path
from unittest.mock import patch

import docx
import yaml
from markdown_it import MarkdownIt

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


def load(name):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


exporter = load("export_md_to_docx")
importer = load("import_docx_to_material")


def png(rgb):
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xffffffff)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(b"\0" + bytes(rgb)))
        + chunk(b"IEND", b"")
    )


def image_targets(markdown):
    result = []
    for token in MarkdownIt("commonmark").parse(markdown):
        for child in token.children or []:
            if child.type == "image":
                result.append(child.attrGet("src"))
    return result


class ConversionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="purple-bridge-test-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.vault = self.root / "vault"
        self.vault.mkdir()
        (self.vault / "SYSTEM-CONVENTIONS.md").write_text("type: material\nmaterial_type: note\n")
        template_dir = self.vault / "99 Template/Material"
        template_dir.mkdir(parents=True)
        (template_dir / "Note Template.md").write_text(
            "---\ntype: material\nmaterial_type: note\nproject:\n  - OldProject\n"
            "status: inbox\ntags:\n  - keep\ncreated: 2020-01-01\n---\n"
        )

    def source(self, folder, color):
        parent = self.root / folder
        (parent / "images").mkdir(parents=True)
        blob = png(color)
        (parent / "images/shared.png").write_bytes(blob)
        note = parent / "source.md"
        note.write_text(f"# {folder}\n\n![{folder}](images/shared.png)\n")
        return note, blob

    def export(self, notes, filename="output.docx", template=None):
        if not shutil.which("pandoc"):
            self.fail("pandoc is required for DOCX regression checks")
        return exporter.build_docx(
            notes, self.root / filename, title="Conversion check", template=template,
            toc=False, verify=True, force=False,
        )

    def import_note(self, source, title, **overrides):
        options = dict(
            title=title, output=None, material_type="note", status="inbox", project="NewProject",
            created="2026-09-07", attach_original=False, daily_note=None, force=False,
        )
        options.update(overrides)
        return importer.write_material(source, self.vault, **options)

    def test_merge_keeps_both_sources_images(self):
        a, red = self.source("A", (255, 0, 0))
        b, blue = self.source("B", (0, 0, 255))
        output = self.export([a, b])
        with zipfile.ZipFile(output) as package:
            media = [package.read(name) for name in package.namelist() if name.startswith("word/media/")]
        self.assertIn(red, media)
        self.assertIn(blue, media)
        text = exporter.verify_docx(output, "Conversion check")
        self.assertIn("A", text)
        self.assertIn("B", text)

    def test_image_spaces_percent_encoding_parentheses_and_reference(self):
        image = self.root / "plot (中文).png"
        blob = png((0, 255, 0))
        image.write_bytes(blob)
        note = self.root / "spaces.md"
        note.write_text(
            '# Images\n\n![a](<plot (中文).png> "caption")\n\n'
            '![b](plot%20%28%E4%B8%AD%E6%96%87%29.png)\n\n'
            '![c][figure]\n\n[figure]: <plot (中文).png>\n'
        )
        output = self.export([note])
        with zipfile.ZipFile(output) as package:
            self.assertIn(blob, [package.read(n) for n in package.namelist() if n.startswith("word/media/")])

    def test_missing_image_fails_before_output(self):
        note = self.root / "broken.md"
        note.write_text('![missing](<missing plot.png>)\n')
        with self.assertRaises(FileNotFoundError):
            self.export([note])
        self.assertFalse((self.root / "output.docx").exists())

    def test_image_example_in_code_is_not_checked_as_resource(self):
        note = self.root / "example.md"
        note.write_text("# Example\n\n~~~markdown\n![](missing.png)\n~~~\n")
        self.export([note])

    def test_bundled_template_round_trip(self):
        note = self.root / "templated.md"
        note.write_text("# 验证章节\n\n中文正文与 CFD-DEM。\n")
        output = self.export([note], template=exporter.DEFAULT_TEMPLATE)
        self.assertIn("验证章节", exporter.verify_docx(output, "Conversion check"))

    def test_horizontal_rules_do_not_delete_first_section_or_rewrite_code(self):
        note = self.root / "boundaries.md"
        note.write_text(
            "---\n\n# Results\n\n0.15 m/s\n\n---\n\n# End\n\n0.33 m/s\n\n"
            "~~~txt\n[[x|y]]\n> beta\n~~~\n\n\x60[[code|alias]]\x60\n\n"
            "[[real|display]]\n\n> [!tip]+ 提示\n> 内容\n\n![[plot.png]]\n"
        )
        for index, template in enumerate((None, exporter.DEFAULT_TEMPLATE)):
            output = self.export([note], f"rules-{index}.docx", template=template)
            plain = exporter.verify_docx(output, "Conversion check")
            for expected in ("Results", "0.15 m/s", "0.33 m/s", "[[x|y]]", "> beta",
                             "[[code|alias]]", "display", "提示", "[attachment: plot.png]"):
                self.assertIn(expected, plain)
            self.assertNotIn("[!tip]", plain)
            self.assertNotIn("[[real", plain)

    def test_mapping_metadata_only_and_scientific_heading(self):
        body = "    literal\n\n# 气速 CO~2~ 与 $U_{mf}$\n\n正文 0.15 m/s\n"
        text = "---\nproject: [[示例]]\nstatus: inbox\n---\n" + body
        self.assertEqual(exporter.strip_frontmatter(text), body)
        for prose in ("---\n\n正文\n\n---\n", "----\n\n正文\n---\n", "---\n\n# 标题\n\n---\n"):
            self.assertEqual(exporter.strip_frontmatter(prose), prose)
        note = self.root / "frontmatter.md"
        note.write_text(text)
        plain = exporter.verify_docx(self.export([note]), "Conversion check")
        self.assertNotIn("inbox", plain)
        self.assertIn("0.15 m/s", plain)
        self.assertIn("literal", plain)

    def test_readback_rejects_missing_headings_numbers_and_images(self):
        note = self.root / "source.md"
        note.write_text("# Pressure\n\n0.15 m/s and 0.15 m/s\n")
        source = exporter.read_source_document(note)
        output = self.export([note])
        with self.assertRaisesRegex(RuntimeError, "headings"):
            exporter.check_content(source, "0.15 m/s and 0.15 m/s", output)
        with self.assertRaisesRegex(RuntimeError, "numeric"):
            exporter.check_content(source, "Pressure\n0.15 m/s and 0.16 m/s", output)
        image, _ = self.source("Image", (0, 0, 255))
        with self.assertRaisesRegex(RuntimeError, "media"):
            exporter.check_content(exporter.read_source_document(image), "Image", output)

    def test_word_decimal_and_list_markers_are_distinct(self):
        src = self.root / "decimal.docx"
        document = docx.Document()
        for line in ("0．15 m/s，0.15 m/s", "0.20 m/s", "2．低速", "3、正常示例"):
            document.add_paragraph(line)
        document.save(src)
        text = self.import_note(src, "数值测试").read_text()
        self.assertIn("0．15 m/s，0.15 m/s\n\n0.20 m/s", text)
        self.assertIn("2. 低速\n3. 正常示例", text)

    def test_title_removal_preserves_code_indentation_and_literal_quotes(self):
        literal = '    \\"中文\\"\n    1、literal\n\n文本 \x60"不替换"\x60 与 "替换"'
        normalized = importer.normalize_markdown_structure("# Demo\n\n" + literal, title="Demo")
        self.assertEqual(normalized, literal.replace('"替换"', '“替换”'))

    def test_separate_note_and_attachment_overwrite_permissions(self):
        src = self.root / "same.docx"
        def create(value):
            doc = docx.Document()
            doc.add_paragraph(value)
            doc.save(src)
        create("旧内容")
        note = self.import_note(src, "Example", attach_original=True)
        attachment = note.parent / "attachments" / src.name
        before = (note.read_bytes(), attachment.read_bytes())
        create("新内容")
        for flags in (dict(force=True), dict(force_attachment=True)):
            with self.assertRaises(FileExistsError):
                self.import_note(src, "Example", attach_original=True, **flags)
            self.assertEqual(before, (note.read_bytes(), attachment.read_bytes()))
        self.import_note(src, "Example", force=True, attach_original=True, force_attachment=True)
        self.assertIn("新内容", note.read_text())
        self.assertEqual(attachment.read_bytes(), src.read_bytes())
        # No extra approval is needed for reuse of an identical attachment.
        self.import_note(src, "Example", force=True, attach_original=True)
        with self.assertRaises(ValueError):
            self.import_note(src, "Another", force_attachment=True)

    def test_frontmatter_replaces_complete_list_and_preserves_other_fields(self):
        template = "---\n# Keep this comment\nproject:\n  - OldProject\n  - Other\nstatus: old\ntags:\n  - keep\nextra: |\n  untouched\n---\n"
        result = importer.render_template_frontmatter(
            template, material_type="note", status="inbox", project="NewProject", created="2026-09-07",
        )
        data = yaml.safe_load(result.split("---", 2)[1])
        self.assertEqual(data["project"], ["NewProject"])
        self.assertEqual(data["tags"], ["keep"])
        self.assertEqual(data["extra"], "untouched\n")
        self.assertIn("# Keep this comment", result)
        self.assertNotIn("OldProject", result)

    def test_frontmatter_preserves_scalar_and_empty_list_types(self):
        for source, value, expected in [
            ('project: "old"', 'A: "B" \\ C', 'A: "B" \\ C'),
            ("project: []", "", []),
            ("project: [old]", "New", ["New"]),
            ("project: >\n  Old\n  Project", "New", "New"),
        ]:
            with self.subTest(source=source):
                result = importer.render_template_frontmatter(
                    f"---\n{source}\nstatus: inbox\n---\n",
                    material_type="note", status="inbox", project=value, created="2026-09-07",
                )
                self.assertEqual(yaml.safe_load(result.split("---", 2)[1])["project"], expected)

    def test_cleanup_preserves_code_and_cleans_prose(self):
        fence = chr(96) * 3
        for block in [
            f'{fence}text\n**一、literal**\n1、literal\n\t\\"中文\\"\n{fence}\n',
            '~~~~text\n**一、literal**\n~~~\n~~~~\n',
            '    **一、literal**\n    \\"中文\\"\n',
        ]:
            with self.subTest(block=block):
                text = f"**一、章节**\n\n{block}\n**二、正文**\n"
                result = importer.normalize_markdown_structure(text, title="Title")
                self.assertIn(block.rstrip("\n"), result)
                self.assertIn("## 一、章节", result)
                self.assertIn("## 二、正文", result)
        block = "    **一、literal**\n"
        self.assertEqual(importer.normalize_markdown_structure(block, title="Title"), block.rstrip("\n"))

    def test_import_keeps_leading_code_indentation(self):
        source = self.root / "input.docx"
        source.write_bytes(b"fixture")
        with patch.object(importer, "extract_docx", return_value=("    Literal title\n    1、literal\n", [])):
            note = self.import_note(source, "Literal title")
        body = note.read_text().split("---", 2)[2]
        self.assertIn("\n    Literal title\n    1、literal\n", body)

    def test_import_media_isolated_and_other_notes_survive_force(self):
        a, red = self.source("A", (255, 0, 0))
        b, blue = self.source("B", (0, 0, 255))
        doc_a = self.export([a], "a.docx")
        doc_b = self.export([b], "b.docx")
        note_a = self.import_note(doc_a, "Material A")
        note_b = self.import_note(doc_b, "Material B")
        targets_a = image_targets(note_a.read_text())
        targets_b = image_targets(note_b.read_text())
        self.assertTrue(targets_a and targets_b)
        self.assertNotEqual(targets_a, targets_b)
        self.assertEqual((note_a.parent / targets_a[0]).read_bytes(), red)
        self.assertEqual((note_b.parent / targets_b[0]).read_bytes(), blue)
        self.import_note(doc_b, "Material A", force=True)
        self.assertEqual((note_b.parent / targets_b[0]).read_bytes(), blue)
        self.assertEqual(yaml.safe_load(note_a.read_text().split("---", 2)[1])["project"], ["NewProject"])

    def test_overwrite_refusal_and_daily_backlink_idempotence(self):
        note, _ = self.source("A", (255, 0, 0))
        source = self.export([note])
        daily = self.vault / "today.md"
        daily.write_text("# Today\n")
        material = self.import_note(source, "Example", daily_note="today.md")
        original = material.read_bytes()
        with self.assertRaises(FileExistsError):
            self.import_note(source, "Example")
        self.assertEqual(material.read_bytes(), original)
        self.import_note(source, "Example", force=True, daily_note="today.md")
        self.assertEqual(daily.read_text().count("[[Example]]"), 1)

    def test_fallback_preserves_paragraph_table_order_and_reports_loss(self):
        source = self.root / "fallback.docx"
        document = docx.Document()
        document.add_paragraph("Before")
        document.add_table(rows=1, cols=1).cell(0, 0).text = "Table content"
        document.add_paragraph("After")
        document.save(source)
        stderr = io.StringIO()
        with patch.object(importer, "extract_with_pandoc", side_effect=FileNotFoundError("pandoc")), contextlib.redirect_stderr(stderr):
            text, media = importer.extract_docx(source)
        self.assertLess(text.index("Before"), text.index("Table content"))
        self.assertLess(text.index("Table content"), text.index("After"))
        self.assertEqual(media, [])
        self.assertIn("Images, equations, hyperlinks", stderr.getvalue())

    def test_import_rejects_output_outside_material(self):
        source = self.root / "placeholder.docx"
        source.write_bytes(b"not read")
        with self.assertRaises(ValueError):
            self.import_note(source, "Example", output="outside.md")
        self.assertFalse((self.vault / "outside.md").exists())


if __name__ == "__main__":
    unittest.main()
