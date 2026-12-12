"""Live check: the real local Qwen4 drives the typed catalog end-to-end."""

import pathlib
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
for p in (str(ROOT / "src"), str(ROOT), str(ROOT / "evaluator")):
    sys.path.insert(0, p)

from ocrp.adapters.llm_local import LocalLLM      # noqa: E402
from ocrp.config import Settings                   # noqa: E402
from ocrp.interaction.agent import ResolutionAgent  # noqa: E402
from tests.harness import AS_OF, SEED, build, close  # noqa: E402

td = pathlib.Path(tempfile.mkdtemp())
s = Settings(data_dir=td, profile="smoke", seed=SEED, as_of=AS_OF)
h = build(s)
try:
    llm = LocalLLM("http://127.0.0.1:8080")
    print("model identity:", llm.identity())
    agent = ResolutionAgent(llm, h.conn, h.gateway, h.clock, h.audit)
    p = h.login_and_principal()
    h.ensure_intent("CASE-LIVE", 1)

    turns = [
        "Hi, my jacket from order ORD-88421 is too small. Can you check it?",
        "I'd like to return it for a refund please.",
    ]
    history: list[dict] = []
    for text in turns:
        r = agent.respond(principal=p, case_id="CASE-LIVE", history=history, user_text=text)
        print(f"\nUSER: {text}")
        print(f"AGENT: {r.text}")
        print(f"  tools: {r.tool_trace}")
        print(f"  proposals: {r.proposals}")
        print(f"  model: {r.model}")
        history += [{"role": "user", "content": text},
                    {"role": "assistant", "content": r.text}]

    # Verify nothing was written except proposals.
    ops = h.conn.execute("SELECT COUNT(*) FROM operations").fetchone()[0]
    props = h.conn.execute("SELECT COUNT(*) FROM proposals").fetchone()[0]
    print(f"\noperations created by model: {ops}  (must be 0)")
    print(f"proposals created: {props}")
    print("oracle:", {k: v for k, v in h.evaluator().evaluate().items()
                       if k in ("ok", "p0_count", "effect_count")})
finally:
    close(h)
