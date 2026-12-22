#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import unquote

try:
    import yaml
    from markdown_it import MarkdownIt
except ImportError as exc:
    raise SystemExit("PyYAML and markdown-it-py are required; use an environment with both packages installed.") from exc


READING_STATES = {"未读", "在读", "已读"}
READING_PLANS = {"未筛选", "暂存", "精读"}
SCHEMAS: dict[str, dict[str, set[str]]] = {
    "paper": {
        "required": {
            "type",
            "doc_type",
            "title",
            "first_author",
            "corresponding_authors",
            "other_authors",
            "year",
            "venue",
            "status",
            "ai_topics",
            "labels",
            "index",
            "created",
        },
        "lists": {"first_author", "corresponding_authors", "other_authors", "ai_topics", "labels", "index"},
    },
    "thesis": {
        "required": {
            "type",
            "doc_type",
            "title",
            "author",
            "supervisor",
            "year",
            "institution",
            "status",
            "ai_topics",
            "labels",
            "index",
            "created",
        },
        "lists": {"author", "supervisor", "ai_topics", "labels", "index"},
    },
    "manual": {
        "required": {
            "type",
            "doc_type",
            "title",
            "target_type",
            "target_name",
            "vendor",
            "version",
            "year",
            "index",
            "created",
        },
        "lists": {"index"},
    },
    "book": {
        "required": {
            "type",
            "doc_type",
            "title",
            "creators",
            "year",
            "publisher",
            "edition",
            "index",
            "created",
        },
        "lists": {"creators", "index"},
    },
    "proposal": {
        "required": {"type", "doc_type", "title", "author", "year", "index", "created"},
        "lists": {"index"},
    },
    "other": {
        "required": {"type", "doc_type", "title", "read_status", "topics", "index", "created", "updated"},
        "lists": {"topics", "index"},
    },
}
FORBIDDEN_FRONTMATTER_LINK_FIELDS = {"source_note", "source_pdf", "source_docx"}
INTERMEDIATE_PATTERN = re.compile(
    r"(?:^|[_-])(?:middle|model|content)(?:[_-]?list)?\.json$"
    r"|(?:^|[_-])(?:layout|span)\.pdf$",
    re.IGNORECASE,
)
WIKILINK_PATTERN = re.compile(r"\[\[([^\]|#]+)(?:#[^\]|]+)?(?:\|[^\]]+)?\]\]")


def local_path(raw: str) -> str:
    """Drop literal URL fragments before decoding encoded filename characters."""
    return unquote(raw.split("#", 1)[0].split("?", 1)[0])


def image_targets(text: str, *, malformed: list[str] | None = None) -> list[str]:
    """Collect every parsed destination, including nonlocal and out-of-tree ones."""
    targets = []
    for block in MarkdownIt("commonmark").parse(text):
        for node in block.children or []:
            if node.type == "image":
                targets.append(local_path(node.attrGet("src") or ""))
            elif malformed is not None and node.type == "text" and re.search(r"!\[[^\]]*\][(\[]", node.content):
                malformed.append(node.content[:120])
    return targets


def check_images(source_dir: Path, path: Path, text: str, report: Report, required: list[str]) -> None:
    images = source_dir / "images"
    malformed = []
    targets = image_targets(text, malformed=malformed)
    for fragment in malformed:
        required.append(f"unparsed Markdown image in {path.name}: {fragment}")
    for target in targets:
        relative = Path(target)
        try:
            if relative.is_absolute() or relative.parts[:1] != ("images",) or ".." in relative.parts:
                raise ValueError
            image = (source_dir / relative).resolve()
            if not image.is_relative_to(images):
                raise ValueError
            if not image.is_file():
                report.errors.append(f"missing image referenced by {path.name}: {target}")
        except (OSError, ValueError, RuntimeError):
            report.errors.append(f"invalid image path in {path.name}, expected local images/: {target[:160]}")


def link_lines(text: str):
    """Yield visible lines and links, omitting fenced and inline code examples."""
    after_title = seen_title = False
    for block in MarkdownIt("commonmark").parse(text):
        if block.type == "heading_open":
            after_title = False
        elif block.type == "heading_close" and block.tag == "h1" and not seen_title:
            after_title = seen_title = True
        if block.type != "inline":
            continue
        visible, links = [], []
        for node in block.children or []:
            if node.type == "text":
                visible.append(node.content)
                links.extend(WIKILINK_PATTERN.findall(node.content))
            elif node.type == "link_open":
                links.append(node.attrGet("href") or "")
            elif node.type in {"hardbreak", "softbreak"}:
                yield after_title, "".join(visible).strip(), links
                visible, links = [], []
        yield after_title, "".join(visible).strip(), links


def is_mineru_intermediate(path: Path, source_dir: Path) -> bool:
    # The formal source prefix identifies the user's original, even if its title
    # contains words such as "model" or ends in "_layout".
    if path.parent == source_dir and path.name.startswith(("PDF - ", "DOCX - ", "MD - ", "RC - ", "chap.")):
        return False
    return bool(INTERMEDIATE_PATTERN.search(path.name))


@dataclass
class Report:
    source_dir: str
    doc_type: str | None = None
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    checks: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors

    def as_dict(self) -> dict[str, object]:
        return {
            "ok": self.ok,
            "source_dir": self.source_dir,
            "doc_type": self.doc_type,
            "errors": self.errors,
            "warnings": self.warnings,
            "checks": self.checks,
        }


def parse_frontmatter(path: Path) -> tuple[dict[str, object], str]:
    text = path.read_text(encoding="utf-8")
    match = re.match(r"^---\r?\n(.*?)\r?\n---(?:\r?\n|$)", text, re.DOTALL)
    if not match:
        raise ValueError("missing or malformed YAML frontmatter")
    data = yaml.safe_load(match.group(1))
    if not isinstance(data, dict) or not all(isinstance(k, str) for k in data):
        raise ValueError("frontmatter must be a YAML mapping with string keys")
    return data, text[match.end() :]


def has_frontmatter(path: Path) -> bool:
    return path.read_text(encoding="utf-8").startswith("---")


def linked_file(source_dir: Path, target: str) -> Path | None:
    target = local_path(target.strip())
    if not target or Path(target).is_absolute() or re.match(r"^[a-zA-Z][\w+.-]*:", target):
        return None
    vault_root = find_vault_root(source_dir)
    for directory in (source_dir, vault_root):
        if directory is None:
            continue
        for name in (target, target + ".md"):
            try:
                candidate = (directory / name).resolve()
                if candidate.is_relative_to(vault_root or source_dir) and candidate.is_file():
                    return candidate
            except (ValueError, OSError, RuntimeError):
                continue
    return None


def resolve_wikilink(source_dir: Path, target: str) -> bool:
    return linked_file(source_dir, target) is not None


def check_main_links(main: Path, doc_type: str | None, sources: list[Path],
                     chapters: list[Path], issues: list[str]) -> None:
    rows = list(link_lines(main.read_text(encoding="utf-8")))
    if doc_type == "paper":
        pdfs = {p for p in sources if p.suffix.lower() == ".pdf"}
        targets = [target for after_h1, label, links in rows
                   if after_h1 and re.match(r"^Source\s+PDFs?\s*(?:[:：]|$)", label, re.I)
                   for target in links]
        if not targets:
            issues.append(f"{main.name}: missing Source PDF link after H1")
        linked = {target: linked_file(main.parent, target) for target in targets}
        for target, destination in linked.items():
            if destination not in pdfs:
                issues.append(f"{main.name}: Source PDF must link this entry's original PDF: {target}")
        primary = main.with_name("PDF - " + main.stem.removeprefix("MD - ") + ".pdf")
        if targets and primary in pdfs and primary not in linked.values():
            issues.append(f"{main.name}: Source PDF missing primary file: {primary.name}")
    elif doc_type in {"book", "manual"}:
        if not chapters:
            issues.append(f"{main.name}: missing chapter files for {doc_type}")
        links = {t: linked_file(main.parent, t) for _, _, targets in rows for t in targets}
        for target, destination in links.items():
            if Path(local_path(target)).name.startswith("chap.") and destination not in chapters:
                issues.append(f"{main.name}: invalid chapter link: {target}")
        for chapter in chapters:
            if chapter not in links.values():
                issues.append(f"{main.name}: missing chapter link: {chapter.name}")


def find_vault_root(source_dir: Path) -> Path | None:
    for candidate in (source_dir, *source_dir.parents):
        if (candidate / "01 Sources").is_dir() and (
            (candidate / "02 Index").is_dir() or (candidate / "LIBVAULT-PROFILE.json").is_file()
        ):
            return candidate
    return None


def active_profile(source_dir: Path) -> str | None:
    root = find_vault_root(source_dir)
    path = root / "LIBVAULT-PROFILE.json" if root else None
    if path is None or not path.exists():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("LIBVAULT-PROFILE.json must contain an object")
    if "profile" in data and not isinstance(data["profile"], str):
        raise ValueError("LIBVAULT-PROFILE.json profile must be a string")
    return data.get("profile")


def schema_for(doc_type: str, profile: str | None) -> dict[str, set[str]]:
    schema = {key: set(value) for key, value in SCHEMAS[doc_type].items()}
    if profile == "print-reading-v1":
        schema["required"] -= {"status", "read_status"}
        schema["required"] |= {"reading_plan", "labels", "index"}
        schema["lists"] |= {"labels", "index"}
    return schema


def validate(source_dir: Path, *, strict: bool = False, index_page: str | None = None) -> Report:
    source_dir = source_dir.expanduser().resolve()
    report = Report(source_dir=str(source_dir))
    required = report.errors if strict else report.warnings
    report.checks.append("mode: strict" if strict else "mode: draft")
    if not source_dir.is_dir():
        report.errors.append(f"source directory does not exist: {source_dir}")
        return report

    rc_files = sorted(source_dir.glob("RC - *.md"))
    main_files = sorted(source_dir.glob("MD - *.md"))
    chapter_files = sorted(source_dir.glob("chap.*.md"))
    if len(rc_files) != 1:
        report.errors.append(f"expected exactly one RC file, found {len(rc_files)}")
    if len(main_files) != 1:
        report.errors.append(f"expected exactly one main Markdown file, found {len(main_files)}")
    if not rc_files:
        return report

    rc_path = rc_files[0]
    try:
        profile = active_profile(source_dir)
        frontmatter, rc_body = parse_frontmatter(rc_path)
    except (ValueError, yaml.YAMLError) as exc:
        report.errors.append(f"{rc_path.name}: {exc}")
        return report

    doc_type = frontmatter.get("doc_type")
    report.doc_type = doc_type if isinstance(doc_type, str) else None
    if frontmatter.get("type") != "reference_card":
        report.errors.append("RC type must be reference_card")
    if report.doc_type not in SCHEMAS:
        report.errors.append(f"unsupported or missing doc_type: {doc_type!r}")
    else:
        schema = schema_for(report.doc_type, profile)
        keys = set(frontmatter)
        missing = sorted(schema["required"] - keys)
        if missing:
            report.errors.append(f"missing required frontmatter fields: {', '.join(missing)}")
        if report.doc_type != "other":
            unexpected = sorted(keys - schema["required"])
            if unexpected:
                report.errors.append(f"unexpected fields for strict {report.doc_type} schema: {', '.join(unexpected)}")
        for key in sorted(schema["lists"]):
            if key in frontmatter and not isinstance(frontmatter[key], list):
                report.errors.append(f"{key} must be a YAML list")

    legacy_links = sorted(FORBIDDEN_FRONTMATTER_LINK_FIELDS & set(frontmatter))
    if legacy_links:
        report.errors.append(f"source links must be in RC body, not frontmatter: {', '.join(legacy_links)}")

    if profile == "print-reading-v1":
        if not isinstance(frontmatter.get("reading_plan"), str) or frontmatter["reading_plan"] not in READING_PLANS:
            report.errors.append("reading_plan must be 未筛选, 暂存, or 精读")
        if {"status", "read_status"} & set(frontmatter):
            report.errors.append("print-reading-v1 must not contain status or read_status")
    elif report.doc_type in {"paper", "thesis"}:
        if not isinstance(frontmatter.get("status"), str) or frontmatter["status"] not in READING_STATES:
            report.errors.append("status must be 未读, 在读, or 已读")
    if profile != "print-reading-v1" and report.doc_type == "other":
        if not isinstance(frontmatter.get("read_status"), str) or frontmatter["read_status"] not in READING_STATES:
            report.errors.append("read_status must be 未读, 在读, or 已读")
    if report.doc_type in {"manual", "book", "proposal"} and (
        "status" in frontmatter or "read_status" in frontmatter
    ):
        report.errors.append(f"{report.doc_type} must not contain reading status")

    for path in [*main_files, *chapter_files]:
        if has_frontmatter(path):
            report.errors.append(f"source Markdown must not contain frontmatter: {path.name}")
        check_images(source_dir, path, path.read_text(encoding="utf-8"), report, required)

    intermediate_files = [
        path.relative_to(source_dir).as_posix()
        for path in source_dir.rglob("*") if path.is_file() and is_mineru_intermediate(path, source_dir)
    ]
    if intermediate_files:
        report.errors.append(f"MinerU intermediate files found: {', '.join(sorted(intermediate_files))}")

    links = [t for _, _, targets in link_lines(rc_body) for t in targets
             if not re.match(r"^(?:[a-zA-Z][\w+.-]*:|#|//)", t)]
    resolved = {target: linked_file(source_dir, target) for target in links}
    broken_links = [target for target, path in resolved.items() if path is None]
    if broken_links:
        report.errors.append(f"broken RC body links: {', '.join(sorted(broken_links))}")
    if main_files:
        if main_files[0] not in resolved.values():
            required.append("RC body does not link this entry's main Markdown file")
        if main_files[0].stem.removeprefix("MD - ") != rc_path.stem.removeprefix("RC - "):
            required.append("RC and main Markdown filenames must have the same doc-key")

    source_files = sorted(
        path for path in source_dir.iterdir()
        if path.is_file() and path.suffix.lower() in {".pdf", ".docx"}
        and not is_mineru_intermediate(path, source_dir)
    )
    if not source_files:
        required.append("no PDF or DOCX source file found")
    for original in source_files:
        if original not in resolved.values():
            required.append(f"RC body does not link original: {original.name}")
    for main in main_files:
        check_main_links(main, report.doc_type, source_files, chapter_files, required)

    vault_root = find_vault_root(source_dir)
    if vault_root is None:
        required.append("could not locate LibVault root; Import log and index pages were not checked")
    else:
        if not (vault_root / "98 Logs" / "Import.md").is_file():
            report.warnings.append("98 Logs/Import.md does not exist")
        if profile == "print-reading-v1":
            index_name = "02 Index/Doc Types/Doc Types Index.md"
        else:
            index_name = index_page or "02 Index/Doc Types/Reference Cards.md"
        index = (vault_root / index_name).resolve()
        if not index.is_relative_to(vault_root) or not index.is_file():
            required.append(f"{index_name} Dataview page does not exist inside the vault")

    report.checks.extend(
        [
            f"RC: {rc_path.name}",
            f"main Markdown files: {len(main_files)}",
            f"chapter files: {len(chapter_files)}",
            f"source files: {len(source_files)}",
            f"RC body local links: {len(links)}",
        ]
    )
    return report


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Read-only validation for one LibVault source folder.")
    parser.add_argument("--source-dir", required=True, help="Path to one LibVault document source folder.")
    parser.add_argument("--strict", action="store_true", help="Require originals, RC and body links, and the index before recording a successful import.")
    parser.add_argument("--index-page", help="Vault-relative full RC index page for legacy vaults only.")
    parser.add_argument("--json", action="store_true", help="Emit JSON instead of a text report.")
    return parser.parse_args(argv)


def main(argv: list[str]) -> int:
    args = parse_args(argv)
    report = validate(Path(args.source_dir), strict=args.strict, index_page=args.index_page)
    if args.json:
        print(json.dumps(report.as_dict(), ensure_ascii=False, indent=2, default=str))
    else:
        print("OK" if report.ok else "FAILED")
        print(f"source_dir: {report.source_dir}")
        print(f"doc_type: {report.doc_type or 'unknown'}")
        for label, items in (("errors", report.errors), ("warnings", report.warnings), ("checks", report.checks)):
            if items:
                print(f"{label}:")
                for item in items:
                    print(f"- {item}")
    return 0 if report.ok else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
