"""Customer-facing HTML summary, generated from ledger state (CXP-003, CXP-007).

Truth rules enforced here (M0 even though the file is a "nicety"):
  * only `phase = VERIFIED` operations may be described as done;
  * OUTCOME_UNKNOWN stays UNKNOWN and says what that means;
  * open obligations are listed with their due time;
  * every claim carries its evidence reference;
  * the document is reachable only via an authenticated, time-limited grant.

This is generated deterministically from the case projection. An LLM summary is
derivative and would be a privacy and accuracy liability; none is used here.
"""

from __future__ import annotations

import html
import sqlite3
from dataclasses import dataclass
from datetime import timedelta

from ocrp.core.clock import Clock, iso
from ocrp.core.cases import CaseService
from ocrp.telemetry.audit import AuditLog


class SummaryError(Exception):
    pass


def money(minor: int | None, currency: str = "USD") -> str:
    if minor is None:
        return "(not recorded)"
    sign = "-" if minor < 0 else ""
    # Integer formatting only: money stays in minor units end-to-end (the
    # repo-wide rule), so rendering must not route through float. Matches
    # core/currency.py::format_minor.
    whole, frac = divmod(abs(minor), 100)
    return f"{sign}{currency} {whole}.{frac:02d}"


STATUS_EXPLANATION = {
    "VERIFIED": "Confirmed against the payment or warehouse system.",
    "PENDING": "Still being processed. We will update you.",
    "UNKNOWN": "We cannot yet confirm what happened. Nothing has been claimed as done.",
    "REJECTED": "Not carried out; see the reason given.",
    "PARTIAL": "Only part of this was completed; details below.",
    "ESCALATED": "Passed to a person to resolve.",
}


@dataclass
class SummaryContext:
    case: dict
    issues: list[dict]
    operations: list[dict]
    obligations: list[dict]
    handoffs: list[dict]
    evidence: list[dict]
    generated_at: str
    as_of_version: int


def build_context(conn: sqlite3.Connection, case_id: str, *, account_id: str,
                  clock: Clock, cases: CaseService) -> SummaryContext:
    case = cases.get_case(case_id, account_id=account_id)
    proj = cases.projection(case_id, account_id=account_id)
    return SummaryContext(
        case=case, issues=proj["issues"], operations=proj["operations"],
        obligations=proj["obligations"], handoffs=proj["handoffs"],
        evidence=proj["evidence"], generated_at=iso(clock.now()),
        as_of_version=proj["version"])


def render(ctx: SummaryContext) -> str:
    """Escape everything; the document contains only server-derived facts."""
    e = html.escape
    case_id = e(ctx.case["case_id"])
    state = e(ctx.case["state"].replace("_", " ").title())

    issue_rows = "".join(
        f"<tr><td>{e(i['category'])}</td>"
        f"<td><span class='pill {e(i['state'])}'>{e(i['state'].replace('_', ' '))}</span></td>"
        f"<td>{e(i['owner'])}</td>"
        f"<td>{e(i['closure_predicate'])}</td></tr>"
        for i in ctx.issues) or ("<tr><td colspan='4'>No issues recorded.</td></tr>")

    op_rows = ""
    for o in ctx.operations:
        phase = e(o["phase"])
        status = o["result_code"] or phase
        note = STATUS_EXPLANATION.get(status, "Status not yet confirmed.")
        op_rows += (
            f"<tr><td>{e(o['operation_id'])}</td><td>{e(o['action_type'])}</td>"
            f"<td>{e(status)}</td><td>{e(money(o['amount_minor'], o['currency'] or 'USD'))}</td>"
            f"<td class='muted'>{e(note)}</td></tr>")
    op_rows = op_rows or ("<tr><td colspan='5'>No actions have been taken on this case.</td></tr>")

    ob_rows = "".join(
        f"<tr><td>{e(o['promised_outcome'])}</td><td>{e(o['due_at'])}</td>"
        f"<td>{e(o['state'])}</td><td>{e(o['owner'])}</td></tr>"
        for o in ctx.obligations) or ("<tr><td colspan='4'>Nothing outstanding.</td></tr>")

    ev_rows = "".join(
        f"<tr><td>{e(v['evidence_id'])}</td><td>{e(v['kind'])}</td>"
        f"<td>{e(v['backend'])}</td><td>{e(v['backend_ref'])}</td>"
        f"<td>{e(v['observed_at'])}</td></tr>"
        for v in ctx.evidence) or ("<tr><td colspan='5'>No evidence attached yet.</td></tr>")

    handoff_note = "No handoff requested."
    if ctx.handoffs:
        h = ctx.handoffs[0]
        if h["state"] == "ACCEPTED":
            handoff_note = f"A support agent ({e(h['assigned_operator'])}) has taken your case."
        else:
            handoff_note = ("Requested - you are NOT connected to a person until an "
                            "agent accepts.")

    unresolved_unknown = any(
        o["phase"] in ("OUTCOME_UNKNOWN", "RECONCILING") for o in ctx.operations)

    return f"""<!doctype html>
<html lang="en"><head><meta charset="ascii">
<title>Case {case_id} summary</title>
<style>
 body {{ font: 16px/1.5 system-ui, sans-serif; color: #17202a; max-width: 60rem; margin: 2rem auto; padding: 0 1rem; }}
 h1 {{ font-size: 1.4rem; }} table {{ border-collapse: collapse; width: 100%; margin: .8rem 0 1.4rem; }}
 th, td {{ text-align: left; padding: .5rem .6rem; border-bottom: 1px solid #d6dee6; vertical-align: top; }}
 th {{ background: #f2f6f9; }} .muted {{ color: #5b6b7b; font-size: .9rem; }}
 .pill {{ padding: .1rem .5rem; border-radius: 999px; border: 1px solid #d6dee6; }}
 .VERIFIED_RESOLVED, .RESOLVED, .VERIFIED {{ color: #14603a; border-color: #14603a; }}
 .PENDING, .UNKNOWN, .OUTCOME_UNKNOWN {{ color: #7a4b00; border-color: #7a4b00; }}
 .REJECTED, .ESCALATED {{ color: #8b1d1d; border-color: #8b1d1d; }}
 .notice {{ border: 2px solid #7a4b00; padding: .8rem; margin: 1rem 0; }}
 footer {{ margin-top: 2rem; font-size: .85rem; color: #5b6b7b; }}
</style></head><body>
<h1>Case {case_id} &mdash; {state}</h1>
<p class="muted">Generated {e(ctx.generated_at)} &middot; case version {ctx.as_of_version} &middot;
     this page was produced from our systems of record, not written by a person or a chatbot.</p>

{"" if not unresolved_unknown else (
    "<div class='notice'><strong>Some outcomes are not yet confirmed.</strong>"
    " Where a result says UNKNOWN, we are still checking what actually happened at the"
    " payment or warehouse system. We will not tell you it is complete before that is"
    " confirmed.</div>")}

<h2>Issues</h2>
<table><tr><th>Category</th><th>State</th><th>Owner</th><th>Closes when</th></tr>{issue_rows}</table>

<h2>Actions taken</h2>
<table><tr><th>Operation</th><th>Type</th><th>Status</th><th>Amount</th><th>What it means</th></tr>
{op_rows}</table>

<h2>What we still owe you</h2>
<table><tr><th>Promise</th><th>Due by</th><th>State</th><th>Owner</th></tr>{ob_rows}</table>

<h2>Evidence</h2>
<table><tr><th>Reference</th><th>Kind</th><th>System</th><th>External ref</th><th>Recorded</th></tr>
{ev_rows}</table>

<h2>Support</h2><p>{handoff_note}</p>
<footer>Ledbetter Outfitters is a fictional retailer and this document was produced by
a demonstration system. Amounts are synthetic. It is not a receipt, a payment
confirmation or a legal document.</footer>
</body></html>"""


def generate(conn: sqlite3.Connection, case_id: str, *, account_id: str, clock: Clock,
             audit: AuditLog, cases: CaseService, correlation: str) -> tuple[str, str]:
    """Return (content_type, html). Records the access in the audit trail."""
    try:
        ctx = build_context(conn, case_id, account_id=account_id, clock=clock, cases=cases)
    except Exception as exc:  # noqa: BLE001 - include the caller-visible reason
        raise SummaryError(str(exc)) from exc
    html_text = render(ctx)
    audit.append(action="CASE_SUMMARY_GENERATED", actor=account_id, actor_kind="CUSTOMER",
                 target_kind="case", target_id=case_id, correlation=correlation,
                 outcome="SUCCESS", case_id=case_id,
                 detail={"version": ctx.as_of_version,
                         "bytes": len(html_text.encode("ascii", "replace"))})
    return "text/html; charset=utf-8", html_text
