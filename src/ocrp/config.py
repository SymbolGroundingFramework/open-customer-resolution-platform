"""OCRP settings, paths and adapter posture.

All configuration is explicit and discoverable; nothing is tied to the author's
Windows paths. Environment variables use the OCRP_ prefix.
  OCRP_DATA_DIR        directory holding the four SQLite databases
  OCRP_PROFILE         smoke | dev | benchmark | large
  OCRP_SEED            fixture seed
  OCRP_AS_OF           ISO-8601 fixed clock
  OCRP_LLM_BASE_URL    loopback endpoint of the local model server
  OCRP_LLM_MODEL       optional explicit model id; discovered when unset
  OCRP_LLM_API_KEY     optional bearer key for an opted-in cloud endpoint
                       (never logged, never written to files; local default)
  OCRP_BIND_HOST       loopback bind address (refused if non-loopback without --allow-public)
  OCRP_BIND_PORT       HTTP port
"""

from __future__ import annotations

import ipaddress
import os
from dataclasses import dataclass, field
from pathlib import Path

PKG_ROOT = Path(__file__).resolve().parents[2]  # .../ocrp
DEFAULT_AS_OF = "2026-12-11T12:00:00Z"
DB_NAMES = ("ocrp", "processor", "warehouse", "carrier")


class ConfigError(RuntimeError):
    pass


def _env(name: str, default: str) -> str:
    value = os.environ.get(name)
    return default if value is None or value == "" else value


def is_loopback(host: str) -> bool:
    if host in ("localhost",):
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    profile: str = "smoke"
    seed: int = 117
    as_of: str = DEFAULT_AS_OF
    llm_base_url: str = "http://127.0.0.1:8080"
    llm_model: str | None = None
    llm_api_key: str | None = None
    bind_host: str = "127.0.0.1"
    bind_port: int = 8088
    allow_public_bind: bool = False
    threat_detector: str = "ONLINE"
    allow_reset: bool = False
    extra: dict = field(default_factory=dict)

    # ---- database handles (ADR-008: four independent files) ----
    def db_path(self, name: str) -> Path:
        if name not in DB_NAMES:
            raise ConfigError(f"unknown database {name!r}")
        return self.data_dir / f"{name}.sqlite"

    @property
    def all_db_paths(self) -> dict[str, Path]:
        return {n: self.db_path(n) for n in DB_NAMES}

    @property
    def artifacts_dir(self) -> Path:
        return PKG_ROOT / "artifacts"

    @property
    def web_dir(self) -> Path:
        return PKG_ROOT / "web"

    def validate_bind(self) -> None:
        if not is_loopback(self.bind_host) and not self.allow_public_bind:
            raise ConfigError(
                f"refusing to bind {self.bind_host}: OCRP binds loopback by default. "
                "Pass --allow-public only after reviewing SEC-013."
            )


def load(data_dir: Path | None = None, **overrides) -> Settings:
    base = Path(data_dir if data_dir is not None else _env("OCRP_DATA_DIR", str(PKG_ROOT / "data")))
    values = {
        "data_dir": base,
        "profile": _env("OCRP_PROFILE", "smoke"),
        "seed": int(_env("OCRP_SEED", "117")),
        "as_of": _env("OCRP_AS_OF", DEFAULT_AS_OF),
        "llm_base_url": _env("OCRP_LLM_BASE_URL", "http://127.0.0.1:8080"),
        "llm_model": os.environ.get("OCRP_LLM_MODEL") or None,
        "llm_api_key": os.environ.get("OCRP_LLM_API_KEY") or None,
        "bind_host": _env("OCRP_BIND_HOST", "127.0.0.1"),
        "bind_port": int(_env("OCRP_BIND_PORT", "8088")),
        "threat_detector": _env("OCRP_THREAT_DETECTOR", "ONLINE"),
        "allow_reset": _env("OCRP_DEV_RESET_OK", "0") == "1",
    }
    values.update({k: v for k, v in overrides.items() if v is not None})
    return Settings(**values)
