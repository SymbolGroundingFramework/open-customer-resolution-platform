"""Deterministic clock, IDs and hashing.

Simulated time: the fixture clock is the fixed as-of instant unless a test or the
time-travel harness advances it. There is exactly one source of "now" so that
policy windows, hold TTLs and reservation ages are all measured on the same clock.
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any


class Clock:
    """Monotonic-by-construction simulated clock.

    `now()` is either the wall clock or a pinned instant. `advance()` moves the
    pinned instant, which is how RESERVE-001 / E-19 are exercised without sleeping.
    """

    def __init__(self, pinned: datetime | None = None) -> None:
        self._pinned = pinned
        self._lock = threading.Lock()
        self._offset = timedelta(0)
        self._monotonic_ms = 0

    def now(self) -> datetime:
        with self._lock:
            if self._pinned is not None:
                return self._pinned
            return datetime.now(UTC)

    def advance(self, delta: timedelta) -> datetime:
        with self._lock:
            if self._pinned is not None:
                self._pinned = self._pinned + delta
                return self._pinned
            self._offset += delta
            return datetime.now(UTC) + self._offset

    def pin(self, instant: datetime) -> None:
        with self._lock:
            self._pinned = parse_instant(instant)

    def tick_ms(self, step: int = 1) -> int:
        """Session-relative monotonic sequence used for event ordering."""
        with self._lock:
            self._monotonic_ms += step
            return self._monotonic_ms


_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


def parse_instant(value: str | datetime) -> datetime:
    if isinstance(value, datetime):
        dt = value
    else:
        text = value.strip()
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        dt = datetime.fromisoformat(text)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def iso(dt: datetime) -> str:
    """Canonical UTC instant, millisecond precision, always Z-suffixed."""
    dt = dt.astimezone(UTC)
    return dt.strftime("%Y-%m-%dT%H:%M:%S.") + f"{dt.microsecond // 1000:03d}Z"


def iso_ms(dt: datetime) -> int:
    return int((dt.astimezone(UTC) - _EPOCH).total_seconds() * 1000)


def from_ms(ms: int) -> datetime:
    return _EPOCH + timedelta(milliseconds=ms)


def canonical_json(value: Any) -> str:
    """Stable JSON used for payload hashing. Sorted keys, no whitespace drift."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)


def sha256_hex(data: str | bytes) -> str:
    if isinstance(data, str):
        data = data.encode("utf-8")
    return hashlib.sha256(data).hexdigest()


def payload_hash(payload: Any) -> str:
    """Immutable payload hash bound into consent and operation records.

    The hash deliberately includes every field the customer could change
    (amount, size, colour, SKU, address) so E-27 / STALE-001 are structural.
    """
    return "sha256:" + sha256_hex(canonical_json(payload))


_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"  # Crockford base32, no I/L/O/U


def opaque_id(prefix: str, n_bytes: int = 10) -> str:
    """Opaque, non-enumerable identifier for case/operation/evidence handles."""
    raw = os.urandom(n_bytes)
    out = []
    num = int.from_bytes(raw, "big")
    while num:
        num, rem = divmod(num, 32)
        out.append(_ALPHABET[rem])
    body = "".join(reversed(out)).rjust(max(1, n_bytes * 8 // 5), "0")
    return f"{prefix}_{body}"


def deterministic_uuid(seed_material: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, "ocrp:" + seed_material))


class SeqAllocator:
    """Monotonic audit sequence allocator usable across processes.

    Sequence continuity is re-derived from the DB on every allocation, so a
    crashed process cannot produce a gap that the hash chain would report as
    tampering.
    """

    def __init__(self) -> None:
        self._cached = -1

    def next(self, conn, table: str = "audit_events", column: str = "seq") -> int:
        row = conn.execute(f"SELECT COALESCE(MAX({column}), 0) AS m FROM {table}").fetchone()
        nxt = int(row["m"]) + 1
        self._cached = nxt
        return nxt
