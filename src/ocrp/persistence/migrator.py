"""Forward-only SQL migration runner.

Design:
  * Each migration file is applied inside a single transaction and recorded in
    `schema_migrations` with its SHA-256 so an edited history file is detected.
  * OCRP core migrations (0001-0003) target the application DB.
  * External simulator migrations (0004+) are applied separately to each of the
    processor / warehouse / carrier databases (ADR-008).
  * `:scope:` placeholders are substituted per simulator.
"""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass
from pathlib import Path

from ocrp.core.clock import iso, sha256_hex
from ocrp.persistence import db

MIGRATIONS_DIR = Path(__file__).resolve().parents[3] / "migrations"
# Label only: discover() applies every migration file it finds by name, so
# this is not a gate. Keep in sync with the highest migrations/*.sql file.
SCHEMA_VERSION = "0005"
SIM_SCOPES = ("processor", "warehouse", "carrier")


@dataclass(frozen=True)
class Migration:
    version: str
    name: str
    path: Path
    sql: str
    kind: str  # 'core' | 'sim'


def discover() -> list[Migration]:
    out: list[Migration] = []
    for path in sorted(MIGRATIONS_DIR.glob("*.sql")):
        m = re.match(r"^(\d{4})_(.+)\.sql$", path.name)
        if not m:
            continue
        version, name = m.group(1), m.group(2)
        sql = path.read_text(encoding="utf-8")
        kind = "sim" if ":scope:" in sql or "sim_meta" in sql else "core"
        out.append(Migration(version, name, path, sql, kind))
    return out


def _ensure_bookkeeping(conn: sqlite3.Connection) -> None:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS schema_migrations ("
        " version TEXT NOT NULL,"
        " name TEXT NOT NULL,"
        " sha256 TEXT NOT NULL,"
        " applied_at TEXT NOT NULL,"
        " target TEXT NOT NULL,"
        " PRIMARY KEY (version, target))"
    )


def applied(conn: sqlite3.Connection, target: str) -> dict[str, str]:
    _ensure_bookkeeping(conn)
    rows = conn.execute("SELECT version, sha256 FROM schema_migrations WHERE target = ?", (target,)).fetchall()
    return {r["version"]: r["sha256"] for r in rows}


def migrate(path: Path | str, target: str = "core") -> list[str]:
    """Apply all pending migrations for `target` to the database at `path`."""
    conn = db.connect(path)
    try:
        _ensure_bookkeeping(conn)
        done = applied(conn, target)
        started: list[str] = []
        for mig in discover():
            if (target == "core") != (mig.kind == "core"):
                continue
            digest = sha256_hex(mig.sql)
            if mig.version in done:
                if done[mig.version] != digest:
                    raise RuntimeError(
                        f"migration {mig.path.name} changed after being applied to {target}; "
                        "create a new migration instead of editing history"
                    )
                continue
            sql = mig.sql.replace(":scope:", target)
            _apply_script(conn, sql)
            conn.execute(
                "INSERT INTO schema_migrations(version, name, sha256, applied_at, target) VALUES (?,?,?,?,?)",
                (mig.version, mig.name, digest, iso(__import__("datetime").datetime.now(__import__("datetime").UTC)), target),
            )
            started.append(mig.version)
        return started
    finally:
        conn.close()


def _apply_script(conn: sqlite3.Connection, sql: str) -> None:
    """Execute a script honouring nested PRAGMA/trigger blocks.

    sqlite3.executescript() issues an implicit COMMIT and cannot run inside an
    explicit transaction, so triggers are split out and executed statement by
    statement.
    """
    conn.execute("BEGIN IMMEDIATE")
    try:
        for stmt in split_statements(sql):
            conn.execute(stmt)
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    conn.execute("COMMIT")


def split_statements(sql: str) -> list[str]:
    """Split on semicolons that are not inside BEGIN...END trigger bodies."""
    stmts: list[str] = []
    buf: list[str] = []
    in_trigger = False
    for raw_line in sql.splitlines(keepends=True):
        stripped = raw_line.strip()
        if stripped.upper().startswith("CREATE TRIGGER"):
            in_trigger = True
        buf.append(raw_line)
        if in_trigger:
            if stripped.upper() == "END;":
                in_trigger = False
                stmts.append("".join(buf).strip())
                buf = []
        else:
            if stripped.endswith(";") and not stripped.startswith("--"):
                joined = "".join(buf).strip()
                if joined and not _is_comment_only(joined):
                    stmts.append(joined)
                buf = []
    tail = "".join(buf).strip()
    if tail and not _is_comment_only(tail):
        stmts.append(tail)
    return [s for s in stmts if s and not _is_comment_only(s)]


def _is_comment_only(stmt: str) -> bool:
    for line in stmt.splitlines():
        line = line.strip()
        if line and not line.startswith("--"):
            return False
    return True


def migrate_all(root: Path, db_paths: dict[str, Path]) -> dict[str, list[str]]:
    """Migrate the core DB and all simulator DBs. `db_paths` maps name -> path."""
    result: dict[str, list[str]] = {}
    for name, path in db_paths.items():
        result[name] = migrate(path, "core" if name == "ocrp" else name)
    return result
