"""Configuration for the companion surface, from the process environment only.

No dotenv is loaded here, on purpose: the surface must not read the
coordinator's ``.env`` (wallet keys, bot tokens). Its four settings come from
the launchd plist or the shell.
"""

from __future__ import annotations

import ipaddress
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

DEFAULT_PORT = 8100
DEFAULT_UPSTREAM = "http://127.0.0.1:8000"
DEFAULT_TOKEN_FILE = (
    Path(__file__).resolve().parents[2] / "data" / "companion_surface" / "devices.json"
)
DEFAULT_MAX_BODY_BYTES = 1024 * 1024
DEFAULT_MAX_RESPONSE_BYTES = 32 * 1024 * 1024
DEFAULT_UPSTREAM_TIMEOUT = 300.0
#: Per device. Generous for one person typing; a loop is what it stops.
DEFAULT_REQUESTS_PER_MINUTE = 120
#: Per device. One generation holds the whole machine for about five and a
#: half minutes, so ten an hour is already the physical ceiling.
DEFAULT_IMAGE_JOBS_PER_HOUR = 6
#: Per device. Chat turns are serialised by the model anyway; this stops one
#: device from parking many slow requests on the surface.
DEFAULT_MAX_IN_FLIGHT = 4
#: How long the surface trusts what the coordinator said about a persona's tools.
DEFAULT_PERSONA_CACHE_SECONDS = 30.0

#: An origin is scheme://host[:port] and nothing else. ``tauri://localhost`` is
#: what a Tauri webview sends on macOS.
_ORIGIN_RE = re.compile(r"[a-z][a-z0-9+.-]*://[A-Za-z0-9.-]+(?::\d{1,5})?")


class SurfaceConfigError(ValueError):
    """The environment asks for something the surface refuses to do."""


def is_loopback(host: str) -> bool:
    """True for ``localhost`` and any loopback IP literal."""
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


@dataclass(frozen=True)
class SurfaceConfig:
    upstream: str = DEFAULT_UPSTREAM
    token_file: Path = DEFAULT_TOKEN_FILE
    cors_origins: tuple[str, ...] = ()
    max_body_bytes: int = DEFAULT_MAX_BODY_BYTES
    max_response_bytes: int = DEFAULT_MAX_RESPONSE_BYTES
    upstream_timeout: float = DEFAULT_UPSTREAM_TIMEOUT
    port: int = DEFAULT_PORT
    requests_per_minute: int = DEFAULT_REQUESTS_PER_MINUTE
    image_jobs_per_hour: int = DEFAULT_IMAGE_JOBS_PER_HOUR
    max_in_flight: int = DEFAULT_MAX_IN_FLIGHT
    persona_cache_seconds: float = DEFAULT_PERSONA_CACHE_SECONDS

    def __post_init__(self) -> None:
        parts = urlsplit(self.upstream)
        if parts.scheme != "http" or not parts.hostname or not is_loopback(parts.hostname):
            raise SurfaceConfigError(
                "COMPANION_SURFACE_UPSTREAM must be an http:// loopback address; "
                "the surface only fronts the coordinator on this machine"
            )
        if parts.path not in ("", "/") or parts.query or parts.fragment:
            raise SurfaceConfigError("COMPANION_SURFACE_UPSTREAM must not carry a path")
        for origin in self.cors_origins:
            if origin in ("*", "null") or not _ORIGIN_RE.fullmatch(origin):
                raise SurfaceConfigError(
                    f"COMPANION_SURFACE_CORS_ORIGINS entry {origin!r} is not an exact "
                    "origin (scheme://host[:port]); wildcards and 'null' are refused"
                )
        if not 1 <= self.port <= 65535:
            raise SurfaceConfigError("COMPANION_SURFACE_PORT is out of range")
        for name in ("requests_per_minute", "image_jobs_per_hour", "max_in_flight"):
            if getattr(self, name) < 1:
                # Zero would read as "unlimited" to some and "blocked" to others.
                raise SurfaceConfigError(f"{name} must be at least 1; a limit cannot be switched off")

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> SurfaceConfig:
        env = os.environ if environ is None else environ
        origins = tuple(
            o.strip() for o in env.get("COMPANION_SURFACE_CORS_ORIGINS", "").split(",") if o.strip()
        )
        token_file = env.get("COMPANION_SURFACE_TOKEN_FILE", "").strip()
        def integer(name: str, default: int) -> int:
            try:
                return int(env.get(name, "") or default)
            except ValueError as exc:
                raise SurfaceConfigError(f"{name} must be an integer") from exc

        port = integer("COMPANION_SURFACE_PORT", DEFAULT_PORT)
        return cls(
            upstream=(env.get("COMPANION_SURFACE_UPSTREAM", "").strip() or DEFAULT_UPSTREAM).rstrip("/"),
            token_file=Path(token_file).expanduser() if token_file else DEFAULT_TOKEN_FILE,
            cors_origins=origins,
            port=port,
            requests_per_minute=integer(
                "COMPANION_SURFACE_REQUESTS_PER_MINUTE", DEFAULT_REQUESTS_PER_MINUTE
            ),
            image_jobs_per_hour=integer(
                "COMPANION_SURFACE_IMAGE_JOBS_PER_HOUR", DEFAULT_IMAGE_JOBS_PER_HOUR
            ),
        )
