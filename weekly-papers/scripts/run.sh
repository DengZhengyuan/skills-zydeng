#!/bin/bash
set -eu
# All application and data paths are absolute, independent of Codex's working directory.
here="$(cd "$(dirname "$0")" && pwd -P)"
export PYTHONDONTWRITEBYTECODE=1 PYTHONUTF8=1
runtime="${WEEKLY_PAPERS_VENV:-$HOME/Library/Application Support/weekly-papers/venv}"
setup=0
for word in "$@"; do
    case "$word" in
        setup|preview|publish|--pdf) setup=1 ;;
    esac
done

good_python() {
    [ -n "$1" ] && [ -x "$1" ] && "$1" -c 'import sys; sys.exit(sys.version_info < (3,9))' >/dev/null 2>&1
}
py=""
for candidate in "${WEEKLY_PAPERS_PYTHON:-}" "$runtime/bin/python" \
    "$HOME/.cache/codex-runtimes/codex-primary-runtime/dependencies/python/bin/python3" \
    "/opt/homebrew/bin/python3" "/usr/local/bin/python3" "$(command -v python3 || true)"; do
    if good_python "$candidate"; then py="$candidate"; break; fi
done
if [ -z "$py" ]; then
    printf '%s\n' '需要 Python 3.9 或更高版本。可使用 Codex 自带的 Python，或安装 python.org 的 macOS 版本。' >&2
    exit 2
fi
has_pdf() {
    "$1" -c 'import pymupdf,reportlab; from reportlab.graphics.barcode import qrencoder; pymupdf.Font("china-s")' >/dev/null 2>&1
}
if [ "$setup" = 1 ] && ! has_pdf "$py"; then
    if ! good_python "$runtime/bin/python"; then
        if [ -e "$runtime" ] || [ -L "$runtime" ]; then
            echo "原有运行环境需要检查，保留原目录 $runtime" >&2
            exit 2
        fi
        mkdir -p "$(dirname "$runtime")"
        "$py" -m venv "$runtime"
    fi
    py="$runtime/bin/python"
    if ! has_pdf "$py"; then
        echo "正在为本地 PDF 排版准备独立环境 $runtime"
        "$py" -m pip --disable-pip-version-check install --only-binary=:all: "reportlab>=4.2,<5" "PyMuPDF>=1.24.12,<2"
        has_pdf "$py" || { echo 'PDF 排版依赖自检失败。' >&2; exit 1; }
    fi
fi
if [ "${1:-}" = "setup" ]; then
    echo '本机 PDF 排版环境可用。'
    exit 0
fi
exec "$py" "$here/weekly.py" "$@"
