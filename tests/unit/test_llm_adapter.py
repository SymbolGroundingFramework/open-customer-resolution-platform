"""Unit tests for the LLM adapter (ADR-017 provider posture).

Exercises the lessons borrowed from C:\\multimedia\\scripts\\llm_wrapper.py:
named error codes, one retry on transient failures with the failed attempts
recorded, the credential read at CALL time (never at import time), and refusal
of an explicitly configured model the endpoint does not serve.

A fake OpenAI-compatible server stands in for the model endpoint; no real
model and no network egress are involved.
"""

from __future__ import annotations

import json
import threading
import urllib.error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from ocrp.adapters.llm_local import LocalLLM, LLMError

SERVED_MODEL = "test-model"


def _ok_body() -> bytes:
    return json.dumps({
        "choices": [{"message": {"content": "hi"}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 1, "completion_tokens": 1},
    }).encode()


class _Handler(BaseHTTPRequestHandler):
    script: list = []
    seen_headers: list = []

    def do_GET(self):
        if self.path == "/v1/models":
            self._send(200, json.dumps({"data": [{"id": SERVED_MODEL}]}).encode())
        else:
            self._send(404, b"{}")

    def do_POST(self):
        _Handler.seen_headers.append(dict(self.headers))
        status, body = _Handler.script.pop(0) if _Handler.script else (200, _ok_body())
        self._send(status, body)

    def _send(self, status: int, body: bytes):
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


@pytest.fixture()
def server():
    _Handler.script = []
    _Handler.seen_headers = []
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()
    srv.server_close()


MSGS = [{"role": "user", "content": "hello"}]


# ------------------------------------------------------------------ codes
def test_unreachable_gets_named_code():
    with pytest.raises(LLMError) as ei:
        LocalLLM("http://127.0.0.1:1")
    assert ei.value.code == "UNREACHABLE"


def test_malformed_json_gets_named_code(server):
    _Handler.script = [(200, b"not json")]
    llm = LocalLLM(server)
    with pytest.raises(LLMError) as ei:
        llm.chat(MSGS)
    assert ei.value.code == "MALFORMED_RESPONSE"


def test_empty_choices_gets_named_code(server):
    _Handler.script = [(200, json.dumps({"choices": []}).encode())]
    llm = LocalLLM(server)
    with pytest.raises(LLMError) as ei:
        llm.chat(MSGS)
    assert ei.value.code == "MALFORMED_RESPONSE"


def test_error_message_backward_compatible():
    err = LLMError("simulated outage")
    assert str(err) == "simulated outage"
    assert err.code == "LLM_ERROR"


# ------------------------------------------------------------------ retry
def test_transient_failure_retried_and_recorded(server):
    _Handler.script = [(429, b'{"error":"slow down"}'), (200, _ok_body())]
    llm = LocalLLM(server)
    turn = llm.chat(MSGS)
    assert turn.content == "hi"
    assert turn.attempts == 2
    assert turn.retry_codes == ["HTTP_429"]


def test_retries_are_bounded(server):
    _Handler.script = [(429, b"{}"), (429, b"{}")]
    llm = LocalLLM(server)
    with pytest.raises(LLMError) as ei:
        llm.chat(MSGS)
    assert ei.value.code == "HTTP_429"
    assert len(_Handler.seen_headers) == 2  # MAX_ATTEMPTS = 2, never more


def test_non_retryable_http_fails_fast(server):
    _Handler.script = [(401, b'{"error":"bad key"}')]
    llm = LocalLLM(server)
    with pytest.raises(LLMError) as ei:
        llm.chat(MSGS)
    assert ei.value.code == "HTTP_401"
    assert len(_Handler.seen_headers) == 1


# ------------------------------------------------------------------ credential
def test_api_key_read_at_call_time(server, monkeypatch):
    llm = LocalLLM(server)  # constructed BEFORE the env var exists
    assert llm.identity()["auth"] == "none"
    monkeypatch.setenv("OCRP_LLM_API_KEY", "sekret123")
    llm.chat(MSGS)
    assert _Handler.seen_headers[-1].get("Authorization") == "Bearer sekret123"
    assert llm.identity()["auth"] == "bearer-configured"


def test_key_never_appears_in_errors(server, monkeypatch):
    _Handler.script = [(401, b'{"error":"bad"}')]
    monkeypatch.setenv("OCRP_LLM_API_KEY", "sekret123")
    llm = LocalLLM(server)
    with pytest.raises(LLMError) as ei:
        llm.chat(MSGS)
    assert "sekret123" not in str(ei.value)
    assert "sekret123" not in ei.value.detail


# ------------------------------------------------------------------ model validation
def test_configured_model_must_be_served(server):
    with pytest.raises(LLMError) as ei:
        LocalLLM(server, model="typo-model")
    assert ei.value.code == "MODEL_NOT_FOUND"


def test_configured_model_accepted_when_served(server):
    llm = LocalLLM(server, model=SERVED_MODEL)
    assert llm.model == SERVED_MODEL


def test_discovery_picks_first_served_model(server):
    llm = LocalLLM(server)
    assert llm.model == SERVED_MODEL