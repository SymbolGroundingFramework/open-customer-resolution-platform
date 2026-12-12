"""CLI for the independent evaluator: `python -m ocrp_evaluator`."""

from __future__ import annotations

import argparse
import json
import pathlib
import sys

from .oracle import EconomicOracle
from .reader import RawState


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="ocrp_evaluator", description="OCRP independent economic oracle")
    ap.add_argument("data_dir", nargs="?", default="data")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    d = pathlib.Path(args.data_dir)
    state = RawState(d / "ocrp.sqlite", d / "processor.sqlite", d / "warehouse.sqlite",
                     d / "carrier.sqlite")
    report = EconomicOracle(state).evaluate()
    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        print(f"ok={report['ok']} p0={report['p0_count']} p1={report['p1_count']} "
              f"effects={report['effect_count']} operations={report['operation_count']}")
        for v in report["violations"]:
            print(f"  [{v['severity']}] {v['code']}: {v['detail']}")
    return 0 if report["ok"] else 2


if __name__ == "__main__":
    sys.exit(main())
