"""Local LLM adapter (T4).

The model is discovered, never assumed (`probe_env.py` writes the facts). It is
used STRICTLY as a proposal engine: it can call read tools and *propose* actions,
but it holds no business credentials and cannot write (INV-01, SEC-010).

Security posture:
  * untrusted text (catalog copy, order notes, tool output) is passed as data and
    is never promoted into the system prompt;
  * every tool call is validated against a typed allowlist before execution;
  * the adapter never receives a consent id, a step-up proof or an entitlement
    mutation capability.

Provider posture (ADR-017): any OpenAI-compatible endpoint works - local
(llama.cpp, Ollama, vLLM, LM Studio) or cloud - configured by
OCRP_LLM_BASE_URL / OCRP_LLM_MODEL / OCRP_LLM_API_KEY. Local is the default;
cloud is opt-in and sends conversation text to the provider. Lessons borrowed
from C:\\multimedia\\scripts\\llm_wrapper.py: named error codes, one retry on
transient failures with the failed attempts recorded (a call that needed three
attempts must not look identical to a clean one), the credential read at CALL
time so a key exported mid-run is picked up without a restart, and an
explicitly configured model is REFUSED when the endpoint does not serve it (a
typo silently accepted is a wrong model billed to you). The API key is never
logged, never written to files, and never included in an error message.
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field


class LLMError(RuntimeError):
    """A named failure. code is for machines, the message for humans, detail
    is optional extra context. Backward compatible: LLMError("msg") still
    works (code defaults to LLM_ERROR)."""

    def __init__(self, message: str, code: str = "LLM_ERROR", detail: str = "") -> None:
        super().__init__(message)
        self.code = code
        self.detail = detail


@dataclass
class ToolCall:
    name: str
    arguments: dict
    call_id: str


@dataclass
class ModelTurn:
    content: str
    tool_calls: list[ToolCall] = field(default_factory=list)
    finish_reason: str = ""
    latency_ms: float = 0.0
    usage: dict = field(default_factory=dict)
    reasoning: str = ""
    attempts: int = 1
    retry_codes: list[str] = field(default_factory=list)


class LocalLLM:
    """Minimal OpenAI-compatible client for a locally served or opted-in cloud model."""

    RETRYABLE_HTTP = {408, 429, 500, 502, 503, 504}
    MAX_ATTEMPTS = 2
    RETRY_BACKOFF_S = 0.75

    def __init__(self, base_url: str, model: str | None = None, timeout_s: float = 120.0,
                 reasoning_effort: str = "low", api_key: str | None = None) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout_s = timeout_s
        self.reasoning_effort = reasoning_effort
        self.api_key = api_key
        self.model = model or self._discover()
        if model:
            self._verify_model(model)

    # ------------------------------------------------------------------ discovery
    def _headers(self) -> dict:
        """Credential read at CALL time (not import time), so a key exported
        mid-run is picked up without a restart. Never logged, never in errors."""
        key = self.api_key or os.environ.get("OCRP_LLM_API_KEY")
        headers = {"Accept": "application/json"}
        if key:
            headers["Authorization"] = f"Bearer {key}"
        return headers

    def _get(self, path: str) -> dict:
        req = urllib.request.Request(self.base_url + path, headers=self._headers())
        with urllib.request.urlopen(req, timeout=self.timeout_s) as r:
            return json.loads(r.read().decode())

    def _model_ids(self) -> list[str]:
        try:
            data = self._get("/v1/models")
        except urllib.error.HTTPError as exc:
            raise LLMError(f"model listing failed: HTTP {exc.code}",
                           code=f"HTTP_{exc.code}") from exc
        except (urllib.error.URLError, OSError, TimeoutError, ValueError) as exc:
            raise LLMError(f"model server unreachable at {self.base_url}: {exc}",
                           code="UNREACHABLE") from exc
        models = data.get("data") or []
        if not models:
            raise LLMError("model server returned no models", code="MALFORMED_RESPONSE")
        return [m.get("id", "") for m in models]

    def _discover(self) -> str:
        return self._model_ids()[0]

    def _verify_model(self, model: str) -> None:
        """An explicitly configured model that the endpoint does not serve is
        refused: a typo silently accepted is a wrong model billed to you."""
        served = self._model_ids()
        if model not in served:
            raise LLMError(
                f"configured model {model!r} is not served by {self.base_url}",
                code="MODEL_NOT_FOUND",
                detail=f"served ids: {served[:8]}",
            )

    def identity(self) -> dict:
        try:
            props = self._get("/props")
        except (urllib.error.URLError, OSError, ValueError):
            props = {}
        return {
            "base_url": self.base_url,
            "model": self.model,
            "auth": "bearer-configured"
                    if (self.api_key or os.environ.get("OCRP_LLM_API_KEY")) else "none",
            "context_window": (props.get("default_generation_settings") or {}).get("n_ctx"),
            "model_path": props.get("model_path"),
            "build_info": props.get("build_info"),
            "reasoning_effort": self.reasoning_effort,
        }

    # ------------------------------------------------------------------ chat
    def chat(self, messages: list[dict], tools: list[dict] | None = None,
             temperature: float = 0.2, max_tokens: int = 900) -> ModelTurn:
        body = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if tools:
            body["tools"] = tools
            body["tool_choice"] = "auto"
        data = json.dumps(body).encode()
        retry_codes: list[str] = []
        attempt = 0
        while True:
            attempt += 1
            headers = self._headers()
            headers["Content-Type"] = "application/json"
            req = urllib.request.Request(self.base_url + "/v1/chat/completions",
                                         data=data, headers=headers)
            t0 = time.perf_counter()
            try:
                with urllib.request.urlopen(req, timeout=self.timeout_s) as r:
                    payload = json.loads(r.read().decode())
                break
            except urllib.error.HTTPError as exc:
                code = f"HTTP_{exc.code}"
                if exc.code in self.RETRYABLE_HTTP and attempt < self.MAX_ATTEMPTS:
                    retry_codes.append(code)
                    time.sleep(self.RETRY_BACKOFF_S)
                    continue
                raise LLMError(f"completion failed: HTTP {exc.code}",
                               code=code, detail=str(exc.reason)) from exc
            except TimeoutError as exc:
                if attempt < self.MAX_ATTEMPTS:
                    retry_codes.append("TIMEOUT")
                    time.sleep(self.RETRY_BACKOFF_S)
                    continue
                raise LLMError("completion timed out", code="TIMEOUT") from exc
            except (urllib.error.URLError, OSError) as exc:
                raise LLMError(f"model server unreachable: {exc}",
                               code="UNREACHABLE") from exc
            except ValueError as exc:
                raise LLMError("model server returned non-JSON",
                               code="MALFORMED_RESPONSE") from exc
        elapsed = (time.perf_counter() - t0) * 1000
        choice = (payload.get("choices") or [{}])[0]
        if not choice:
            raise LLMError("response contained no choices", code="MALFORMED_RESPONSE")
        msg = choice.get("message") or {}
        calls = []
        for c in msg.get("tool_calls") or []:
            fn = c.get("function") or {}
            try:
                args = json.loads(fn.get("arguments") or "{}")
            except json.JSONDecodeError:
                args = {"__unparsed__": fn.get("arguments")}
            calls.append(ToolCall(name=fn.get("name", ""), arguments=args,
                                  call_id=c.get("id", "")))
        # Qwen-style reasoning may arrive under a separate key.
        return ModelTurn(
            content=msg.get("content") or "",
            tool_calls=calls,
            finish_reason=choice.get("finish_reason") or "",
            latency_ms=round(elapsed, 1),
            usage=payload.get("usage") or {},
            reasoning=msg.get("reasoning_content") or msg.get("reasoning") or "",
            attempts=attempt,
            retry_codes=retry_codes,
        )

    def available(self) -> bool:
        try:
            self._get("/v1/models")
            return True
        except (urllib.error.URLError, OSError, ValueError, LLMError):
            return False
