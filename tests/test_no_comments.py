import io
import tokenize
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

PY_DIRS = ("app", "deploy", "scripts", "tests")
TEXT_DIRS = ("app", "deploy")

MARKERS = {
    ".js": ("//", "/*"),
    ".css": ("/*", "//"),
    ".html": ("<!--",),
    ".c": ("//", "/*"),
    ".sh": ("#",),
    ".service": ("#",),
    ".timer": ("#",),
    ".conf": ("#",),
    ".rules": ("#",),
}

ALLOWED_PY = ("# noqa", "# type:")

C_HEADER = "#include"


def _files(dirs, suffixes):
    for d in dirs:
        base = ROOT / d
        if not base.is_dir():
            continue
        for path in sorted(base.rglob("*")):
            if path.is_file() and path.suffix in suffixes and "__pycache__" not in path.parts:
                yield path


def _rel(path):
    return path.relative_to(ROOT).as_posix()


def _python_hits(path):
    source = path.read_text(encoding="utf-8")
    hits = []
    for tok in tokenize.generate_tokens(io.StringIO(source).readline):
        if tok.type != tokenize.COMMENT:
            continue
        line = tok.start[0]
        if line == 1 and tok.string.startswith("#!"):
            continue
        if tok.string.startswith(ALLOWED_PY):
            continue
        hits.append(f"{_rel(path)}:{line}")
    return hits


def _text_hits(path):
    markers = MARKERS[path.suffix]
    hits = []
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    for number, line in enumerate(lines, start=1):
        stripped = line.lstrip()
        if number == 1 and stripped.startswith("#!"):
            continue
        if stripped.startswith(C_HEADER):
            continue
        if stripped.startswith(markers):
            hits.append(f"{_rel(path)}:{number}")
    return hits


def find_comments():
    hits = []
    for path in _files(PY_DIRS, {".py"}):
        hits.extend(_python_hits(path))
    for path in _files(TEXT_DIRS, set(MARKERS)):
        hits.extend(_text_hits(path))
    return hits


def test_no_code_comments():
    hits = find_comments()
    assert not hits, "Code comments found (notes for agents go in the brain):\n" + "\n".join(hits)
