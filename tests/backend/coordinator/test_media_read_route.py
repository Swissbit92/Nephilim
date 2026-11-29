"""GET /sessions/{id}/media/{media_id} — one stored image, by id, never by path.

TestClient WITHOUT the context manager, so lifespan never runs (house convention).
"""

from __future__ import annotations

import os

import pytest
import test_media_fixture_route
from fastapi.testclient import TestClient

from src.coordinator import startup
from src.coordinator.config import get_settings
from src.coordinator.server import app
from src.coordinator.services import media_storage
from src.coordinator.services.media_fixture import build_probe_png

client = TestClient(app)  # no context manager → lifespan skipped

# The media-enabled wiring (tmp media root, repos patched at the startup seam) is
# the fixture route's; reused rather than copied so the two cannot drift apart.
wired = test_media_fixture_route.wired

SESSION = "sess-media-read-1"
OTHER = "sess-media-read-2"


@pytest.fixture(autouse=True)
def _clean_settings_cache():
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def _store(session_id: str = SESSION) -> dict:
    """Store a probe PNG through the real fixture route and return its MediaItem."""
    response = client.post(f"/sessions/{session_id}/media/fixture")
    assert response.status_code == 200, response.text
    return response.json()["metadata"]["media"][0]


def test_serves_exactly_the_stored_bytes(wired):
    item = _store()
    response = client.get(f"/sessions/{SESSION}/media/{item['media_id']}")
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/png"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert "no-store" in response.headers["cache-control"]
    assert response.content == build_probe_png()
    assert len(response.content) == item["bytes"]


def test_the_id_in_the_chat_shaped_response_is_the_id_this_route_takes(wired):
    """A remote client builds the URL from fields it already receives."""
    item = _store()
    assert item["media_id"] in item["path"]
    assert client.get(f"/sessions/{SESSION}/media/{item['media_id']}").status_code == 200


def test_unknown_id_and_unknown_session_are_404(wired):
    item = _store()
    assert client.get(f"/sessions/{SESSION}/media/{'0' * 32}").status_code == 404
    assert client.get(f"/sessions/never-existed/media/{item['media_id']}").status_code == 404


def test_one_session_cannot_read_another_sessions_image(wired):
    item = _store(SESSION)
    _store(OTHER)
    assert client.get(f"/sessions/{OTHER}/media/{item['media_id']}").status_code == 404


@pytest.mark.parametrize(
    "media_id",
    [
        "fixture",
        "A" * 32,                     # uppercase: APFS would collapse it onto a real name
        "a" * 31,
        "a" * 33,
        "g" * 32,
        "a" * 32 + ".png",
        "%2e%2e",
        "..%2f..%2f..%2fchats.db",
        "a" * 32 + "%0a",
        "%2e%2e%2f" + "a" * 32,
    ],
)
def test_anything_that_is_not_a_media_id_is_404(wired, media_id):
    _store()
    response = client.get(f"/sessions/{SESSION}/media/{media_id}")
    assert response.status_code == 404
    assert response.headers["content-type"].startswith("application/json")


def test_the_uppercase_spelling_of_a_real_id_is_404(wired):
    """APFS is case-insensitive: without the id check this resolves to the real file
    and serves it under a second name. (On a case-sensitive filesystem it is simply
    not found, so this passes there for a different reason.)"""
    item = _store()
    assert item["media_id"] != item["media_id"].upper()
    assert client.get(f"/sessions/{SESSION}/media/{item['media_id'].upper()}").status_code == 404
    assert client.get(f"/sessions/{SESSION}/media/{item['media_id']}").status_code == 200


def test_traversal_in_the_path_never_serves_a_file(wired, tmp_path):
    secret = tmp_path / "secret.png"
    secret.write_bytes(build_probe_png())
    _store()
    for path in (
        f"/sessions/{SESSION}/media/../../../secret.png",
        f"/sessions/{SESSION}/media/..%2f..%2f..%2fsecret.png",
        f"/sessions/../media/{'a' * 32}",
    ):
        response = client.get(path)
        assert response.status_code in (404, 405), path
        assert not response.content.startswith(b"\x89PNG"), path


def test_a_symlink_at_a_legal_name_is_not_followed_out(wired, tmp_path):
    """The regex cannot see a symlink; the containment check must."""
    item = _store()
    outside = tmp_path / "outside.png"
    outside.write_bytes(build_probe_png())
    media_dir = startup.get_media_repo().get_media_dir(SESSION)
    img_dir = media_storage.session_dir(media_dir, "img")
    planted = "f" * 32
    os.symlink(outside, img_dir / f"{planted}.png")

    assert client.get(f"/sessions/{SESSION}/media/{planted}").status_code == 404
    # ...and the real file beside it is still served.
    assert client.get(f"/sessions/{SESSION}/media/{item['media_id']}").status_code == 200


def test_a_directory_at_a_legal_name_is_404(wired):
    _store()
    media_dir = startup.get_media_repo().get_media_dir(SESSION)
    img_dir = media_storage.session_dir(media_dir, "img")
    (img_dir / f"{'e' * 32}.png").mkdir()
    assert client.get(f"/sessions/{SESSION}/media/{'e' * 32}").status_code == 404


def test_route_does_not_exist_while_media_is_disabled(wired, monkeypatch):
    item = _store()
    monkeypatch.setenv("MEDIA_ENABLED", "false")
    get_settings.cache_clear()
    assert client.get(f"/sessions/{SESSION}/media/{item['media_id']}").status_code == 404


def test_reading_never_allocates_a_media_directory(wired):
    """A GET for a session with no media must not create one as a side effect."""
    assert client.get(f"/sessions/fresh-session/media/{'a' * 32}").status_code == 404
    assert startup.get_media_repo().get_media_dir("fresh-session") is None
    assert not (wired["root"] / "sessions").exists()


def test_fixture_post_route_still_wins_its_own_path(wired):
    """`/media/fixture` is POST; the new GET route must not shadow or break it."""
    assert client.post(f"/sessions/{SESSION}/media/fixture").status_code == 200
    assert client.get(f"/sessions/{SESSION}/media/fixture").status_code == 404
