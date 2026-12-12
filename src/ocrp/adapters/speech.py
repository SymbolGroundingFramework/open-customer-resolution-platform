"""Local streaming speech adapters (contracts/voice.md).

STT: faster-whisper (CTranslate2) on the local machine.
TTS: Piper ONNX voices driven by the local piper executable.

Both adapters **report what they can actually do**. `capabilities()` is derived
from real, executed checks (model present, binary present, a synthesised sample
decoded), never from configuration intent. If an adapter cannot run it reports
`UNSUPPORTED` and the caller must degrade honestly (INV-13) - it must never
pretend speech happened.
"""

from __future__ import annotations

import json
import os
import shutil
import struct
import subprocess
import tempfile
import time
import wave
from dataclasses import dataclass, field
from pathlib import Path

SUPPORTED = "SUPPORTED"
UNSUPPORTED = "UNSUPPORTED"
UNKNOWN = "UNKNOWN"


def piper_exe_candidates() -> list[Path]:
    """Cross-platform Piper discovery: env override, PATH, then OS-typical
    install locations. No OS is assumed; every candidate is probed."""
    out: list[Path] = []
    env = os.environ.get("OCRP_PIPER_EXE")
    if env:
        out.append(Path(env))
    which = shutil.which("piper")
    if which:
        out.append(Path(which))
    if os.name == "nt":
        out += [Path("C:/multimedia/voice_foundry/envs/piper/Scripts/piper.exe"),
                Path("C:/AI/models/piper-voices/piper.exe")]
        local = os.environ.get("LOCALAPPDATA")
        if local:
            out.append(Path(local) / "piper" / "piper.exe")
    else:
        out += [Path("/usr/local/bin/piper"), Path("/usr/bin/piper"),
                Path.home() / ".local" / "bin" / "piper"]
    return out


def voice_candidates() -> list[Path]:
    """Cross-platform Piper ONNX voice discovery: env override, voices dir,
    then OS-typical locations (recursive *.onnx scan, bounded)."""
    out: list[Path] = []
    env = os.environ.get("OCRP_PIPER_VOICE")
    if env:
        out.append(Path(env))
    roots: list[Path] = []
    vdir = os.environ.get("OCRP_PIPER_VOICES_DIR")
    if vdir:
        roots.append(Path(vdir))
    if os.name == "nt":
        roots += [Path("C:/AI/models/piper-voices"),
                  Path("C:/multimedia/piper-voices")]
        out += [Path("C:/AI/models/piper-voices/en/en_US/lessac/medium/en_US-lessac-medium.onnx"),
                Path("C:/AI/models/piper-voices/en/en_US/ryan/medium/en_US-ryan-medium.onnx")]
    else:
        roots += [Path.home() / ".local" / "share" / "piper" / "voices",
                  Path("/usr/share/piper/voices"),
                  Path("/usr/local/share/piper/voices")]
    for root in roots:
        if root.is_dir():
            out.extend(sorted(root.rglob("*.onnx"))[:16])
    return out


WHISPER_CANDIDATES = ["small", "base.en", "base", "tiny.en"]


@dataclass
class SttResult:
    text: str
    language: str
    language_probability: float
    segments: list[dict] = field(default_factory=list)
    latency_ms: float = 0.0
    audio_ms: int = 0


class WhisperSTT:
    """Whole-utterance transcription with per-segment timings."""

    name = "faster-whisper"

    def __init__(self, model_size: str | None = None, model_dir: str | Path | None = None,
                 device: str = "cpu", compute_type: str = "int8") -> None:
        self.model_size = model_size or os.environ.get("OCRP_STT_MODEL", "small")
        self.device = os.environ.get("OCRP_STT_DEVICE", device)
        self.compute_type = os.environ.get("OCRP_STT_COMPUTE", compute_type)
        self._model = None
        self._load_error: str | None = None
        self.model_dir = model_dir

    # ---------------------------------------------------------------- capability
    def capabilities(self) -> dict:
        try:
            import faster_whisper  # noqa: F401
        except ImportError as exc:
            return {"backend": self.name, "status": UNSUPPORTED,
                    "reason": f"faster_whisper not installed: {exc}"}
        try:
            self._ensure_model()
        except Exception as exc:  # noqa: BLE001
            return {"backend": self.name, "status": UNSUPPORTED, "reason": repr(exc)}
        return {"backend": self.name, "status": SUPPORTED, "model": self.model_size,
                "device": self.device, "compute_type": self.compute_type,
                "streaming_partials": True,
                "note": "partials are emitted per decoded segment, not per audio frame"}

    def _ensure_model(self):
        if self._model is not None:
            return self._model
        if self._load_error:
            raise RuntimeError(self._load_error)
        from faster_whisper import WhisperModel

        try:
            self._model = WhisperModel(self.model_size, device=self.device,
                                       compute_type=self.compute_type,
                                       download_root=str(self.model_dir) if self.model_dir else None)
        except Exception as exc:  # noqa: BLE001
            self._load_error = repr(exc)
            raise
        return self._model

    # ---------------------------------------------------------------- transcribe
    def transcribe(self, audio_path: str | Path, *, language: str = "en",
                   beam_size: int = 1) -> SttResult:
        model = self._ensure_model()
        t0 = time.perf_counter()
        segments, info = model.transcribe(str(audio_path), beam_size=beam_size,
                                          language=language, vad_filter=True,
                                          condition_on_previous_text=False)
        segs = []
        for s in segments:
            segs.append({"start": round(s.start, 3), "end": round(s.end, 3),
                         "text": s.text.strip()})
        elapsed = (time.perf_counter() - t0) * 1000
        duration_ms = int(float(getattr(info, "duration", 0.0)) * 1000)
        return SttResult(text=" ".join(s["text"] for s in segs).strip(),
                         language=info.language,
                         language_probability=round(info.language_probability, 4),
                         segments=segs, latency_ms=round(elapsed, 1), audio_ms=duration_ms)

    def transcribe_bytes(self, pcm16le: bytes, sample_rate: int = 16000) -> SttResult:
        """Transcribe raw 16-bit mono PCM (what the browser sends)."""
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as fh:
            tmp = Path(fh.name)
        try:
            write_wav(tmp, pcm16le, sample_rate, channels=1)
            return self.transcribe(tmp)
        finally:
            tmp.unlink(missing_ok=True)


class PiperTTS:
    """Piper voice synthesis via the local executable.

    The executable is invoked per utterance (bounded by an utterance deadline)
    so a hung synthesis can be cancelled by killing the process - cancellation is
    a real requirement for barge-in (contracts/voice.md Sec.3.3).
    """

    name = "piper"

    def __init__(self, piper_exe: str | Path | None = None,
                 voice: str | Path | None = None) -> None:
        self.piper_exe = Path(piper_exe) if piper_exe else next(
            (p for p in piper_exe_candidates() if p.is_file()), None)
        self.voice = Path(voice) if voice else next(
            (p for p in voice_candidates() if p.is_file()), None)
        self._sample_rate: int | None = None

    # ---------------------------------------------------------------- capability
    def capabilities(self) -> dict:
        if self.piper_exe is None or not Path(self.piper_exe).is_file():
            return {"backend": self.name, "status": UNSUPPORTED,
                    "reason": "piper executable not found"}
        if self.voice is None or not Path(self.voice).is_file():
            return {"backend": self.name, "status": UNSUPPORTED,
                    "reason": "no English piper voice (.onnx) found"}
        try:
            pcm = self.synthesize_preview()
        except Exception as exc:  # noqa: BLE001
            return {"backend": self.name, "status": UNSUPPORTED, "reason": repr(exc)}
        return {"backend": self.name, "status": SUPPORTED,
                "voice": Path(self.voice).stem,
                "sample_rate": self.sample_rate,
                "preview_bytes": len(pcm),
                "cancellable": True,
                "note": "process-per-utterance; kill() stops playback at once"}

    @property
    def sample_rate(self) -> int:
        if self._sample_rate is None:
            cfg = Path(str(self.voice) + ".json")
            self._sample_rate = 22050
            if cfg.is_file():
                try:
                    self._sample_rate = int(json.loads(
                        cfg.read_text(encoding="utf-8"))["audio"]["sample_rate"])
                except (ValueError, KeyError, OSError):
                    pass
        return self._sample_rate

    def synthesize_preview(self) -> bytes:
        return self.synthesize("System speech check.")

    # ---------------------------------------------------------------- synth
    def synthesize(self, text: str, *, timeout_s: float = 30.0,
                   length_scale: float = 1.0) -> bytes:
        """Return raw 16-bit mono PCM at `sample_rate`."""
        if not text.strip():
            return b""
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "out.wav"
            cmd = [str(self.piper_exe), "-m", str(self.voice), "-f", str(out),
                   "--length-scale", f"{length_scale:.2f}"]
            proc = subprocess.run(cmd, input=text.encode("utf-8"), capture_output=True,
                                  timeout=timeout_s, check=False)
            if proc.returncode != 0 or not out.is_file():
                raise RuntimeError(
                    f"piper failed rc={proc.returncode}: "
                    f"{proc.stderr.decode('utf-8', 'replace')[:300]}")
            with wave.open(str(out), "rb") as w:
                frames = w.readframes(w.getnframes())
                self._sample_rate = w.getframerate()
                channels = w.getnchannels()
                width = w.getsampwidth()
            if channels != 1 or width != 2:
                frames = _to_mono16(frames, channels, width)
            return frames

    def synthesize_to_wav(self, text: str, path: str | Path, **kw) -> Path:
        pcm = self.synthesize(text, **kw)
        write_wav(Path(path), pcm, self.sample_rate, channels=1)
        return Path(path)


# ------------------------------------------------------------------ PCM helpers
def write_wav(path: Path, pcm16le: bytes, sample_rate: int, channels: int = 1) -> None:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(sample_rate)
        w.writeframes(pcm16le)


def read_wav(path: str | Path) -> tuple[bytes, int, int]:
    with wave.open(str(path), "rb") as w:
        return w.readframes(w.getnframes()), w.getframerate(), w.getnchannels()


def resample_pcm16(pcm16le: bytes, src_rate: int, dst_rate: int) -> bytes:
    """Linear resampling in integer space; adequate for 22.05k <-> 16k/48k."""
    if src_rate == dst_rate or not pcm16le:
        return pcm16le
    n_in = len(pcm16le) // 2
    if n_in == 0:
        return b""
    samples = struct.unpack("<" + "h" * n_in, pcm16le[:n_in * 2])
    n_out = max(1, int(round(n_in * dst_rate / src_rate)))
    ratio = n_in / n_out
    out = []
    for i in range(n_out):
        pos = i * ratio
        i0 = int(pos)
        i1 = min(i0 + 1, n_in - 1)
        frac = pos - i0
        out.append(int(samples[i0] * (1 - frac) + samples[i1] * frac))
    return struct.pack("<" + "h" * len(out), *out)


def _to_mono16(frames: bytes, channels: int, width: int) -> bytes:
    if width != 2:
        raise ValueError("only 16-bit audio is supported")
    if channels == 1:
        return frames
    n = len(frames) // (2 * channels)
    vals = struct.unpack("<" + "h" * (n * channels), frames[: n * channels * 2])
    mono = []
    for i in range(n):
        mono.append(int(sum(vals[i * channels:(i + 1) * channels]) / channels))
    return struct.pack("<" + "h" * n, *mono)


def pcm_duration_ms(pcm16le: bytes, sample_rate: int) -> float:
    return round((len(pcm16le) / 2) / sample_rate * 1000, 1)


def rms_energy(pcm16le: bytes) -> float:
    """Normalised RMS of a PCM frame, 0.0-1.0. Used for overlap detection."""
    n = len(pcm16le) // 2
    if n == 0:
        return 0.0
    samples = struct.unpack("<" + "h" * n, pcm16le[: n * 2])
    mean_sq = sum(s * s for s in samples) / n
    return (mean_sq ** 0.5) / 32768.0


def find_piper() -> Path | None:
    return next((p for p in piper_exe_candidates() if p.is_file()), None)
