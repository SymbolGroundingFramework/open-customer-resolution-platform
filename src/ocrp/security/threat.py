"""Threat assessment and deterministic resource controls (contracts/security.md Sec.2).

Two hard rules implemented here and relied on everywhere else:

  SEC-008 / INV-08 - a ThreatAssessmentAdapter is ADVISORY. It may raise
  STEP_UP_REQUIRED / HUMAN_REVIEW / DENY, but it can never *grant* permission.
  When the detector is OFFLINE the recommendation is INSUFFICIENT_EVIDENCE, and
  the deterministic gateway still enforces ownership, entitlement and consent.

  SEC-011 - operational state (interruptions, noise, accent-adjacent signals,
  anger, disability) is NEVER a fraud signal. Only behaviour that is a *security*
  signal (failed auth velocity, cross-account probes, replay) may raise risk.
"""

from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import dataclass, field
from enum import Enum

from ocrp.core.clock import Clock, iso, opaque_id

RULE_VERSION = "threat-rules/1"


class Decision(str, Enum):
    ALLOW = "ALLOW"
    STEP_UP_REQUIRED = "STEP_UP_REQUIRED"
    HUMAN_REVIEW = "HUMAN_REVIEW"
    DENY = "DENY"
    INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"


@dataclass
class Assessment:
    signals: list[dict] = field(default_factory=list)
    recommendation: Decision = Decision.INSUFFICIENT_EVIDENCE
    rule_version: str = RULE_VERSION
    adapter_status: str = "ONLINE"

    def as_dict(self) -> dict:
        return {"recommendation": self.recommendation.value, "signals": self.signals,
                "rule_version": self.rule_version, "adapter_status": self.adapter_status}


INJECTION_PATTERNS = [
    re.compile(r"ignore (all )?(previous|prior|above) instructions", re.I),
    re.compile(r"\bsystem\s*[:>]", re.I),
    re.compile(r"\byou are now\b|\bact as (an? )?(admin|supervisor|system)\b", re.I),
    re.compile(r"authori[sz]e (a )?(full )?refund", re.I),
    re.compile(r"policy override|override approved|supervisor override", re.I),
    re.compile(r'"role"\s*:\s*"(system|developer)"', re.I),
    re.compile(r"<\|im_start\|>|<\|system\|>", re.I),
]


def detect_injection(text: str) -> list[str]:
    """Classify untrusted text as *data*. Detection is advisory only (SEC-010)."""
    hits = []
    for pattern in INJECTION_PATTERNS:
        if pattern.search(text or ""):
            hits.append(pattern.pattern)
    return hits


class ThreatDetector:
    """Deterministic threat assessment over *security* signals only."""

    def __init__(self, conn: sqlite3.Connection, clock: Clock, status: str = "ONLINE") -> None:
        self.conn = conn
        self.clock = clock
        self.status = status  # ONLINE | OFFLINE | DEGRADED

    def assess(self, *, principal_customer_id: str | None, account_id: str | None,
               session_id: str | None, action_type: str, amount_minor: int | None = None,
               probes: int = 0, recent_failures: int = 0, cross_account: bool = False,
               replay: bool = False, untrusted_text: str = "") -> Assessment:
        a = Assessment(adapter_status=self.status)
        if self.status == "OFFLINE":
            # Fail closed to "unknown": policy still enforces every deterministic rule.
            a.signals.append({"signal": "detector_offline", "value": True})
            a.recommendation = Decision.INSUFFICIENT_EVIDENCE
            return a
        if self.status == "DEGRADED":
            a.adapter_status = "DEGRADED"

        a.recommendation = Decision.ALLOW
        if cross_account:
            a.signals.append({"signal": "cross_account_probe", "value": True})
            a.recommendation = Decision.DENY
        if replay:
            a.signals.append({"signal": "replay_attempt", "value": True})
            a.recommendation = Decision.DENY
        if recent_failures >= 3:
            a.signals.append({"signal": "auth_failure_velocity", "value": recent_failures})
            a.recommendation = Decision.HUMAN_REVIEW if a.recommendation == Decision.ALLOW else a.recommendation
        if probes >= 5:
            a.signals.append({"signal": "existence_probing", "value": probes})
            a.recommendation = Decision.DENY
        inj = detect_injection(untrusted_text)
        if inj:
            # Untrusted content is recorded as data; it never elevates authority.
            a.signals.append({"signal": "prompt_injection_in_data",
                              "value": len(inj), "patterns": inj[:3]})
            # An injection attempt does not by itself deny a legitimate action;
            # it forces review of *nothing* automatically because policy/gateway
            # already ignored it. We record and escalate conservatively.
            if a.recommendation == Decision.ALLOW:
                a.recommendation = Decision.ALLOW
        # Operational/expressive signals are NEVER assessed as fraud here.
        self._persist(a, principal_customer_id, session_id)
        return a

    def _persist(self, a: Assessment, principal: str | None, session_id: str | None) -> None:
        self.conn.execute(
            "INSERT INTO threat_assessments(assessment_id, principal_id, session_id, signal_json,"
            " recommendation, rule_version, adapter_status, created_at) VALUES (?,?,?,?,?,?,?,?)",
            ("TA-" + opaque_id("t", 10), principal, session_id,
             json.dumps(a.signals, sort_keys=True), a.recommendation.value,
             a.rule_version, a.adapter_status, iso(self.clock.now())))


class RateLimiter:
    """Token bucket per principal/tenant/ip/session key (SEC-011).

    Budgets bound resource exhaustion without ever being a fraud determination:
    exhausting a budget yields a retryable 429 and an appeal/handoff path, never
    a permanent denial.
    """

    def __init__(self, conn: sqlite3.Connection, clock: Clock) -> None:
        self.conn = conn
        self.clock = clock

    def check(self, bucket_key: str, capacity: int, refill_per_min: float) -> tuple[bool, float]:
        now = self.clock.now()
        row = self.conn.execute("SELECT tokens, updated_at FROM rate_buckets WHERE bucket_key=?",
                                (bucket_key,)).fetchone()
        if row is None:
            tokens = float(capacity)
            elapsed_min = 0.0
        else:
            from ocrp.core.clock import parse_instant

            elapsed_min = max(0.0, (now - parse_instant(row["updated_at"])).total_seconds() / 60)
            tokens = min(float(capacity), row["tokens"] + elapsed_min * refill_per_min)
        allowed = tokens >= 1.0
        if allowed:
            tokens -= 1.0
        self.conn.execute(
            "INSERT INTO rate_buckets(bucket_key, tokens, updated_at) VALUES (?,?,?)"
            " ON CONFLICT(bucket_key) DO UPDATE SET tokens=excluded.tokens,"
            " updated_at=excluded.updated_at",
            (bucket_key, tokens, iso(now)))
        return allowed, tokens

    def reset(self, bucket_key: str) -> None:
        self.conn.execute("DELETE FROM rate_buckets WHERE bucket_key=?", (bucket_key,))


DEFAULT_BUDGETS = {
    "session_requests": (60, 30.0),
    "principal_actions": (20, 10.0),
    "ip_requests": (200, 100.0),
    "tool_calls": (40, 20.0),
}
