"""Device tokens: hashed at rest, constant-time compared, revocable, never printed twice."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import stat
import threading

import pytest

from src.companion_surface import cli, tokens
from src.companion_surface.tokens import DeviceStore, DeviceStoreError


def test_create_returns_a_token_that_verifies(store):
    device, token = store.create("macbook-pro")
    assert token.startswith(tokens.TOKEN_PREFIX)
    assert len(token) >= 43
    found = store.verify(token)
    assert found is not None and found.id == device.id and found.name == "macbook-pro"


def test_only_the_hash_is_on_disk(store):
    _, token = store.create("macbook-pro")
    raw = store.path.read_text()
    assert token not in raw
    assert token.removeprefix(tokens.TOKEN_PREFIX) not in raw
    entry = json.loads(raw)["devices"][0]
    assert entry["token_sha256"] == hashlib.sha256(token.encode()).hexdigest()
    assert set(entry) == {"id", "name", "created_at", "revoked_at", "token_sha256", "personas"}


def test_file_is_owner_only(store):
    store.create("macbook-pro")
    assert stat.S_IMODE(os.stat(store.path).st_mode) == 0o600


@pytest.mark.parametrize("mode", [0o644, 0o640, 0o604, 0o666])
def test_a_device_file_others_can_read_is_refused(store, mode, caplog):
    """mkdir(mode=0o700) does not tighten an existing directory, so the file is checked."""
    _, token = store.create("laptop")
    assert store.verify(token) is not None
    os.chmod(store.path, mode)
    assert DeviceStore(store.path).verify(token) is None
    assert "mode 0600" in caplog.text
    os.chmod(store.path, 0o600)
    assert DeviceStore(store.path).verify(token) is not None


# ---- personas ----------------------------------------------------------------------


def test_a_device_is_paired_for_gwen_unless_told_otherwise(store):
    device, token = store.create("laptop")
    assert device.personas == ("gwen",) == tokens.DEFAULT_PERSONAS
    assert store.verify(token).personas == ("gwen",)
    assert json.loads(store.path.read_text())["devices"][0]["personas"] == ["gwen"]


def test_personas_are_stored_with_the_device_and_survive_revocation(store):
    device, token = store.create("laptop", ["gwen", "gwen_dev", "gwen"])
    assert device.personas == ("gwen", "gwen_dev")
    assert DeviceStore(store.path).verify(token).personas == ("gwen", "gwen_dev")
    assert store.revoke(device.id).personas == ("gwen", "gwen_dev")


def test_a_record_written_before_personas_existed_means_gwen_only(store):
    _, token = store.create("laptop", ["gwen", "gwen_dev"])
    payload = json.loads(store.path.read_text())
    del payload["devices"][0]["personas"]
    store.path.write_text(json.dumps(payload))
    assert DeviceStore(store.path).verify(token).personas == ("gwen",)


@pytest.mark.parametrize("bad", [["gwen", "Gwen Stacy"], ["../x"], [""], ["a" * 65], [7], "gwen"])
def test_malformed_persona_lists_are_refused(store, bad):
    with pytest.raises(DeviceStoreError):
        store.create("laptop", bad)


@pytest.mark.parametrize("bad", ["gwen", [1], ["has space"], {"gwen": True}])
def test_a_hand_edited_persona_list_fails_closed(store, bad):
    _, token = store.create("laptop")
    payload = json.loads(store.path.read_text())
    payload["devices"][0]["personas"] = bad
    store.path.write_text(json.dumps(payload))
    assert DeviceStore(store.path).verify(token) is None


def test_an_empty_persona_list_reaches_no_persona(store):
    device, _ = store.create("laptop", [])
    assert device.personas == ()


def test_tokens_are_unique_per_device(store):
    _, a = store.create("laptop")
    _, b = store.create("phone")
    assert a != b
    assert store.verify(a).name == "laptop"
    assert store.verify(b).name == "phone"


@pytest.mark.parametrize(
    "bad",
    [None, "", "ncs_", "ncs_wrong", "x" * 200, "ncs_" + "é" * 20, 123, b"ncs_bytes"],
)
def test_unknown_and_malformed_tokens_are_refused(store, bad):
    store.create("laptop")
    assert store.verify(bad) is None


def test_a_near_miss_is_refused(store):
    _, token = store.create("laptop")
    assert store.verify(token[:-1]) is None
    assert store.verify(token + "a") is None
    assert store.verify(token.upper()) is None
    assert store.verify(" " + token) is None


def test_the_hash_itself_is_not_a_credential(store):
    _, token = store.create("laptop")
    assert store.verify(hashlib.sha256(token.encode()).hexdigest()) is None


def test_revoked_token_is_refused_and_others_survive(store):
    laptop, laptop_token = store.create("laptop")
    _, phone_token = store.create("phone")
    store.revoke(laptop.id)
    assert store.verify(laptop_token) is None
    assert store.verify(phone_token) is not None
    listed = {d.name: d for d in store.list()}
    assert listed["laptop"].revoked_at is not None and not listed["laptop"].active
    assert listed["phone"].active


def test_revocation_is_seen_by_a_running_reader(store):
    """The surface holds one DeviceStore; the CLI writes through another."""
    device, token = store.create("laptop")
    reader = DeviceStore(store.path)
    assert reader.verify(token) is not None
    DeviceStore(store.path).revoke(device.id)
    assert reader.verify(token) is None


def test_revoke_errors(store):
    device, _ = store.create("laptop")
    with pytest.raises(DeviceStoreError, match="no device"):
        store.revoke("deadbeef")
    store.revoke(device.id)
    with pytest.raises(DeviceStoreError, match="already revoked"):
        store.revoke(device.id)


def test_a_revoked_name_can_be_paired_again_with_a_new_token(store):
    device, old = store.create("laptop")
    with pytest.raises(DeviceStoreError, match="already exists"):
        store.create("Laptop")
    store.revoke(device.id)
    _, new = store.create("laptop")
    assert new != old
    assert store.verify(old) is None
    assert store.verify(new) is not None


@pytest.mark.parametrize("name", ["", " lead", "a" * 65, "semi;colon", "new\nline", "../x"])
def test_bad_device_names_are_refused(store, name):
    with pytest.raises(DeviceStoreError):
        store.create(name)


def test_missing_file_accepts_nobody(tmp_path):
    assert DeviceStore(tmp_path / "absent.json").verify("ncs_anything") is None
    assert DeviceStore(tmp_path / "absent.json").list() == ()


@pytest.mark.parametrize(
    "content",
    [
        "not json",
        "{}",
        '{"devices": "nope"}',
        '{"devices": [{"id": "a", "name": "b", "created_at": "c", "token_sha256": "short"}]}',
        '{"devices": [{"id": "a", "name": "b", "created_at": "c"}]}',
    ],
)
def test_corrupt_file_fails_closed(store, content):
    _, token = store.create("laptop")
    assert store.verify(token) is not None
    store.path.write_text(content)
    assert DeviceStore(store.path).verify(token) is None
    assert store.verify(token) is None


def test_a_replaced_file_is_noticed_even_with_the_same_size_and_mtime(store):
    """The cache key includes the inode, and every write here replaces the file."""
    device, token = store.create("laptop")
    reader = DeviceStore(store.path)
    assert reader.verify(token) is not None
    before = os.stat(store.path)

    payload = json.loads(store.path.read_text())
    payload["devices"][0]["token_sha256"] = "0" * 64  # same length: same file size
    replacement = store.path.with_name("replacement.json")
    replacement.write_text(json.dumps(payload, indent=2) + "\n")
    os.replace(replacement, store.path)
    os.utime(store.path, ns=(before.st_atime_ns, before.st_mtime_ns))

    after = os.stat(store.path)
    assert (after.st_size, after.st_mtime_ns) == (before.st_size, before.st_mtime_ns)
    assert after.st_ino != before.st_ino
    assert reader.verify(token) is None


@pytest.mark.parametrize("content", ["not json", "{}", '{"devices": [{"id": "a"}]}'])
def test_writes_refuse_to_overwrite_a_file_they_cannot_read(store, content):
    """Starting again from empty would drop every record, revoked history included."""
    device, _ = store.create("laptop")
    store.path.write_text(content)
    with pytest.raises(DeviceStoreError, match="refusing to overwrite"):
        DeviceStore(store.path).create("phone")
    with pytest.raises(DeviceStoreError, match="refusing to overwrite"):
        DeviceStore(store.path).revoke(device.id)
    assert store.path.read_text() == content  # untouched


def test_a_second_writer_waits_for_the_first(store):
    """Read-modify-write is serialised across DeviceStore instances (two CLI runs)."""
    first, second = DeviceStore(store.path), DeviceStore(store.path)
    done = threading.Event()

    def pair_phone():
        second.create("phone")
        done.set()

    with first._locked():
        worker = threading.Thread(target=pair_phone, daemon=True)
        worker.start()
        assert not done.wait(0.3), "the second writer did not wait for the lock"
        assert not store.path.exists()
    assert done.wait(5), "the second writer never ran after the lock was released"
    worker.join(5)
    first.create("laptop")
    assert {d.name for d in DeviceStore(store.path).list()} == {"laptop", "phone"}


def test_every_digest_is_compared_in_constant_time(store, monkeypatch):
    """No early exit and no ``==``: each stored digest goes through compare_digest."""
    tokens_made = [store.create(f"device-{i}")[1] for i in range(4)]
    store.revoke(store.list()[0].id)

    calls: list[tuple[str, str]] = []
    real = hmac.compare_digest

    def spy(a, b):
        calls.append((a, b))
        return real(a, b)

    monkeypatch.setattr(tokens.hmac, "compare_digest", spy)

    # The match is the SECOND device; the loop must still visit all four.
    assert store.verify(tokens_made[1]) is not None
    assert len(calls) == 4
    calls.clear()
    assert store.verify("ncs_no-such-token") is None
    assert len(calls) == 4
    calls.clear()
    # Revoked: still compared, still refused.
    assert store.verify(tokens_made[0]) is None
    assert len(calls) == 4


def test_repr_never_shows_the_digest(store):
    device, token = store.create("laptop")
    text = repr(device) + repr(store.list())
    assert device.token_sha256 not in text
    assert token not in text


def test_nothing_is_logged_about_a_token(store, caplog):
    caplog.set_level("DEBUG")
    device, token = store.create("laptop")
    store.verify(token)
    store.verify("ncs_wrong")
    store.revoke(device.id)
    store.path.write_text("garbage")
    store.verify(token)
    assert token not in caplog.text
    assert device.token_sha256 not in caplog.text
    assert "unreadable" in caplog.text  # the corrupt file IS reported


# ---- CLI ---------------------------------------------------------------------


def test_cli_create_list_revoke(tmp_path, capsys):
    path = tmp_path / "devices.json"
    assert cli.main(["--store", str(path), "create", "macbook-pro"]) == 0
    out = capsys.readouterr().out
    token = next(line.strip() for line in out.splitlines() if line.strip().startswith("ncs_"))
    store = DeviceStore(path)
    device = store.verify(token)
    assert device is not None

    assert device.personas == ("gwen",)
    assert "for: gwen." in out

    assert cli.main(["--store", str(path), "list"]) == 0
    listing = capsys.readouterr().out
    assert "macbook-pro" in listing and device.id in listing and "active" in listing
    assert "PERSONAS" in listing and "gwen" in listing
    assert token not in listing
    assert device.token_sha256 not in listing

    assert cli.main(["--store", str(path), "revoke", device.id]) == 0
    assert "Revoked" in capsys.readouterr().out
    assert DeviceStore(path).verify(token) is None
    cli.main(["--store", str(path), "list"])
    assert "revoked" in capsys.readouterr().out


def test_cli_pairs_for_named_personas(tmp_path, capsys):
    path = tmp_path / "devices.json"
    assert cli.main(["--store", str(path), "create", "ipad", "--personas", "gwen, gwen_dev"]) == 0
    assert "for: gwen, gwen_dev." in capsys.readouterr().out
    assert DeviceStore(path).list()[0].personas == ("gwen", "gwen_dev")
    assert cli.main(["--store", str(path), "create", "bad", "--personas", "Gwen Stacy"]) == 1
    assert "not a persona key" in capsys.readouterr().err


def test_cli_errors_exit_nonzero(tmp_path, capsys):
    path = tmp_path / "devices.json"
    assert cli.main(["--store", str(path), "revoke", "deadbeef"]) == 1
    assert "no device" in capsys.readouterr().err
    assert cli.main(["--store", str(path), "create", "bad;name"]) == 1
    assert cli.main(["--store", str(path), "list"]) == 0
    assert "No devices" in capsys.readouterr().out


def test_cli_uses_the_env_path_and_never_the_default(tmp_path, capsys, monkeypatch):
    path = tmp_path / "from-env.json"
    monkeypatch.setenv("COMPANION_SURFACE_TOKEN_FILE", str(path))
    assert cli.main(["create", "laptop"]) == 0
    capsys.readouterr()
    assert path.exists()
