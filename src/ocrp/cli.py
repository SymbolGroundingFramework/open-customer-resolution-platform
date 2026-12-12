"""`python -m ocrp` command-line interface.

Required commands (harness/BUILD.md Sec.4) are implemented with the exact spellings
in that contract. New subcommands are additive.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from ocrp import config


def _settings(args) -> config.Settings:
    overrides = {}
    for attr in ("as_of", "profile", "seed"):
        if getattr(args, attr, None) is not None:
            overrides[attr] = getattr(args, attr)
    data_dir = Path(args.database).parent if getattr(args, "database", None) else None
    if getattr(args, "database", None):
        # --database names the OCRP file; sibling simulator DBs live beside it.
        if Path(args.database).name != "ocrp.sqlite":
            overrides["data_dir"] = Path(args.database).parent
    return config.load(data_dir, **overrides)


def cmd_migrate(args) -> int:
    from ocrp.persistence import migrator

    s = _settings(args)
    paths = s.all_db_paths
    applied = migrator.migrate_all(s.data_dir, paths)
    print(json.dumps({"applied": applied, "databases": {k: str(v) for k, v in paths.items()}}, indent=2))
    return 0


def cmd_seed(args) -> int:
    from ocrp.domains.retail.generator import Seeds
    from ocrp.domains.retail.store import seed_all

    s = _settings(args)
    if args.reset:
        from ocrp.domains.retail.safety import confirm_reset

        if not confirm_reset(s, args.i_am_developer or s.allow_reset, args.force_profile_change):
            print("reset refused (see ADR-009); pass --i-am-developer and set OCRP_DEV_RESET_OK=1", file=sys.stderr)
            return 3
    manifest = seed_all(s, Seeds(profile=args.profile, seed=args.seed, as_of=args.as_of), reset=args.reset)
    print(json.dumps(manifest, indent=2, sort_keys=True))
    return 0


def cmd_fixtures(args) -> int:
    from ocrp.domains.retail.verifier import verify_all

    s = _settings(args)
    report = verify_all(s)
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if report["ok"] else 4


def cmd_serve(args) -> int:
    from ocrp.api.app import serve

    s = _settings(args)
    s.validate_bind()
    return serve(s, channel=args.channel, enable_voice=args.channel == "web-voice")


def cmd_eval(args) -> int:
    from ocrp_evaluator.runner import main as evaluator_main

    return evaluator_main(args.table)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="ocrp", description="Open Customer Resolution Platform")
    from ocrp import __version__
    p.add_argument("--version", action="version", version=f"ocrp {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)

    m = sub.add_parser("migrate", help="apply schema migrations")
    m.add_argument("--database", default=None)
    m.set_defaults(fn=cmd_migrate)

    sd = sub.add_parser("seed", help="generate deterministic synthetic retailer fixtures")
    sd.add_argument("--database", default=None)
    sd.add_argument("--profile", default="smoke", choices=["smoke", "dev", "benchmark", "large"])
    sd.add_argument("--seed", type=int, default=117)
    sd.add_argument("--as-of", dest="as_of", default=config.DEFAULT_AS_OF)
    sd.add_argument("--reset", action="store_true")
    sd.add_argument("--i-am-developer", action="store_true")
    sd.add_argument("--force-profile-change", action="store_true")
    sd.set_defaults(fn=cmd_seed)

    fx = sub.add_parser("fixtures", help="fixture operations")
    fx.add_argument("action", choices=["verify", "manifest", "canonical-hash"])
    fx.add_argument("--database", default=None)
    fx.set_defaults(fn=cmd_fixtures)

    sv = sub.add_parser("serve", help="run the customer portal / API")
    sv.add_argument("--channel", default="web", choices=["text", "web", "web-voice"])
    sv.add_argument("--database", default=None)
    sv.set_defaults(fn=cmd_serve)

    ev = sub.add_parser("eval", help="run the independent evaluator")
    ev.add_argument("table", nargs="?", default="all")
    ev.set_defaults(fn=cmd_eval)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    raise SystemExit(main())
