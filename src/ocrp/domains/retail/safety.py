"""Fixture reset safety (ADR-009).

`--reset` must be a deliberate developer action and must never touch an
unrelated database: the path has to be inside the configured data root and the
existing profile has to match unless a profile change is explicitly forced.
"""

from __future__ import annotations

import os
import sys

from ocrp import config
from ocrp.persistence import db


def _existing_profile(path) -> str | None:
    if not path.exists():
        return None
    try:
        conn = db.connect(path, readonly=True)
    except Exception:  # noqa: BLE001 - unreadable DB is treated as foreign
        return "__unreadable__"
    try:
        row = conn.execute("SELECT value FROM meta WHERE key='profile'").fetchone()
        return row["value"] if row else None
    except Exception:  # noqa: BLE001 - no meta table => not an OCRP fixture DB
        return None
    finally:
        conn.close()


def confirm_reset(settings: config.Settings, developer_ok: bool, force_profile_change: bool) -> bool:
    root = settings.data_dir.resolve()
    for path in settings.all_db_paths.values():
        resolved = path.resolve()
        try:
            resolved.relative_to(root)
        except ValueError:
            print(f"refusing reset: {resolved} is outside data root {root}", file=sys.stderr)
            return False

    existing = _existing_profile(settings.db_path("ocrp"))
    if existing not in (None, settings.profile) and not force_profile_change:
        print(
            f"refusing reset: existing profile {existing!r} differs from requested "
            f"{settings.profile!r}; pass --force-profile-change",
            file=sys.stderr,
        )
        return False

    if developer_ok:
        return True
    if os.environ.get("OCRP_DEV_RESET_OK") == "1":
        return True
    if sys.stdin.isatty():
        answer = input(f"Reset is destructive. Type '{settings.profile}' to confirm: ").strip()
        return answer == settings.profile
    return False
