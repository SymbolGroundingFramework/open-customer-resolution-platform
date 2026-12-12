"""Reinstall smoke: throwaway venv + clean install + full test suite.

Runs on Windows or Linux with no platform-specific tooling:

    python3 scripts/reinstall_smoke.py        # Linux/macOS
    py -3.12 scripts/reinstall_smoke.py       # Windows launcher (optional)

Creates a throwaway venv OUTSIDE the repo (repo stays clean for the ASCII
guard and for publishing), installs the package with the dev extra from
pyproject.toml, runs the full pytest suite, prints a summary and exits
non-zero on any failure. Network is required for pip.

Optional: pass --with-voice to also install the voice extra (downloads
faster-whisper/piper-tts; larger).
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--with-voice", action="store_true",
                    help="also install the voice extra")
    args = ap.parse_args()

    tmp = Path(tempfile.mkdtemp(prefix="ocrp_reinstall_smoke_"))
    venv = tmp / "venv"
    print(f"smoke venv: {venv}", flush=True)

    subprocess.run([sys.executable, "-m", "venv", str(venv)], check=True)
    vp = venv / ("Scripts" / "python.exe" if os.name == "nt" else "bin" / "python")

    target = f"{ROOT}[dev]"
    if args.with_voice:
        target = f"{ROOT}[dev,voice]"
    subprocess.run([str(vp), "-m", "pip", "install", "--quiet", target], check=True)
    subprocess.run([str(vp), "-m", "pip", "show", "ocrp"], check=True)

    result = subprocess.run([str(vp), "-m", "pytest", "tests", "-q"], cwd=ROOT)
    print("REINSTALL SMOKE", "OK" if result.returncode == 0 else "FAILED",
          f"(venv kept at {venv} for inspection)", flush=True)
    return result.returncode


if __name__ == "__main__":
    raise SystemExit(main())