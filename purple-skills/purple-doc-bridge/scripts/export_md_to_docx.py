#!/usr/bin/env python3
from __future__ import annotations

import argparse
from collections import Counter
import posixpath
import xml.etree.ElementTree as ET
import zipfile
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import unquote, urlsplit


SKILL_DIR = Path(__file__).resolve().parents[1]
DEFAULT_TEMPLATE = SKILL_DIR / "assets" / "templates" / "gas-solid-fluidization-template.docx"
TEMP_ROOT = Path(tempfile.gettempdir()) / "purple-doc-bridge"


def strip_frontmatter(text: str) -> str:
    """Only remove a leading YAML mapping. Two horizontal rules may enclose ordinary prose."""
    lines = text.splitlines(keepends=True)
    if not lines or lines[0].rstrip() != "---":
        return text
    end = next((i for i, line in enumerate(lines[1:], 1) if line.rstrip() in {"---", "..."}), None)
    if end is None:
        return text
    try:
        import yaml
    except ImportError as exc:
        raise RuntimeError("PyYAML is needed to distinguish frontmatter from horizontal rules") from exc
    try:
        fields = yaml.safe_load("".join(lines[1:end]))
    except yaml.YAMLError:
        return text
    if not isinstance(fields, dict) or not fields or not all(isinstance(k, str) for k in fields):
        return text
    return "".join(lines[end + 1:])


def inline_text(node) -> str:
    if isinstance(node, list):
        return "".join(inline_text(child) for child in node)
    if not isinstance(node, dict):
        return ""
    kind, content = node.get("t"), node.get("c", [])
    if kind == "Str":
        return content
    if kind in {"Space", "SoftBreak", "LineBreak"}:
        return " "
    if kind in {"Code", "Math"}:
        return content[-1]
    return inline_text(content)


def normalize_obsidian(node):
    """Transform parsed markup only, leaving inline code and literal blocks intact."""
    if isinstance(node, list):
        return [normalize_obsidian(child) for child in node]
    if not isinstance(node, dict):
        return node
    kind, content = node.get("t"), node.get("c")
    if kind in {"Code", "CodeBlock", "Math", "RawBlock", "RawInline"}:
        return node
    if kind in {"Link", "Image"} and "wikilink" in content[0][1]:
        if kind == "Link":
            return {"t": "Span", "c": [["", [], []], content[1]]}
        target = content[2][0]
        label = inline_text(content[1])
        suffix = "|" + label if label and label != target else ""
        return {"t": "Str", "c": f"[attachment: {target}{suffix}]"}
    if kind == "Figure" and len(content[2]) == 1:
        block = content[2][0]
        if block["t"] in {"Plain", "Para"} and len(block["c"]) == 1:
            image = block["c"][0]
            if image["t"] == "Image" and "wikilink" in image["c"][0][1]:
                return {"t": "Para", "c": [normalize_obsidian(image)]}
    if kind == "BlockQuote" and content and content[0]["t"] in {"Plain", "Para"}:
        parts = content[0]["c"]
        if parts and parts[0]["t"] == "Str":
            marker = re.match(r"^\[![\w-]+\][+-]?", parts[0]["c"])
            if marker:
                parts[0]["c"] = parts[0]["c"][marker.end():]
                if not parts[0]["c"]:
                    parts.pop(0)
                    if parts and parts[0]["t"] in {"Space", "SoftBreak", "LineBreak"}:
                        parts.pop(0)
                if not parts:
                    content.pop(0)
    return {key: normalize_obsidian(value) for key, value in node.items()}


def read_source_document(path: Path) -> dict:
    """Resolve each source's images before merging Pandoc document trees."""
    text = strip_frontmatter(path.read_text(encoding="utf-8-sig"))
    reader = "markdown-yaml_metadata_block+wikilinks_title_after_pipe"
    result = run(["pandoc", "-f", reader, "-t", "json"], capture=True, input_text=text)
    document = normalize_obsidian(json.loads(result.stdout))
    missing: list[str] = []

    def resolve_images(node: object) -> None:
        if isinstance(node, dict):
            if node.get("t") == "Image":
                target = node["c"][-1][0]
                parsed = urlsplit(target)
                if target and not parsed.scheme and not parsed.netloc and not target.startswith("#"):
                    image_path = (path.parent / unquote(parsed.path)).resolve()
                    if not image_path.is_file():
                        missing.append(f"{path}: {target}")
                    else:
                        node["c"][-1][0] = str(image_path)
            for value in node.values():
                resolve_images(value)
        elif isinstance(node, list):
            for value in node:
                resolve_images(value)

    resolve_images(document)
    if missing:
        joined = "\n".join(missing)
        raise FileNotFoundError(f"unresolved relative image resources:\n{joined}")
    return document


def validate_relative_images(paths: list[Path]) -> None:
    for path in paths:
        read_source_document(path)


def run(cmd: list[str], *, capture: bool = False, input_text: str | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        cmd,
        check=True,
        text=True,
        input=input_text,
        stdout=subprocess.PIPE if capture else None,
        stderr=subprocess.PIPE if capture else None,
    )


def check_content(document: dict, plain: str, path: Path) -> None:
    """Check headings, quantities in visible text and embedded images before publishing."""
    headings = []
    images = 0
    number = re.compile(r"\d+(?:[.．]\d+)?")

    def collect(node):
        nonlocal images
        if isinstance(node, list):
            for child in node:
                collect(child)
        if not isinstance(node, dict):
            return
        kind, value = node.get("t"), node.get("c")
        if kind == "Image":
            images += 1
            return  # alt text need not appear in the body
        if kind == "Header":
            headings.append(node)
        for child in node.values():
            collect(child)

    def render(blocks):
        # Compare the same rendered notation on both sides (e.g. CO₂, 10⁻³ and U_(mf)).
        source = {"pandoc-api-version": document["pandoc-api-version"], "meta": {}, "blocks": blocks}
        return run(["pandoc", "-f", "json", "-t", "plain", "--wrap=none"], capture=True,
                   input_text=json.dumps(source, ensure_ascii=False)).stdout

    collect(document["blocks"])
    compact = "".join(plain.split()).casefold()
    labels = render(headings).splitlines() if headings else []
    missing = [h for h in labels if "".join(h.split()).casefold() not in compact]
    if missing:
        raise RuntimeError(f"Missing headings on DOCX readback: {missing[:5]}")
    lost = Counter(number.findall(render(document["blocks"]))) - Counter(number.findall(plain))
    if lost:
        raise RuntimeError(f"Missing numeric values on DOCX readback: {list(lost)[:8]}")
    if not images:
        return
    with zipfile.ZipFile(path) as package:
        embedded = 0
        for part in ("document", "footnotes", "endnotes"):
            rels = f"word/_rels/{part}.xml.rels"
            if rels not in package.namelist():
                continue
            targets = {r.get("Id"): r.get("Target") for r in ET.fromstring(package.read(rels))
                       if r.get("Type", "").endswith("/image") and r.get("TargetMode") != "External"}
            tree = ET.fromstring(package.read(f"word/{part}.xml"))
            for blip in tree.findall(".//{*}blip"):
                ref = next((v for k, v in blip.attrib.items() if k.endswith("}embed")), None)
                if ref in targets:
                    media = posixpath.normpath(posixpath.join("word", unquote(targets[ref]))).lstrip("/")
                    if media in package.namelist() and package.getinfo(media).file_size:
                        embedded += 1
        if embedded < images:
            raise RuntimeError(f"DOCX media check failed: expected {images} images, embedded {embedded}")


def verify_docx(path: Path, title: str | None, document: dict | None = None) -> str:
    # DOCX Title paragraphs become metadata on readback; standalone includes them.
    result = run(["pandoc", str(path), "-t", "plain", "--standalone", "--wrap=none"], capture=True)
    plain = result.stdout.strip()
    if not plain:
        raise RuntimeError("pandoc plain-text verification returned empty output")
    if title and title not in plain[:2000]:
        raise RuntimeError(f"title not found in DOCX plain-text verification: {title}")
    if document is not None:
        check_content(document, plain, path)
    return plain


def build_docx(
    sources: list[Path],
    output: Path,
    *,
    title: str | None,
    template: Path | None,
    toc: bool,
    verify: bool,
    force: bool,
) -> Path:
    if shutil.which("pandoc") is None:
        raise RuntimeError("pandoc is required but was not found on PATH")

    sources = [source.expanduser().resolve() for source in sources]
    for source in sources:
        if not source.exists():
            raise FileNotFoundError(source)

    if template is not None and not template.exists():
        raise FileNotFoundError(template)

    output = output.expanduser().resolve()
    if output.suffix.lower() != ".docx" or output in sources or (template and output == template.resolve()):
        raise ValueError("Output must be a separate DOCX file")
    if output.exists() and not force:
        raise FileExistsError(f"output already exists; use --force only after confirming overwrite: {output}")
    documents = [read_source_document(source) for source in sources]
    if not documents:
        raise ValueError("at least one Markdown source is required")
    document = documents[0]
    document["blocks"] = [block for item in documents for block in item["blocks"]]
    output.parent.mkdir(parents=True, exist_ok=True)
    TEMP_ROOT.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="export-", dir=TEMP_ROOT) as raw_tmp:
        tmp = Path(raw_tmp)
        source_json = tmp / "source.json"
        temp_docx = tmp / output.name
        source_json.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")

        cmd = ["pandoc", str(source_json), "-f", "json", "-o", str(temp_docx)]
        if template is not None:
            cmd.extend(["--reference-doc", str(template)])
        if title:
            cmd.extend(["--metadata", f"title={title}"])
        if toc:
            cmd.extend(["--toc", "--toc-depth=2"])

        run(cmd)

        if verify:
            verify_docx(temp_docx, title, document)

        with temp_docx.open("rb") as source_file, output.open("wb" if force else "xb") as final:
            shutil.copyfileobj(source_file, final)
        if output.read_bytes() != temp_docx.read_bytes():
            raise OSError("Published DOCX differs from the verified file")

    return output


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Export Purple Sys Markdown to a templated DOCX.")
    parser.add_argument("--source", action="append", required=True, help="Markdown source path. Repeat for multiple files.")
    parser.add_argument("--output", required=True, help="Final DOCX output path.")
    parser.add_argument("--title", help="Document title for metadata and verification.")
    parser.add_argument("--template", default=str(DEFAULT_TEMPLATE), help="DOCX reference template path.")
    parser.add_argument("--no-template", action="store_true", help="Do not pass a pandoc reference-doc.")
    parser.add_argument("--toc", action="store_true", help="Include a table of contents.")
    parser.add_argument("--no-verify", action="store_true", help="Skip pandoc plain-text round-trip verification.")
    parser.add_argument("--force", action="store_true", help="Overwrite an existing output only after explicit confirmation.")
    return parser.parse_args(argv)


def main(argv: list[str]) -> int:
    args = parse_args(argv)
    template = None if args.no_template else Path(args.template).expanduser()
    try:
        output = build_docx(
            [Path(p).expanduser() for p in args.source],
            Path(args.output).expanduser(),
            title=args.title,
            template=template,
            toc=args.toc,
            verify=not args.no_verify,
            force=args.force,
        )
    except Exception as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    print(output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
