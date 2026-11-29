"""Fixtures for the companion surface.

Everything here runs against a device file under ``tmp_path`` and a fake
coordinator (``httpx.MockTransport``). No test in this directory opens a
socket, reads a ``.env`` or touches the real device file.
"""

from __future__ import annotations

import httpx
import pytest
from starlette.testclient import TestClient

from src.companion_surface.app import create_app
from src.companion_surface.config import SurfaceConfig
from src.companion_surface.tokens import DeviceStore

LOOPBACK_PEER = ("127.0.0.1", 50000)
BASE_URL = "http://127.0.0.1:8100"
#: Not :8000. tests/conftest.py refuses any httpx request addressed to the live
#: backend, mocked transport or not — which is the right default, so the fake
#: coordinator lives on a port nothing listens on.
FAKE_UPSTREAM = "http://127.0.0.1:18000"


class FakeCoordinator:
    """Stands in for the coordinator and records every request that reaches it."""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.responder = None

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.responder is not None:
            return self.responder(request)
        return httpx.Response(200, json={"ok": True, "path": request.url.raw_path.decode()})

    @property
    def paths(self) -> list[str]:
        return [r.url.raw_path.decode() for r in self.requests]


@pytest.fixture
def store(tmp_path) -> DeviceStore:
    return DeviceStore(tmp_path / "devices.json")


@pytest.fixture
def token(store) -> str:
    _, plaintext = store.create("test-laptop")
    return plaintext


@pytest.fixture
def upstream() -> FakeCoordinator:
    return FakeCoordinator()


@pytest.fixture
def make_client(store, upstream, tmp_path):
    """Build a TestClient for the surface; closes every client it made."""
    opened: list[TestClient] = []

    def _make(*, peer=LOOPBACK_PEER, **config_overrides) -> TestClient:
        config_overrides.setdefault("upstream", FAKE_UPSTREAM)
        config = SurfaceConfig(token_file=tmp_path / "devices.json", **config_overrides)
        app = create_app(config, store=store, transport=httpx.MockTransport(upstream))
        client = TestClient(app, base_url=BASE_URL, client=peer, follow_redirects=False)
        client.__enter__()
        opened.append(client)
        return client

    yield _make
    for client in opened:
        client.__exit__(None, None, None)


@pytest.fixture
def client(make_client) -> TestClient:
    return make_client()


@pytest.fixture
def auth(token) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}
