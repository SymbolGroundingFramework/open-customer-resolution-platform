"""Guard: the project tree is ASCII-only.

UTF-8 typographic characters (em dash, section sign, arrows, curly quotes)
render as mojibake in Windows consoles and in some editors/viewers. Garbled
evidence is not evidence, and garbled UI text is an accessibility defect, so the
repository is kept ASCII.

If this test fails, run: `python scripts/ascii_clean.py`
"""

from __future__ import annotations

import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[2]
SUFFIXES = {".py", ".js", ".html", ".css", ".md", ".sql", ".csv", ".toml",
            ".yaml", ".yml", ".json", ".txt"}
SKIP_PARTS = {"vendor", "OCRP_v4.1", "data", "artifacts", ".git", "__pycache__",
              ".pytest_cache", "node_modules", "reference", "build", "dist"}


def _project_files() -> list[pathlib.Path]:
    out = []
    for path in ROOT.rglob("*"):
        if not path.is_file() or path.suffix not in SUFFIXES:
            continue
        if any(part in SKIP_PARTS for part in path.parts):
            continue
        out.append(path)
    return out


def test_every_project_file_is_ascii():
    offenders: list[str] = []
    for path in _project_files():
        data = path.read_bytes()
        if any(b > 127 for b in data):
            bad_line = next(
                (i for i, line in enumerate(data.splitlines(), 1)
                 if any(b > 127 for b in line)), 0)
            offenders.append(f"{path.relative_to(ROOT)}:{bad_line}")
    assert not offenders, (
        "non-ASCII bytes found; run `python scripts/ascii_clean.py`. Files: "
        + ", ".join(offenders[:20]))


def test_no_cjk_characters_anywhere():
    """Explicitly: no Chinese/Japanese/Korean text, per project requirement."""
    def is_cjk(ch: str) -> bool:
        o = ord(ch)
        return (0x4E00 <= o <= 0x9FFF or 0x3400 <= o <= 0x4DBF
                or 0xF900 <= o <= 0xFAFF or 0x3040 <= o <= 0x30FF
                or 0xAC00 <= o <= 0xD7AF or 0xFF00 <= o <= 0xFFEF)

    offenders: list[str] = []
    for path in _project_files():
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        if any(is_cjk(ch) for ch in text):
            offenders.append(str(path.relative_to(ROOT)))
    assert not offenders, f"CJK text found in: {offenders}"
