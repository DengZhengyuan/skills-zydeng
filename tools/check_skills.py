"""Validate an isolated copy of exactly the staged tree, or review local edits."""
from __future__ import annotations

import argparse
import ast
import concurrent.futures
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from urllib.parse import unquote
import zipfile

import yaml

ROOT = Path(__file__).resolve().parents[1]
EXCLUDE = (".git", ".venv", "__pycache__", "*.pyc", ".DS_Store", ".pytest_cache", "xcrun_db")
VALIDATOR = Path(os.environ.get("CODEX_HOME", Path.home() / ".codex")) / "skills/.system/skill-creator/scripts"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT)


def staged_snapshot(destination):
    tree = git("write-tree").decode().strip()
    modes = git("ls-tree", "-r", "-z", tree).split(b"\0")
    for item in filter(None, modes):
        header, name = item.decode().split("\t", 1)
        require(header.split()[0] in ("100644", "100755"), f"请核对链接或子模块 {name}")
        require(not any(part in EXCLUDE or part.startswith(".env") for part in Path(name).parts)
                and not name.endswith((".pem", ".key", ".pyc", ".bundle")), f"请移出运行文件或凭据 {name}")
    data = git("archive", "--format=zip", "--prefix=my-skills/", tree)
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        require(archive.testzip() is None, "暂存快照校验失败")
        for item in archive.infolist():
            p = Path(archive.extract(item, destination.parent))
            if not item.is_dir() and (item.external_attr >> 16) & 0o111:
                p.chmod(0o700)
    return tree, data


def validate(folder):
    sys.path.insert(0, str(VALIDATOR))
    from quick_validate import validate_skill
    readme = (folder / "README.md").read_text()
    names = set()
    entries = sorted(folder.rglob("SKILL.md"))
    require(entries, "未找到技能")
    for p in entries:
        name = p.parent.name
        valid, message = validate_skill(p.parent)
        require(valid, f"{name} {message}")
        text = p.read_text()
        meta = yaml.safe_load(text.split("---", 2)[1])
        require(meta["name"] == name and name not in names, f"目录名不匹配或名称重复 {p}")
        names.add(name)
        require(str(p.relative_to(folder)) in readme, f"请补充 README 目录 {name}")
        cfg = yaml.safe_load((p.parent / "agents/openai.yaml").read_text())
        require(isinstance(cfg, dict) and isinstance(cfg.get("interface"), dict), f"{name} 缺少界面设置")
        ui = cfg["interface"]
        require(ui.get("display_name") and 25 <= len(ui.get("short_description", "")) <= 64
                and "$" + name in ui.get("default_prompt", ""), f"请核对 {name} 的界面说明")
        for path in re.findall(r'(?:\]\(|`)((?:scripts|references|agents|assets|tests)/[a-zA-Z0-9._%/-]+)(?=[)`#])', text):
            target = (p.parent / unquote(path)).resolve()
            require(target.is_relative_to(p.parent) and target.exists(), f"资源缺失 {name}/{path}")
    for path in re.findall(r'\]\(([^)]+/SKILL.md)\)', readme):
        require((folder / path).is_file(), f"README 中的入口失效 {path}")
    for p in sorted(folder.rglob("*.py")):
        ast.parse(p.read_text(), filename=str(p))
    for p in sorted(folder.rglob("*.json")):
        json.loads(p.read_text())
    print(f"技能入口、界面、资源、Python 和 JSON 已核对，共 {len(names)} 个技能", flush=True)
    return [p.parent for p in entries if (p.parent / "tests").is_dir()]


def test(skill):
    result = subprocess.run([sys.executable, "-B", "-m", "unittest", "discover", "-s", "tests"],
                            cwd=skill, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            timeout=360)
    total = re.search(r"^Ran (\d+) tests? in ", result.stdout, re.M)
    require(not result.returncode and total and int(total[1]) > 0 and "skipped=" not in result.stdout,
            f"{skill.name} 测试不完整\n{result.stdout[-3200:]}")
    print(f"{skill.name}  {total[1]} 项通过", flush=True)
    return int(total[1])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--staged", action="store_true", help="检查 Git 暂存内容，通过后保存私有 ZIP")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="skills-check-") as temp:
        folder = Path(temp).resolve() / "my-skills"
        if args.staged:
            tree, data = staged_snapshot(folder)
        else:
            shutil.copytree(ROOT, folder, ignore=shutil.ignore_patterns(*EXCLUDE), symlinks=True)
            require(not any(p.is_symlink() for p in folder.rglob("*")), "请核对技能仓库中的符号链接")
        suites = validate(folder)
        require(suites, "未发现测试套件")
        with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
            print(f"{len(suites)} 个技能，共 {sum(pool.map(test, suites))} 项测试通过", flush=True)
    if args.staged:
        require(tree == git("write-tree").decode().strip(), "测试期间暂存内容改变，请重新检查")
        store = Path.home() / ".agents/skill-backups"
        store.mkdir(mode=0o700, parents=True, exist_ok=True)
        require(not store.is_symlink(), "请核对备份目录")
        archive = store / ("my-skills-" + tree + ".zip")
        if not archive.exists():
            with tempfile.NamedTemporaryFile(dir=store) as f:
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
                os.link(f.name, archive)
        # A git archive of a tree uses the current timestamp. Compare the members.
        with zipfile.ZipFile(archive) as actual, zipfile.ZipFile(io.BytesIO(data)) as expected:
            require(actual.namelist() == expected.namelist()
                    and all(actual.read(k) == expected.read(k) for k in expected.namelist()), "备份内容不符")
        print("暂存快照已核对", archive, hashlib.sha256(archive.read_bytes()).hexdigest()[:12])


if __name__ == "__main__":
    main()
