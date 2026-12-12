"""Portal must degrade honestly when the LLM endpoint is dead at startup.

Regression guard for the ADR-017 behavior shift: LocalLLM construction now
probes /v1/models even for an explicitly configured model (MODEL_NOT_FOUND
enforcement), so a dead endpoint fails construction where it previously
succeeded. The server must still start, report UNSUPPORTED, keep serving the
public catalog, and never crash or pretend.
"""

from __future__ import annotations

import json
import threading
import urllib.request

import pytest

from ocrp.adapters.llm_local import LocalLLM, LLMError
from ocrp.api.app import make_server
from ocrp.config import Settings
from ocrp.domains.retail.generator import Seeds
from ocrp.domains.retail.store import seed_all

DEAD_LLM = "http://127.0.0.1:1"
AS_OF = "2026-12-11T12:00:00Z"
SEED = 117


def test_construction_failure_carries_named_code():
    with pytest.raises(LLMError) as ei:
        LocalLLM(DEAD_LLM, model="some-model")
    assert ei.value.code == "UNREACHABLE"


def test_portal_degrades_when_llm_dead_at_startup(tmp_path):
    settings = Settings(data_dir=tmp_path, profile="smoke", seed=SEED,
                        as_of=AS_OF, bind_port=0, llm_base_url=DEAD_LLM)
    seed_all(settings, Seeds("smoke", SEED, AS_OF), reset=True)
    srv = make_server(settings, port=0)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        base = f"http://127.0.0.1:{port}"
        with urllib.request.urlopen(base + "/v1/health", timeout=30) as r:
            body = json.loads(r.read())
        assert body["llm"]["status"] == "UNSUPPORTED"
        # The portal still serves the public catalog; nothing crashes.
        with urllib.request.urlopen(base + "/v1/catalog?q=jacket", timeout=30) as r:
            assert r.status == 200
    finally:
        srv.shutdown()
        srv.server_close()