#!/usr/bin/env python3
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import quote

try:
    import yaml
    from markdown_it import MarkdownIt
except ImportError as exc:
    raise SystemExit("PyYAML and markdown-it-py are required; use an environment with both packages installed.") from exc


TEMP_ROOT = Path(tempfile.gettempdir()) / "purple-doc-bridge"
PYTHON_DOCX_AVAILABLE = True
try:
    import docx
except Exception:
    PYTHON_DOCX_AVAILABLE = False
    docx = None  # type: ignore[assignment]


def run(cmd: list[str], *, capture: bool = False) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        cmd,
        check=True,
        text=True,
        stdout=subprocess.PIPE if capture else None,
        stderr=subprocess.PIPE if capture else None,
    )


def extract_with_pandoc(path: Path) -> tuple[str, list[tuple[Path, bytes]]]:
    with tempfile.TemporaryDirectory(prefix="import-", dir=TEMP_ROOT) as raw_tmp:
        tmp = Path(raw_tmp)
        extracted = tmp / "extracted.md"
        media_root = tmp / "extracted-media"
        run(
            [
                "pandoc",
                str(path),
                "-f",
                "docx",
                "-t",
                "markdown",
                "--wrap=none",
                f"--extract-media={media_root}",
                "-o",
                str(extracted),
            ]
        )
        text = extracted.read_text(encoding="utf-8").strip("\n")
        media_files: list[tuple[Path, bytes]] = []
        for media_path in sorted(path for path in media_root.rglob("*") if path.is_file()):
            relative = media_path.relative_to(media_root)
            if relative.parts and relative.parts[0] == "media":
                relative = Path(*relative.parts[1:])
            markdown_target = Path("images") / relative
            text = text.replace(str(media_path), markdown_target.as_posix())
            media_files.append((relative, media_path.read_bytes()))
        return text, media_files


def extract_with_python_docx(path: Path) -> tuple[str, list[tuple[Path, bytes]]]:
    if not PYTHON_DOCX_AVAILABLE or docx is None:
        raise RuntimeError("python-docx is not available for fallback extraction")
    document = docx.Document(str(path))
    parts: list[str] = []
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    for element in document.element.body:
        if element.tag.endswith("}p"):
            text = Paragraph(element, document).text.strip()
            if text:
                parts.append(text)
            continue
        if not element.tag.endswith("}tbl"):
            continue
        table = Table(element, document)
        rows: list[list[str]] = []
        for row in table.rows:
            rows.append([cell.text.strip().replace("\n", " ") for cell in row.cells])
        if rows:
            width = max(len(row) for row in rows)
            normalized = [row + [""] * (width - len(row)) for row in rows]
            parts.append("")
            parts.append("| " + " | ".join(normalized[0]) + " |")
            parts.append("| " + " | ".join(["---"] * width) + " |")
            for row in normalized[1:]:
                parts.append("| " + " | ".join(row) + " |")
    return "\n\n".join(parts).strip(), []


def extract_docx(path: Path) -> tuple[str, list[tuple[Path, bytes]]]:
    TEMP_ROOT.mkdir(parents=True, exist_ok=True)
    try:
        return extract_with_pandoc(path)
    except (OSError, subprocess.CalledProcessError) as exc:
        fallback = extract_with_python_docx(path)
        print(
            f"warning: Pandoc extraction failed ({exc}); used python-docx text fallback. "
            "Images, equations, hyperlinks and some formatting may be missing; verify against the original DOCX.",
            file=sys.stderr,
        )
        return fallback


def normalize_chinese_quotes(text: str) -> str:
    text = text.replace(r"\"", '"')
    output: list[str] = []
    in_code_block = False
    quote_pattern = re.compile(r'"([^"\n]*[\u4e00-\u9fff][^"\n]*)"')
    for line in text.splitlines():
        if line.strip().startswith("```"):
            in_code_block = not in_code_block
            output.append(line)
            continue
        if in_code_block:
            output.append(line)
            continue
        output.append(quote_pattern.sub(lambda match: f"“{match.group(1)}”", line))
    return "\n".join(output)


def normalize_markdown_structure(text: str, *, title: str) -> str:
    """Apply prose cleanup without touching fenced or indented code blocks."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = text.splitlines(keepends=True)
    ranges = sorted(
        token.map for token in MarkdownIt("commonmark").parse(text)
        if token.type in {"fence", "code_block"} and token.map
    )
    chunks: list[str] = []
    cursor = 0
    for start, end in ranges:
        if start < cursor:
            continue
        chunks.append(normalize_prose("".join(lines[cursor:start])))
        chunks.append("".join(lines[start:end]))
        cursor = end
    chunks.append(normalize_prose("".join(lines[cursor:])))
    return remove_duplicate_opening_title("".join(chunks).strip("\n"), title=title)


def normalize_prose(text: str) -> str:
    if not text:
        return text
    # Literal spans can include tabs, escaped quotes and examples of headings.
    spans: list[str] = []
    prefix = "\u0000literal-"
    while prefix in text:
        prefix += "-"

    def reserve(match: re.Match[str]) -> str:
        spans.append(match.group(0))
        return f"{prefix}{len(spans) - 1}\u0000"

    text = re.sub(r"(?<!\x60)(\x60+)(?!\x60).*?(?<!\x60)\1(?!\x60)", reserve, text, flags=re.S)
    lines = text.replace("\r\n", "\n").replace("\r", "\n").splitlines()
    normalized: list[str] = []

    for raw_line in lines:
        line = raw_line.replace("\t", "   ").rstrip()
        stripped = line.strip()

        if not stripped:
            normalized.append("")
            continue

        section = re.fullmatch(r"\*\*([一二三四五六七八九十]+、[^*]+)\*\*", stripped)
        if section:
            normalized.append(f"## {section.group(1).strip()}")
            continue

        subsection = re.fullmatch(r"（([一二三四五六七八九十]+)）(.+)", stripped)
        if subsection:
            normalized.append(f"### （{subsection.group(1)}）{subsection.group(2).strip()}")
            continue

        # A full-width (or escaped) decimal point between digits is not a list marker.
        numbered = re.match(r"^(\s*)(\d+)(?:、|(?:．|\\\.)(?!\d))\s*(.+)$", line)
        if numbered:
            normalized.append(f"{numbered.group(1)}{numbered.group(2)}. {numbered.group(3).strip()}")
            continue

        normalized.append(line)

    normalized = normalize_list_spacing(normalized)
    text = "\n".join(normalized)
    text = normalize_chinese_quotes(text)
    text = re.sub(re.escape(prefix) + r"(\d+)\x00", lambda m: spans[int(m[1])], text)
    return text + ("\n" if lines else "")


def is_ordered_list_item(line: str) -> bool:
    return bool(re.match(r"^\s*\d+\.\s+", line))


def is_heading_or_list(line: str) -> bool:
    stripped = line.strip()
    return stripped.startswith("#") or is_ordered_list_item(line) or stripped.startswith("- ")


def list_item_needs_continuation(line: str) -> bool:
    stripped = line.strip()
    if not is_ordered_list_item(stripped):
        return False
    content = re.sub(r"^\d+\.\s+", "", stripped)
    return len(content) <= 24 and not content.endswith(("。", "；", "，", "：", ".", ";", ",", ":"))


def previous_nonempty(lines: list[str], index: int) -> str:
    for cursor in range(index - 1, -1, -1):
        if lines[cursor].strip():
            return lines[cursor]
    return ""


def next_nonempty(lines: list[str], index: int) -> str:
    for cursor in range(index + 1, len(lines)):
        if lines[cursor].strip():
            return lines[cursor]
    return ""


def normalize_list_spacing(lines: list[str]) -> list[str]:
    compacted: list[str] = []
    for index, line in enumerate(lines):
        if line.strip():
            prev = previous_nonempty(lines, index)
            if list_item_needs_continuation(prev) and not is_heading_or_list(line):
                compacted.append(f"   {line.strip()}")
            else:
                compacted.append(line)
            continue

        prev = previous_nonempty(lines, index)
        nxt = next_nonempty(lines, index)
        if is_ordered_list_item(prev) and is_ordered_list_item(nxt):
            continue
        compacted.append(line)
    return compacted


def remove_duplicate_opening_title(text: str, *, title: str) -> str:
    lines = text.splitlines()
    first_index = next((index for index, line in enumerate(lines) if line.strip()), None)
    if first_index is None:
        return text
    if lines[first_index].startswith(("    ", "\t")):
        return text

    first = lines[first_index].strip().lstrip("#").strip()
    normalized_title = title
    if normalized_title[:8].isdigit() and len(normalized_title) > 9:
        normalized_title = normalized_title[9:].strip()
    normalized_title = re.sub(r"（[^）]*稿）$", "", normalized_title).strip()

    if first == title or (normalized_title and first == normalized_title):
        del lines[first_index]
        return "\n".join(lines).strip("\n")
    return text


def yaml_scalar(value: str) -> str:
    # JSON strings are valid YAML scalars, including backslashes and reserved words.
    return json.dumps(value, ensure_ascii=False)


def find_material_template(vault: Path, material_type: str) -> Path:
    template_dirs = [
        vault / "99 Template" / "Material",
        vault / "99 Templates" / "Material",
    ]
    target = f"{material_type} template".casefold()
    note_fallback: Path | None = None
    for template_dir in template_dirs:
        if not template_dir.exists():
            continue
        for candidate in template_dir.glob("*.md"):
            if candidate.stem.casefold() == target:
                return candidate
            if candidate.stem.casefold() == "note template":
                note_fallback = candidate
    if note_fallback is not None:
        return note_fallback
    raise FileNotFoundError(f"No Purple Sys Material template found for material_type={material_type}")


def render_template_frontmatter(
    template_text: str,
    *,
    material_type: str,
    status: str,
    project: str,
    created: str,
) -> str:
    lines = template_text.replace("\r\n", "\n").replace("\r", "\n").splitlines()
    start = next((index for index, line in enumerate(lines) if line.strip() == "---"), None)
    if start is None:
        raise ValueError("Material template has no YAML frontmatter")
    end = next((index for index in range(start + 1, len(lines)) if lines[index].strip() == "---"), None)
    if end is None:
        raise ValueError("Material template frontmatter is not closed")

    values = {
        "type": "material",
        "material_type": material_type,
        "status": status,
        "project": project,
        "created": created,
    }
    body_lines = lines[start + 1 : end]
    body = "\n".join(body_lines) + "\n"
    root = yaml.compose(body)
    if not isinstance(root, yaml.MappingNode):
        raise ValueError("Material template frontmatter must be a YAML mapping")
    rendered: list[str] = []
    seen: set[str] = set()
    cursor = 0
    for key_node, value_node in root.value:
        key = key_node.value
        if key not in values:
            continue
        if key in seen:
            raise ValueError(f"duplicate Material template field: {key}")
        seen.add(key)
        if not isinstance(value_node, (yaml.ScalarNode, yaml.SequenceNode)):
            raise ValueError(f"unsupported template type for {key}: expected scalar or list")
        first_line = key_node.start_mark.line
        last_line = value_node.end_mark.line + (1 if value_node.end_mark.column else 0)
        last_line = max(first_line + 1, last_line)
        rendered.extend(body_lines[cursor:first_line])
        value = values[key]
        if isinstance(value_node, yaml.SequenceNode):
            encoded = json.dumps([value] if value else [], ensure_ascii=False)
        else:
            encoded = yaml_scalar(value)
        rendered.append(f"{key}: {encoded}")
        cursor = last_line
    rendered.extend(body_lines[cursor:])

    for key in ("type", "material_type", "status", "project", "created"):
        if key not in seen:
            rendered.append(f"{key}: {yaml_scalar(values[key])}".rstrip())

    return "\n".join(["---", *rendered, "---", ""])


def safe_filename(title: str) -> str:
    return title.replace("/", "-").replace(":", "：").strip()


def resolve_output(vault: Path, title: str, output: str | None) -> Path:
    if output:
        raw = Path(output).expanduser()
        return raw if raw.is_absolute() else vault / raw
    return vault / "03 Material" / f"{safe_filename(title)}.md"


def require_within(path: Path, root: Path, *, label: str) -> None:
    try:
        path.resolve().relative_to(root.resolve())
    except ValueError as exc:
        raise ValueError(f"{label} must stay inside {root}: {path}") from exc


def write_material(
    docx_path: Path,
    vault: Path,
    *,
    title: str,
    output: str | None,
    material_type: str,
    status: str,
    project: str,
    created: str,
    attach_original: bool,
    daily_note: str | None,
    force: bool,
    force_attachment: bool = False,
) -> Path:
    if not docx_path.exists():
        raise FileNotFoundError(docx_path)

    vault = vault.expanduser().resolve()
    conventions = vault / "SYSTEM-CONVENTIONS.md"
    if not conventions.exists():
        raise FileNotFoundError(f"Purple Sys conventions not found: {conventions}")
    conventions_text = conventions.read_text(encoding="utf-8")
    if "type: material" not in conventions_text or "material_type:" not in conventions_text:
        raise ValueError("SYSTEM-CONVENTIONS.md does not expose the expected Material contract")

    template = find_material_template(vault, material_type)
    template_text = template.read_text(encoding="utf-8")

    output_path = resolve_output(vault, title, output).resolve()
    material_root = (vault / "03 Material").resolve()
    require_within(material_root, vault, label="Material root")
    require_within(output_path, material_root, label="Material output")
    if output_path.suffix.lower() != ".md" or output_path == docx_path.resolve():
        raise ValueError("Material output must be a separate Markdown file")
    if force_attachment and not attach_original:
        raise ValueError("--force-attachment requires --attach-original")
    if output_path.exists() and not force:
        raise FileExistsError(f"Material note already exists; use --force only after confirming overwrite: {output_path}")

    frontmatter = render_template_frontmatter(
        template_text, material_type=material_type, status=status, project=project, created=created,
    )
    extracted_text, media_files = extract_docx(docx_path)
    if not extracted_text.strip():
        raise ValueError("DOCX extraction produced no body; refusing to create an empty Material note")
    body = normalize_markdown_structure(extracted_text, title=title)
    daily_path: Path | None = None
    daily_backlink = f"[[{output_path.stem}]]"
    daily_text = ""
    if daily_note:
        daily_path = Path(daily_note).expanduser()
        if not daily_path.is_absolute():
            daily_path = vault / daily_path
        daily_path = daily_path.resolve()
        require_within(daily_path, vault, label="Daily note")
        if daily_path in (output_path, docx_path.resolve()):
            raise ValueError("Daily backlink destination must be separate from both source and Material")
        if not daily_path.exists():
            raise FileNotFoundError(f"Daily note does not exist; refusing to create it implicitly: {daily_path}")
        daily_text = daily_path.read_text(encoding="utf-8")

    media_destinations: list[tuple[Path, bytes]] = []
    note_key = hashlib.sha256(output_path.name.encode("utf-8")).hexdigest()[:16]
    for relative, content in media_files:
        media_name = f"{hashlib.sha256(content).hexdigest()[:16]}-{relative.name}"
        media_target = Path("images") / note_key / media_name
        destination = output_path.parent / media_target
        require_within(destination, output_path.parent / "images", label="Extracted media")
        require_within(destination, material_root, label="Extracted media")
        old_target = (Path("images") / relative).as_posix()
        body = body.replace(old_target, quote(media_target.as_posix(), safe="/"))
        if destination.exists() and destination.read_bytes() != content:
            raise FileExistsError(
                f"extracted media path contains different content; refusing to overwrite: {destination}"
            )
        media_destinations.append((destination, content))

    output_path.parent.mkdir(parents=True, exist_ok=True)
    attachment_line = ""
    if attach_original:
        attachment_dir = vault / "03 Material" / "attachments"
        attachment_path = attachment_dir / docx_path.name
        require_within(attachment_path, material_root, label="Original attachment")
        if attachment_path.is_symlink() or attachment_path.resolve() in (output_path, daily_path):
            raise ValueError("Original attachment must be a separate regular file")
        same_file = attachment_path.exists() and attachment_path.samefile(docx_path)
        identical = same_file or (attachment_path.exists() and attachment_path.read_bytes() == docx_path.read_bytes())
        if attachment_path.exists() and not identical and not force_attachment:
            raise FileExistsError(
                f"attachment differs; --force covers only the note. Confirm --force-attachment: {attachment_path}"
            )
        if not identical:
            attachment_dir.mkdir(parents=True, exist_ok=True)
            with docx_path.open("rb") as src, attachment_path.open("wb" if force_attachment else "xb") as dst:
                shutil.copyfileobj(src, dst)
            if attachment_path.read_bytes() != docx_path.read_bytes():
                raise OSError("Copied attachment differs from the source DOCX")
        attachment_line = f"\n## 来源文件\n\n- [[03 Material/attachments/{attachment_path.name}]]\n\n"

    text = frontmatter
    text += f"# {title}\n"
    text += attachment_line
    if body:
        text += "\n" + body.strip("\n") + "\n"
    for destination, content in media_destinations:
        destination.parent.mkdir(parents=True, exist_ok=True)
        if not destination.exists():
            with destination.open("xb") as handle:
                handle.write(content)
        if destination.read_bytes() != content:
            raise OSError(f"Extracted media readback differs: {destination}")
    with output_path.open("w" if force else "x", encoding="utf-8") as handle:
        handle.write(text)
    if output_path.read_text(encoding="utf-8") != text:
        raise OSError(f"Material note readback differs: {output_path}")

    if daily_path is not None:
        if daily_backlink not in daily_text:
            with daily_path.open("a", encoding="utf-8") as handle:
                handle.write(f"\n- 新增 Material：{daily_backlink}\n")
            if daily_backlink not in daily_path.read_text(encoding="utf-8"):
                raise OSError(f"Missing backlink in Daily note: {daily_path}")

    return output_path


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Import a DOCX into Purple Sys 03 Material.")
    parser.add_argument("--docx", required=True, help="Source DOCX path.")
    parser.add_argument("--title", required=True, help="Material note title.")
    parser.add_argument("--vault", required=True, help="Confirmed current Purple Sys vault path.")
    parser.add_argument("--output", help="Output markdown path, absolute or relative to vault.")
    parser.add_argument("--material-type", default="note", help="Purple Sys material_type value.")
    parser.add_argument("--status", default="inbox", help="Purple Sys status value.")
    parser.add_argument("--project", default="", help="Purple Sys project value.")
    parser.add_argument("--created", default=dt.date.today().isoformat(), help="Created date.")
    parser.add_argument("--attach-original", action="store_true", help="Copy original DOCX to 03 Material/attachments.")
    parser.add_argument("--daily-note", help="Optional daily note path to append a short backlink.")
    parser.add_argument("--force", action="store_true", help="Replace only the explicitly approved Material note.")
    parser.add_argument("--force-attachment", action="store_true", help="With --attach-original, allow replacing this specific attachment.")
    return parser.parse_args(argv)


def main(argv: list[str]) -> int:
    args = parse_args(argv)
    try:
        output = write_material(
            Path(args.docx).expanduser(),
            Path(args.vault).expanduser(),
            title=args.title,
            output=args.output,
            material_type=args.material_type,
            status=args.status,
            project=args.project,
            created=args.created,
            attach_original=args.attach_original,
            daily_note=args.daily_note,
            force=args.force,
            force_attachment=args.force_attachment,
        )
    except Exception as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    print(output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
