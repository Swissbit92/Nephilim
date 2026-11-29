"""Fixtures for the companion surface.

Everything here runs against a device file under ``tmp_path`` and a fake
coordinator (``httpx.MockTransport``). No test in this directory opens a
socket, reads a ``.env`` or touches the real device file.
"""

from __future__ import annotations

import json
import re

import httpx
import pytest
from starlette.testclient import TestClient
from surface_cases import EEVA_JOB, EEVA_SID, JOB, SID

from src.companion_surface.app import create_app
from src.companion_surface.config import SurfaceConfig
from src.companion_surface.tokens import DeviceStore

LOOPBACK_PEER = ("127.0.0.1", 50000)
BASE_URL = "http://127.0.0.1:8100"
#: Not :8000. tests/conftest.py refuses any httpx request addressed to the live
#: backend, mocked transport or not — which is the right default, so the fake
#: coordinator lives on a port nothing listens on.
FAKE_UPSTREAM = "http://127.0.0.1:18000"


#: What the fake coordinator's tool registry grants. Mirrors the shipped cards
#: closely enough for the surface's purposes: one wallet-capable persona.
TOOLSETS = {
    "gwen": ["image", "web"],
    "gwen_dev": ["image", "web"],
    "nephilim_eeva": ["image", "wallet", "web"],
    "nephilim_nyx": [],
}

_TOOLKIT = re.compile(r"/personas/([^/]+)/toolkit")
_META = re.compile(r"/sessions/([^/]+)/meta")
_JOB = re.compile(r"/notifications/jobs/([^/]+)")


class FakeCoordinator:
    """Stands in for the coordinator and records every request that reaches it.

    The three lookups the surface makes to decide a request (a persona's
    toolkit, a session's meta, an image job) are answered from the state below.
    Everything else goes to ``responder`` when a test sets one.
    """

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.responder = None
        self.toolsets = {k: list(v) for k, v in TOOLSETS.items()}
        self.sessions = {SID: "gwen", EEVA_SID: "nephilim_eeva", "x1": "gwen"}
        self.jobs = {JOB: SID, EEVA_JOB: EEVA_SID}
        #: Personas wallet-capable through a source the toolsets do not show.
        self.wallet_elsewhere: set[str] = set()
        self.legacy_toolkit = False

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = request.url.path
        if request.method == "GET":
            found = _TOOLKIT.fullmatch(path)
            if found:
                # Case-insensitive, like the coordinator's own card lookup.
                key = next((k for k in self.toolsets if k.lower() == found.group(1).lower()), None)
                if key is None:
                    return httpx.Response(404, json={"detail": "Unknown persona"})
                toolkit = {
                    "persona_key": key, "nsfw": False, "toolsets": sorted(self.toolsets[key]),
                    "tools": {ts: [] for ts in self.toolsets[key]}, "display_name": key,
                    # Wallet in the toolsets, or granted some other way (mcp_access
                    # on the real coordinator) that the toolsets do not show.
                    "wallet_capable": "wallet" in self.toolsets[key] or key in self.wallet_elsewhere,
                }
                if self.legacy_toolkit:
                    del toolkit["wallet_capable"]  # a coordinator from before the field
                return httpx.Response(200, json=toolkit)
            found = _META.fullmatch(path)
            if found:
                persona = self.sessions.get(found.group(1))
                if persona is None:
                    return httpx.Response(404, json={"detail": "Session not found."})
                return httpx.Response(200, json={
                    "session_id": found.group(1), "persona_key": persona, "display_name": persona,
                })
            found = _JOB.fullmatch(path)
            if found:
                session_id = self.jobs.get(found.group(1))
                if session_id is None:
                    return httpx.Response(404, json={"detail": "Job not found."})
                return httpx.Response(200, json={
                    "job_id": found.group(1), "session_id": session_id, "status": "succeeded",
                })
        if self.responder is not None:
            return self.responder(request)
        if request.method == "GET" and path == "/personas":
            return httpx.Response(200, json=[
                {"key": key, "display_name": key, "mcp_access": []} for key in self.toolsets
            ])
        if request.method == "GET" and path == "/sessions":
            return httpx.Response(200, json=[
                {"id": sid, "persona_key": persona, "title": "t", "message_count": 1}
                for sid, persona in self.sessions.items()
            ])
        return httpx.Response(200, json={"ok": True, "path": request.url.raw_path.decode()})

    @property
    def paths(self) -> list[str]:
        return [r.url.raw_path.decode() for r in self.requests]

    def calls(self, method: str, path: str) -> list[httpx.Request]:
        """Requests for exactly this method and path (query ignored)."""
        return [r for r in self.requests if r.method == method and r.url.path == path]

    def body_of(self, method: str, path: str) -> dict:
        """The JSON body of the single request the surface forwarded here."""
        (request,) = self.calls(method, path)
        return json.loads(request.read())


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

    def _make(*, peer=LOOPBACK_PEER, clock=None, **config_overrides) -> TestClient:
        config_overrides.setdefault("upstream", FAKE_UPSTREAM)
        config = SurfaceConfig(token_file=tmp_path / "devices.json", **config_overrides)
        extra = {"clock": clock} if clock is not None else {}
        app = create_app(config, store=store, transport=httpx.MockTransport(upstream), **extra)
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
