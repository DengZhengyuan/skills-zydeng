#!/usr/bin/env python3
from __future__ import annotations

import argparse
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
    if not text.startswith("---"):
        return text
    lines = text.splitlines()
    for index in range(1, len(lines)):
        if lines[index].strip() == "---":
            return "\n".join(lines[index + 1 :]).lstrip() + "\n"
    return text


def normalize_wikilinks(text: str) -> str:
    text = re.sub(r"!\[\[([^\]]+)\]\]", lambda m: f"[attachment: {m.group(1).strip()}]", text)

    def replace_link(match: re.Match[str]) -> str:
        target = match.group(1).strip()
        if "|" in target:
            return target.split("|", 1)[1].strip()
        return target

    return re.sub(r"\[\[([^\]]+)\]\]", replace_link, text)


def flatten_callouts(text: str) -> str:
    output: list[str] = []
    callout_marker = re.compile(r"^>\s*\[![A-Za-z0-9_-]+\][+-]?\s*(.*)$")
    for line in text.splitlines():
        marker = callout_marker.match(line)
        if marker:
            title = marker.group(1).strip()
            if title:
                output.append(f"> {title}")
            continue
        if line.startswith("> "):
            output.append(line[2:])
        elif line == ">":
            output.append("")
        else:
            output.append(line)
    return "\n".join(output).rstrip() + "\n"


def read_source_document(path: Path) -> dict:
    """Resolve each source's images before merging Pandoc document trees."""
    text = path.read_text(encoding="utf-8")
    text = flatten_callouts(normalize_wikilinks(strip_frontmatter(text)))
    result = run(["pandoc", "-f", "markdown", "-t", "json"], capture=True, input_text=text)
    document = json.loads(result.stdout)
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


def verify_docx(path: Path, title: str | None) -> str:
    # DOCX Title paragraphs become metadata on readback; standalone includes them.
    result = run(["pandoc", str(path), "-t", "plain", "--standalone"], capture=True)
    plain = result.stdout.strip()
    if not plain:
        raise RuntimeError("pandoc plain-text verification returned empty output")
    if title and title not in plain[:2000]:
        raise RuntimeError(f"title not found in DOCX plain-text verification: {title}")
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
            verify_docx(temp_docx, title)

        shutil.copy2(temp_docx, output)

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
