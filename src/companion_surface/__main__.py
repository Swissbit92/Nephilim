"""Run the companion surface: ``python -m src.companion_surface``.

The bind address is not configurable. The surface listens on loopback and is
reached from other machines only through Tailscale Serve, which is a separate,
owner-approved step (docs/setup/COMPANION_SURFACE.md).
"""

from __future__ import annotations

import logging

import uvicorn

from .app import create_app
from .config import SurfaceConfig

BIND_HOST = "127.0.0.1"


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    # httpx logs every upstream URL at INFO, query string included.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    config = SurfaceConfig.from_env()
    uvicorn.run(
        create_app(config),
        host=BIND_HOST,
        port=config.port,
        # The app writes its own line per request (device id, never a header).
        access_log=False,
        proxy_headers=False,
        # Beyond this many open connections uvicorn answers 503 itself.
        limit_concurrency=32,
        server_header=False,
    )


if __name__ == "__main__":
    main()
