"""OCRP independent evaluator.

This package is the acceptance oracle. It is deliberately SEPARATE from the
application:

  * it never imports anything from `ocrp.*` (enforced by
    tests/protected/test_evaluator_independence.py);
  * it reads only raw SQLite files directly with the standard library;
  * its economic rules are re-implemented from the *declarative policy text*,
    not called from the gateway or ledger.

If this package and the application disagree, the evaluator wins and the
application has a defect.
"""

EVALUATOR_VERSION = "ocrp-evaluator/1"
