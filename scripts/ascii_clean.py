"""Convert all project files to pure ASCII.

Why: UTF-8 typographic characters (em dash, section sign, arrows) render as
mojibake in Windows consoles and some editors, which is both ugly and bad
evidence. Project source, docs and data are ASCII-only by policy.

This rewrites in place and reports every substitution made.
"""

from __future__ import annotations

import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[1]
SUFFIXES = {".py", ".js", ".html", ".css", ".md", ".sql", ".csv", ".toml",
            ".yaml", ".yml", ".json", ".txt"}
SKIP_PARTS = {"vendor", "OCRP_v4.1", "data", "artifacts", ".git", "__pycache__",
              ".pytest_cache", "node_modules", "reference"}

# Ordered, longest-first replacements. Explicit and reviewable.
REPLACEMENTS = [
    ("\u2014", "-"),        # em dash
    ("\u2013", "-"),        # en dash
    ("\u2212", "-"),        # minus sign
    ("\u2018", "'"),        # left single quote
    ("\u2019", "'"),        # right single quote
    ("\u201c", '"'),        # left double quote
    ("\u201d", '"'),        # right double quote
    ("\u2026", "..."),      # ellipsis
    ("\u2022", "*"),        # bullet
    ("\u2192", "->"),       # right arrow
    ("\u2190", "<-"),       # left arrow
    ("\u00a7", "Sec."),     # section sign
    ("\u00b7", "-"),        # middle dot
    ("\u00d7", "x"),        # multiplication sign
    ("\u2265", ">="),       # >=
    ("\u2264", "<="),       # <=
    ("\u2260", "!="),       # !=
    ("\u00a0", " "),        # non-breaking space
    ("\u20ac", "EUR"),
    ("\u00a3", "GBP"),
    ("\u00e2\u20ac\u201d", "-"),
]


def convert(text: str) -> tuple[str, int]:
    changed = 0
    for src, dst in REPLACEMENTS:
        n = text.count(src)
        if n:
            text = text.replace(src, dst)
            changed += n
    return text, changed


def main() -> int:
    total_files = 0
    total_subs = 0
    remaining: list[str] = []
    for path in sorted(ROOT.rglob("*")):
        if not path.is_file() or path.suffix not in SUFFIXES:
            continue
        if any(part in SKIP_PARTS for part in path.parts):
            continue
        try:
            raw = path.read_bytes()
        except OSError:
            continue
        if not any(b > 127 for b in raw):
            continue
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            text = raw.decode("cp1252", errors="replace")
        new, n = convert(text)
        # Strip any residual non-ASCII with an explicit visible marker so nothing
        # silently disappears.
        leftover = [(i, ch) for i, ch in enumerate(new) if ord(ch) > 127]
        for _, ch in leftover:
            new = new.replace(ch, "?")
        if leftover:
            remaining.append(f"{path.relative_to(ROOT)}: {len(leftover)} residual -> '?'")
        path.write_text(new, encoding="ascii", newline="\n")
        total_files += 1
        total_subs += n
        print(f"ascii: {path.relative_to(ROOT)} ({n} replacements)")

    print(f"\nfiles rewritten: {total_files}, replacements: {total_subs}")
    if remaining:
        print("residual non-ASCII replaced with '?':")
        for r in remaining:
            print("  " + r)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
