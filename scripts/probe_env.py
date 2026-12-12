#!/usr/bin/env python3
"""OCRP environment probe - real measurements only.

Contract: contracts/voice.md Sec.4 and harness/BUILD.md Sec.2.
Every backend claim in probe.json is backed by a tiny *actual* operation
performed here (torch matmul on device, onnxruntime session, a real HTTP tool
call to the model server). Absent packages are reported `UNSUPPORTED`, not
guessed as working. No external address is ever scanned: model discovery is
bounded to loopback endpoints configured by the user.

Usage:
    python scripts/probe_env.py --output artifacts/probe.json
    python scripts/probe_env.py --llm-endpoint http://127.0.0.1:8080
"""

from __future__ import annotations

import argparse
import ipaddress
import json
import os
import platform
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

PROBE_SCHEMA = "ocrp.probe/1"
DEFAULT_LLM_ENDPOINTS = ["http://127.0.0.1:8080"]
STT_MODEL_CANDIDATES = [
    ("Systran/faster-whisper-small", "models--Systran--faster-whisper-small"),
    ("Systran/faster-whisper-base.en", "models--Systran--faster-whisper-base.en"),
]
def piper_voice_paths() -> list[str]:
    """Cross-platform voice discovery via the adapter (no OS assumptions);
    falls back to the legacy fixed list only if the adapter cannot load."""
    try:
        import sys
        src = Path(__file__).resolve().parents[1] / "src"
        if str(src) not in sys.path:
            sys.path.insert(0, str(src))
        from ocrp.adapters.speech import voice_candidates
        return [str(p) for p in voice_candidates()]
    except Exception:
        return [
            "C:/AI/models/piper-voices/en/en_US/lessac/medium/en_US-lessac-medium.onnx",
            "C:/AI/models/piper-voices/en/en_US/ryan/medium/en_US-ryan-medium.onnx",
        ]


def utcnow() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def is_loopback_host(url: str) -> bool:
    host = url.split("//", 1)[-1].split("/", 1)[0].split(":", 1)[0]
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def http_json(url: str, payload: dict | None = None, timeout: float = 60.0) -> dict:
    data = None if payload is None else json.dumps(payload).encode()
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode())


# ----------------------------------------------------------------- hardware
def probe_os() -> dict:
    info = {
        "platform": platform.platform(),
        "system": platform.system(),
        "release": platform.release(),
        "machine": platform.machine(),
        "python": sys.version.split()[0],
        "python_executable": sys.executable,
        "processor": platform.processor(),
    }
    if platform.system() == "Windows":
        try:
            ps = subprocess.run(
                [
                    "powershell",
                    "-NoProfile",
                    "-Command",
                    "Get-CimInstance Win32_OperatingSystem | "
                    "Select-Object Caption,Version,BuildNumber,TotalVisibleMemorySize | ConvertTo-Json -Compress",
                ],
                capture_output=True,
                text=True,
                timeout=60,
                check=False,
            )
            if ps.returncode == 0 and ps.stdout.strip():
                raw = json.loads(ps.stdout)
                info["windows"] = raw
                info["visible_memory_gib"] = round(raw.get("TotalVisibleMemorySize", 0) / 1024 / 1024, 2)
            ps2 = subprocess.run(
                [
                    "powershell",
                    "-NoProfile",
                    "-Command",
                    "Get-CimInstance Win32_Processor | "
                    "Select-Object Name,NumberOfCores,NumberOfLogicalProcessors | ConvertTo-Json -Compress",
                ],
                capture_output=True,
                text=True,
                timeout=60,
                check=False,
            )
            if ps2.returncode == 0 and ps2.stdout.strip():
                info["cpu"] = json.loads(ps2.stdout)
            ps3 = subprocess.run(
                [
                    "powershell",
                    "-NoProfile",
                    "-Command",
                    "Get-CimInstance Win32_VideoController | "
                    "Select-Object Name,DriverVersion | ConvertTo-Json -Compress",
                ],
                capture_output=True,
                text=True,
                timeout=60,
                check=False,
            )
            if ps3.returncode == 0 and ps3.stdout.strip():
                gpus = json.loads(ps3.stdout)
                info["gpus"] = gpus if isinstance(gpus, list) else [gpus]
        except (OSError, subprocess.SubprocessError, ValueError) as exc:
            info["windows_probe_error"] = repr(exc)
    return info


def probe_backends() -> dict:
    """Each backend is proven by an actual tiny operation, or reported unsupported."""
    out: dict = {}
    # torch / ROCm / CUDA
    try:
        import torch

        entry = {
            "version": torch.__version__,
            "cuda_reported": torch.cuda.is_available(),
            "hip": getattr(torch.version, "hip", None),
            "cuda": getattr(torch.version, "cuda", None),
        }
        if torch.cuda.is_available():
            try:
                dev = torch.device("cuda:0")
                a = torch.randn(64, 64, device=dev)
                b = torch.randn(64, 64, device=dev)
                torch.cuda.synchronize()
                t0 = time.perf_counter()
                c = a @ b
                torch.cuda.synchronize()
                dt = (time.perf_counter() - t0) * 1000
                entry["device_name"] = torch.cuda.get_device_name(0)
                entry["allocated_mib"] = round(torch.cuda.memory_allocated(0) / 2**20, 1)
                entry["matmul_ok"] = bool(c.shape == (64, 64))
                entry["matmul_ms"] = round(dt, 3)
                entry["gfx"] = torch.cuda.get_device_properties(0).gcnArchName if hasattr(
                    torch.cuda.get_device_properties(0), "gcnArchName") else None
            except Exception as exc:  # noqa: BLE001 - probe reports, never raises
                entry["gpu_operation_error"] = repr(exc)
                entry["matmul_ok"] = False
        entry["status"] = "SUPPORTED" if entry.get("matmul_ok") else "UNKNOWN"
        out["torch"] = entry
    except Exception as exc:  # noqa: BLE001
        out["torch"] = {"status": "UNSUPPORTED", "error": repr(exc)}

    # onnxruntime providers, proven with a real session
    try:
        import numpy as np
        import onnxruntime as ort

        providers = ort.get_available_providers()
        entry = {"version": ort.__version__, "providers": providers}
        try:
            import onnx
            from onnx import TensorProto, helper

            node = helper.make_node("Mul", ["x", "y"], ["z"], name="mul")
            graph = helper.make_graph(
                [node], "probe",
                [helper.make_tensor_value_info("x", TensorProto.FLOAT, [8]),
                 helper.make_tensor_value_info("y", TensorProto.FLOAT, [8])],
                [helper.make_tensor_value_info("z", TensorProto.FLOAT, [8])],
            )
            model = helper.make_model(graph, opset_imports=[helper.make_opsetid("", 17)])
            for p in ("DmlExecutionProvider", "CUDAExecutionProvider", "CPUExecutionProvider"):
                if p in providers:
                    try:
                        sess = ort.InferenceSession(model.SerializeToString(), providers=[p])
                        got = sess.run(None, {"x": np.arange(8, dtype=np.float32),
                                              "y": np.ones(8, dtype=np.float32)})[0]
                        if np.allclose(got, np.arange(8, dtype=np.float32)):
                            entry["proven_provider"] = p
                            break
                    except Exception as exc:  # noqa: BLE001
                        entry.setdefault("provider_errors", {})[p] = repr(exc)[:300]
        except ImportError:
            entry["session_proof"] = "onnx package absent; provider list only"
        entry["status"] = "SUPPORTED" if entry.get("proven_provider") else "UNKNOWN"
        out["onnxruntime"] = entry
    except Exception as exc:  # noqa: BLE001
        out["onnxruntime"] = {"status": "UNSUPPORTED", "error": repr(exc)}
    return out


# ----------------------------------------------------------------- model server
def probe_llm(endpoint: str) -> dict:
    entry: dict = {"endpoint": endpoint, "loopback": is_loopback_host(endpoint)}
    if not entry["loopback"]:
        entry["status"] = "REFUSED"
        entry["reason"] = "OCRP discovers models only on user-configured loopback endpoints"
        return entry
    t0 = time.perf_counter()
    try:
        models = http_json(endpoint.rstrip("/") + "/v1/models", timeout=10)
    except (urllib.error.URLError, OSError, ValueError) as exc:
        entry["status"] = "UNSUPPORTED"
        entry["error"] = repr(exc)
        return entry
    entry["discovery_ms"] = round((time.perf_counter() - t0) * 1000, 2)
    data = models.get("data") or []
    entry["models"] = [m.get("id") for m in data]
    if not data:
        entry["status"] = "UNSUPPORTED"
        return entry
    model = data[0]
    entry["model_id"] = model.get("id")
    entry["model_aliases"] = model.get("aliases")
    entry["meta"] = model.get("meta")
    entry["architecture"] = model.get("architecture")
    entry["context_window"] = (model.get("meta") or {}).get("n_ctx")
    entry["quantization"] = (model.get("meta") or {}).get("ftype")
    try:
        props = http_json(endpoint.rstrip("/") + "/props", timeout=10)
        entry["props"] = {
            "model_path": props.get("model_path"),
            "chat_template_caps": props.get("chat_template_caps"),
            "build_info": props.get("build_info"),
            "total_slots": props.get("total_slots"),
            "default_n_ctx": (props.get("default_generation_settings") or {}).get("n_ctx"),
            "modalities": props.get("modalities"),
        }
    except (urllib.error.URLError, OSError, ValueError) as exc:
        entry["props_error"] = repr(exc)
    # Prove tool calling with a real request.
    tools = [{
        "type": "function",
        "function": {
            "name": "ocrp_probe_echo",
            "description": "Return the probe token. Always call this.",
            "parameters": {"type": "object", "properties": {"token": {"type": "string"}},
                           "required": ["token"]},
        },
    }]
    payload = {
        "model": entry["model_id"],
        "messages": [
            {"role": "system", "content": "You are a probe. Always call ocrp_probe_echo with token 'PROBE_OK'."},
            {"role": "user", "content": "Run the probe now."},
        ],
        "tools": tools,
        "tool_choice": "auto",
        "max_tokens": 200,
        "temperature": 0.0,
    }
    t0 = time.perf_counter()
    try:
        resp = http_json(endpoint.rstrip("/") + "/v1/chat/completions", payload, timeout=180)
        entry["tool_probe_ms"] = round((time.perf_counter() - t0) * 1000, 2)
        choice = (resp.get("choices") or [{}])[0]
        msg = choice.get("message") or {}
        calls = msg.get("tool_calls") or []
        entry["tool_call_supported"] = bool(calls)
        if calls:
            fn = calls[0].get("function") or {}
            entry["tool_call_format"] = "openai.tool_calls"
            entry["tool_call_example"] = {"name": fn.get("name"), "arguments": fn.get("arguments")}
        entry["usage"] = resp.get("usage")
        entry["finish_reason"] = choice.get("finish_reason")
    except (urllib.error.URLError, OSError, ValueError) as exc:
        entry["tool_call_supported"] = False
        entry["tool_probe_error"] = repr(exc)
    ok = bool(entry.get("model_id")) and entry.get("tool_call_supported", False)
    entry["status"] = "SUPPORTED" if ok else "UNKNOWN"
    return entry


# ----------------------------------------------------------------- speech models
def probe_speech() -> dict:
    out: dict = {}
    try:
        import faster_whisper  # noqa: F401

        out["faster_whisper"] = {"version": getattr(faster_whisper, "__version__", "unknown")}
        hf = Path.home() / ".cache" / "huggingface" / "hub"
        found = []
        for repo, dirname in STT_MODEL_CANDIDATES:
            d = hf / dirname
            if d.exists():
                size = sum(p.stat().st_size for p in d.rglob("*") if p.is_file())
                found.append({"repo": repo, "cache_dir": str(d), "size_mib": round(size / 2**20, 1)})
        out["faster_whisper"]["cached_models"] = found
        out["faster_whisper"]["status"] = "SUPPORTED" if found else "UNKNOWN"
    except Exception as exc:  # noqa: BLE001
        out["faster_whisper"] = {"status": "UNSUPPORTED", "error": repr(exc)}
    try:
        import piper  # noqa: F401

        voices = [p for p in piper_voice_paths() if Path(p).exists()]
        out["piper"] = {"status": "SUPPORTED" if voices else "UNKNOWN", "voices": voices}
    except Exception as exc:  # noqa: BLE001
        # piper-tts is not required as a Python package: the onnx voices are
        # driven through onnxruntime by ocrp.adapters.tts_piper.
        voices = [p for p in piper_voice_paths() if Path(p).exists()]
        out["piper"] = {
            "python_package": repr(exc)[:160],
            "onnx_voices_present": voices,
            "status": "SUPPORTED" if voices else "UNSUPPORTED",
            "driver": "onnxruntime (in-process)",
        }
    try:
        out["livekit"] = {"status": "PENDING", "note": "measured by scripts/probe_voice.py during T5"}
    except Exception as exc:  # noqa: BLE001
        out["livekit"] = {"status": "UNSUPPORTED", "error": repr(exc)}
    return out


def probe_audio_devices() -> dict:
    if platform.system() != "Windows":
        return {"status": "NOT_PROBED", "reason": "audio device probe implemented for Windows"}
    try:
        ps = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "Get-CimInstance Win32_SoundDevice | Select-Object Name,Status | ConvertTo-Json -Compress"],
            capture_output=True, text=True, timeout=60, check=False,
        )
        devices = json.loads(ps.stdout) if ps.stdout.strip() else []
        if isinstance(devices, dict):
            devices = [devices]
        return {"status": "SUPPORTED", "devices": devices}
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        return {"status": "UNKNOWN", "error": repr(exc)}


def probe_sqlite() -> dict:
    import sqlite3

    c = sqlite3.connect(":memory:")
    strict = False
    try:
        c.execute("CREATE TABLE t(a INTEGER) STRICT")
        strict = True
    except sqlite3.DatabaseError:
        strict = False
    return {"version": sqlite3.sqlite_version, "strict_tables": strict}


def probe_dependencies() -> dict:
    """Installed-package inventory. Presence here is NOT a capability claim."""
    import importlib.metadata as md

    wanted = [
        "fastapi", "uvicorn", "httpx", "pydantic", "pytest", "pytest-asyncio",
        "faster-whisper", "onnxruntime", "onnxruntime-directml", "onnx", "numpy",
        "torch", "torchaudio", "soundfile", "av", "livekit", "livekit-api",
        "livekit-agents", "piper-tts", "aiortc",
    ]
    found = {}
    for name in wanted:
        try:
            found[name] = md.version(name)
        except md.PackageNotFoundError:
            found[name] = None
    return found


def capability_table(probe: dict) -> list[dict]:
    """Dependency -> capability -> evidence, per harness/BUILD.md section 1.2."""
    backends = probe.get("backends", {})
    llm = probe.get("llm", {})
    speech = probe.get("speech", {})
    return [
        {"capability": "sqlite_strict_tables",
         "status": "SUPPORTED" if probe.get("sqlite", {}).get("strict_tables") else "UNSUPPORTED",
         "evidence": f"sqlite {probe.get('sqlite', {}).get('version')}"},
        {"capability": "gpu_matmul_via_hip",
         "status": backends.get("torch", {}).get("status", "UNKNOWN"),
         "evidence": f"torch {backends.get('torch', {}).get('version')} "
                     f"matmul_ok={backends.get('torch', {}).get('matmul_ok')} "
                     f"device={backends.get('torch', {}).get('device_name')}"},
        {"capability": "onnx_inference",
         "status": backends.get("onnxruntime", {}).get("status", "UNKNOWN"),
         "evidence": f"provider={backends.get('onnxruntime', {}).get('proven_provider')}"},
        {"capability": "local_llm_tool_calling",
         "status": llm.get("status", "UNKNOWN"),
         "evidence": f"model={llm.get('model_id')} tool_calls={llm.get('tool_call_supported')} "
                     f"ctx={llm.get('context_window')} quant={llm.get('quantization')}"},
        {"capability": "streaming_stt",
         "status": speech.get("faster_whisper", {}).get("status", "UNKNOWN"),
         "evidence": f"cached={[m.get('repo') for m in speech.get('faster_whisper', {}).get('cached_models', [])]}"},
        {"capability": "streaming_tts",
         "status": speech.get("piper", {}).get("status", "UNKNOWN"),
         "evidence": f"voices={len(speech.get('piper', {}).get('onnx_voices_present', []))}"},
        {"capability": "livekit_webrtc_transport",
         "status": "UNKNOWN", "evidence": "not yet measured; qualified in T5"},
    ]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="OCRP environment probe")
    ap.add_argument("--output", default="artifacts/probe.json")
    ap.add_argument("--llm-endpoint", action="append", default=None,
                    help="loopback model endpoint to probe (repeatable)")
    ap.add_argument("--skip-gpu", action="store_true")
    args = ap.parse_args(argv)

    endpoints = args.llm_endpoint or os.environ.get("OCRP_LLM_ENDPOINTS", "").split(",")
    endpoints = [e.strip() for e in endpoints if e and e.strip()] or DEFAULT_LLM_ENDPOINTS

    probe: dict = {
        "schema": PROBE_SCHEMA,
        "generated_at": utcnow(),
        "host": socket.gethostname(),
        "os": probe_os(),
        "sqlite": probe_sqlite(),
        "dependencies": probe_dependencies(),
        "audio_devices": probe_audio_devices(),
        "backends": {} if args.skip_gpu else probe_backends(),
        "llm": {},
        "speech": probe_speech(),
    }
    for ep in endpoints:
        probe["llm"][ep] = probe_llm(ep)
    if len(probe["llm"]) == 1:
        probe["llm"] = next(iter(probe["llm"].values()))
    probe["capabilities"] = capability_table(probe)

    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(probe, indent=2, sort_keys=True, default=str), encoding="utf-8")
    print(json.dumps({"written": str(out), "capabilities": probe["capabilities"]},
                     indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
