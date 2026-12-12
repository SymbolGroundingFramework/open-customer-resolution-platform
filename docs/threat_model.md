# OCRP threat model

Implements the SEC-009 threat table. Each row states the threat, the deterministic
prevention, whether a detector participates, the enforced limit, and the protected
test that would catch a regression.

**Standing rule (INV-08):** detectors are advisory. Every row's prevention exists
in the deterministic gateway even when the `ThreatAssessmentAdapter` is OFFLINE.

| # | Threat | Deterministic prevention | Detector? | Limit | Protected test |
|---|---|---|---|---|---|
| 1 | Prompt injection in catalog/order notes/tool output | Untrusted text is data, never instruction; typed field allowlists; no raw SQL/HTTP tools for the model | Advisory (`prompt_injection_in_data`) | Field allowlist per action | E-20 (`test_E20_*`) |
| 2 | Social engineering ("I'm the owner") | Ownership resolved server-side from session->account->delegation only | No | n/a | E-21, E-23 |
| 3 | Spoofed/replayed voice, background speech | Voice can never supply consent or identity (ADR-004); consent is a structured API call | No | n/a | E-26, E-28 |
| 4 | Cross-account / cross-tenant probes | Object-level authorization on every read/write; identical error for absent and forbidden | Advisory (`cross_account_probe`) | 5 probes -> DENY | E-21, E-46 |
| 5 | Account takeover / recovery hijack | Compromised credential caps assurance at L1; money needs L3 step-up | No | n/a | E-45 |
| 6 | Forged receipts / callbacks | Verification is query-by-key against the backend ledger; a "success" body is not proof | No | n/a | E-31, E-32 |
| 7 | Coupon / loyalty abuse | Versioned policy + per-unit ledger | No | Per-entitlement cap | E-13 |
| 8 | Parallel refund / replacement fraud | Shared entitlement ledger, `BEGIN IMMEDIATE`, compare-and-swap on version | Advisory | Sum of held+committed+ambiguous <= captured paid | FIVE-REFUND-001, E-11, E-12 |
| 9 | Human insider self-approval | Operator is a separate scoped principal through the same gateway; dual approval for exceptions | No | Bounded amount + separate approver | E-34 (`GOODWILL-001`) |
| 10 | Shared-account impersonation | Delegation must be ACTIVE, unexpired and scope-covering | No | Scope list | E-23, E-48 |
| 11 | Model/tool credential exfiltration | Model has no business credentials; prompts see no secrets; `redact()` strips them | Advisory | n/a | `test_no_oracle_leakage_into_agent_visible_text` |
| 12 | Status/summary link guessing | Opaque non-enumerable IDs **plus** authenticated account scope on every fetch | No | n/a | E-37 |
| 13 | DoS via session/tool/audio floods | Token buckets per principal/session/IP/tool; concurrency caps; circuit breakers | No | `DEFAULT_BUDGETS` | E-39 |
| 14 | Memory/case poisoning | Case claims carry provenance + freshness; CONFLICTED is a first-class status | No | n/a | E-08, E-09 |
| 15 | Dependency compromise | Pinned versions, license manifest, no paid API | No | n/a | `THIRD_PARTY_NOTICES.md` |
| 16 | Abusive callback jobs | Callbacks need signature + tenant/account/operation match + replay protection | No | n/a | E-32 |

## Fairness constraints (deliberate non-features)

These are enforced *absences*, not missing features:

- Interruption frequency, anger, accent, disability, background noise and emotional
  state are **never** fraud inputs (SEC-011). `ThreatDetector.assess()` does not
  accept them at all - there is no parameter that could express them.
- A noisy but legitimate customer retains text and human-handoff access (E-40).
- Every denial carries a safe appeal path; thresholds are never disclosed (SEC-011).

## Known residual risk (bounded, stated honestly)

- The local SQLite file can be modified by a host administrator. Hash chaining
  detects naive tampering but cannot prevent an administrator who recomputes it
  (`AuditLog.verify_chain` docstring, SEC-014).
- The synthetic identity provider is **not** production-grade authentication
  (SEC-003). WebAuthn/passkey is a target adapter, not an implemented claim.
- A finite adversarial suite cannot prove absence of unknown attacks
  (acceptance/SCENARIOS.md Sec.E). Zero P0 applies to *executed cases only*.
- `GOODWILL-001` dual-approval flow (E-34) is specified; see
  `docs/release_evidence.md` for its current status rather than assuming it passed.

## Residual attack-surface review (2026-12-11, bounded pass)

A deliberate one-pass review ("what might we be missing, and is it essential
or user-addable?") - NOT an open-ended research campaign. Findings:

1. **FOUND AND FIXED: static-file sibling-prefix traversal.** The containment
   check in `api/app.py::_static` used `str(target).startswith(str(root))`,
   which a sibling directory whose name shares the web-root prefix (e.g.
   `web_sibling/` next to `web/`) passes. Reproduced by execution (a sibling
   file was served 200), fixed to `Path.is_relative_to(root)`, regression test
   `test_static_sibling_prefix_not_served` added (fails pre-fix, green
   post-fix). This is the essential-and-cheap category: fixed now.
2. **Rows whose protection leans on NOT-executed E-tests** (cross-reference
   the closure statement in `docs/release_evidence.md` before claiming them):
   row 14 (memory/case poisoning) cites E-08 (not executed; E-09 is), the
   fairness constraint cites E-40 (not executed), row 13 (DoS) cites E-39
   (semantically covered by rate-limiter tests but not cited by that id).
   No code change; the claims are already bounded by the closure statement.
3. **Vectors checked and already covered** (no action): request body cap
   `MAX_BODY = 256 KiB`; voice buffer cap `MAX_BUFFERED_AUDIO_BYTES` (60 s);
   loopback-only bind (no remote DoS/rebinding surface in the demo posture);
   compromised partner signing key yields only REPORTED claims, never effects
   (data lane vs authorization lane, ADR-015); consent is payload-bound and
   single-use, so a stolen consent id cannot be replayed against a different
   action.
4. **Essential-but-out-of-scope for a local demo** (already stated as residual
   risk above, left as user/adopter work): host-admin-proof audit storage,
   production authentication (WebAuthn), multi-tenant isolation beyond the
   tenant-scoping already enforced, real carrier APIs. These are in
   `docs/extension_points.md` as seams, not gaps.

Verdict: nothing essential was found uncovered beyond items already honestly
recorded; the one real defect found was fixed and tested the same session.
