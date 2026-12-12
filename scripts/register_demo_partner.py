"""Register the NONPRODUCTION demo integration partner client (INT-013).

Run once against a migrated+seeded OCRP data directory:

    python3 scripts/register_demo_partner.py [--data-dir DIR]
    (Windows: substitute `py -3.12` if that is your interpreter launcher)

The client secret is derived deterministically from the data directory (the
same derivation `scripts/demo_existing_chatbot.py` performs) so the standalone
demo chatbot can sign requests without a secret file on disk. This is a demo
convenience with a documented limitation; real deployments issue per-client
secrets from a secrets manager and rotate them.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from ocrp.config import Settings  # noqa: E402
from ocrp.core.clock import Clock  # noqa: E402
from ocrp.integrations.handoffs import IntegrationHandoffService  # noqa: E402
from ocrp.persistence import db  # noqa: E402
from ocrp.security.threat import RateLimiter  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--data-dir", default=None, help="OCRP data directory (default: repo data/)")
    ap.add_argument("--tenant", default="TEN-LEDBETTER")
    ap.add_argument("--client-id", default="IC-DEMO-CHATBOT")
    args = ap.parse_args()

    settings = Settings.load(Path(args.data_dir) if args.data_dir else None)
    conn = db.connect(settings.db_path("ocrp"))
    clock = Clock()
    limiter = RateLimiter(conn, clock)
    svc = IntegrationHandoffService(settings.db_path("ocrp"), clock, limiter,
                                    data_dir=settings.data_dir)
    out = svc.ensure_demo_partner(tenant_id=args.tenant, client_id=args.client_id)
    conn.close()
    out["data_dir"] = str(settings.data_dir)
    out["note"] = "NONPRODUCTION demo client; secret derives from the data directory"
    print(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())