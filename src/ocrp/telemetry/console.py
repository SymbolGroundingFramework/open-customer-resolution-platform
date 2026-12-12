"""Console encoding: keep every emitted message ASCII-safe.

The Windows console mangles non-ASCII (em dashes, curly quotes) into replacement
characters. That is cosmetic, but logs are evidence: garbled text is not
evidence. This helper normalises text for the console without touching what is
stored in the database.
"""

from __future__ import annotations

import sys


def ascii_safe(text: str) -> str:
    """Map common typographic characters to ASCII and strip the rest."""
    if text is None:
        return ""
    table = str.maketrans({
        "\u2014": "-", "\u2013": "-", "\u2018": "'", "\u2019": "'",
        "\u201c": '"', "\u201d": '"', "\u2026": "...", "\u00a0": " ",
        "\u2022": "*", "\u20ac": "EUR", "\u00a3": "GBP",
    })
    return text.translate(table).encode("ascii", "replace").decode("ascii")


def configure_stdio() -> None:
    """Make stdout/stderr encoding-safe so evidence logs are never mangled."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
        except (AttributeError, ValueError):
            pass


def say(text: str) -> None:
    print(ascii_safe(text))
