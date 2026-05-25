"""Environment-driven config. Reads .env-style values from os.environ.

Load a .env file yourself (e.g. `python-dotenv`) or `export` the vars; this
module does not depend on python-dotenv so the package stays dependency-light.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Optional


def _load_dotenv(path: str = ".env") -> None:
    """Minimal .env loader: KEY=VALUE lines, '#' comments, no export keyword.
    Does not overwrite already-set environment variables."""
    p = Path(path)
    if not p.exists():
        return
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, val = line.partition("=")
        key, val = key.strip(), val.strip().strip('"').strip("'")
        os.environ.setdefault(key, val)


@dataclass
class Config:
    base_url: str
    username: Optional[str]
    password: Optional[str]
    token: Optional[str]
    timeout: float
    whisper_model: str
    piper_voice: Optional[str]
    route_threshold: float
    cache_threshold: float

    @classmethod
    def from_env(cls, dotenv: str = ".env") -> "Config":
        _load_dotenv(dotenv)
        return cls(
            base_url=os.environ.get("SYNAPCORES_BASE_URL", "http://localhost:8080"),
            username=os.environ.get("SYNAPCORES_USERNAME"),
            password=os.environ.get("SYNAPCORES_PASSWORD"),
            token=os.environ.get("SYNAPCORES_TOKEN"),
            timeout=float(os.environ.get("SYNAPCORES_TIMEOUT", "300")),
            whisper_model=os.environ.get("VOICE_STT_WHISPER_MODEL", "base"),
            piper_voice=os.environ.get("VOICE_TTS_PIPER_VOICE") or None,
            route_threshold=float(os.environ.get("VOICE_ROUTE_THRESHOLD", "0.32")),
            cache_threshold=float(os.environ.get("VOICE_CACHE_THRESHOLD", "0.55")),
        )
