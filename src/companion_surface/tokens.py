"""Per-device bearer tokens for the companion surface.

One token per device, each revocable on its own. The file on disk holds only
SHA-256 digests, so reading it does not yield a usable credential.

**Why plain SHA-256 and no salt or slow KDF.** Those defend low-entropy secrets
against guessing. A token here is 32 bytes from ``secrets`` (256 bits); there is
nothing to guess, and a slow hash would be paid on every request for no gain.

**A revocation made with the CLI takes effect on the next request.**
``DeviceStore`` re-reads the file whenever its inode, mtime or size changes, and
every write here replaces the file (a new inode), so ``companion_devices.py
revoke`` needs no restart of the surface. An edit made in place by hand that
keeps all three is NOT noticed until the surface restarts — use the CLI. A
missing or unreadable file means NO device is accepted: reads fail closed.

Writes refuse a file they cannot parse rather than starting again from empty,
because that would silently drop every record in it, the revoked history
included.

**Each device is paired for named personas, ``gwen`` by default.** The list is
stored with the device record. It is one of two conditions a persona must meet
to be reachable; the other (the persona holds no wallet tools) is checked by
the surface against the coordinator and cannot be granted here.

The plaintext token exists in exactly two places: the return value of
``create`` (printed once by the CLI) and the ``Authorization`` header of a
request. It is never written, never logged and never part of a ``repr``.
"""

from __future__ import annotations

import contextlib
import dataclasses
import fcntl
import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import tempfile
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

logger = logging.getLogger(__name__)

TOKEN_PREFIX = "ncs_"
#: Longest Authorization value worth hashing. A real token is 47 characters.
MAX_TOKEN_CHARS = 128

#: What a device may talk to when its record names nothing else.
DEFAULT_PERSONAS: tuple[str, ...] = ("gwen",)

_NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9 ._-]{0,63}")
#: A persona KEY, exactly as the card declares it. Compared byte for byte: the
#: coordinator resolves keys case-insensitively and by display name, and the
#: surface must not inherit that looseness.
_PERSONA_RE = re.compile(r"[A-Za-z0-9_]{1,64}")
_SHA256_RE = re.compile(r"[0-9a-f]{64}")
_STORE_VERSION = 1


class DeviceStoreError(Exception):
    """A device could not be created or revoked."""


@dataclass(frozen=True)
class Device:
    """One paired device. ``token_sha256`` is kept out of ``repr`` on purpose."""

    id: str
    name: str
    created_at: str
    revoked_at: str | None = None
    token_sha256: str = field(default="", repr=False)
    personas: tuple[str, ...] = DEFAULT_PERSONAS

    @property
    def active(self) -> bool:
        return self.revoked_at is None


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def validate_personas(personas: object) -> tuple[str, ...]:
    """A clean, de-duplicated tuple of persona keys, or ``DeviceStoreError``."""
    if not isinstance(personas, (list, tuple)):
        raise DeviceStoreError("personas must be a list of persona keys")
    out: list[str] = []
    for key in personas:
        if not isinstance(key, str) or not _PERSONA_RE.fullmatch(key):
            raise DeviceStoreError(
                f"{key!r} is not a persona key (letters, digits and '_', as the card spells it)"
            )
        if key not in out:
            out.append(key)
    return tuple(out)


def _now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


class DeviceStore:
    """Hashed device tokens in one JSON file, mode 0600."""

    def __init__(self, path: str | os.PathLike[str]):
        self.path = Path(path)
        self._stamp: tuple[int, int, int] | None = None
        self._devices: tuple[Device, ...] = ()

    # ---- reading ------------------------------------------------------------

    def _load(self) -> tuple[Device, ...]:
        """Devices on disk, cached until the file changes. Fails closed."""
        try:
            stat = self.path.stat()
        except OSError:
            self._stamp, self._devices = None, ()
            return self._devices
        stamp = (stat.st_ino, stat.st_mtime_ns, stat.st_size)
        if stamp == self._stamp:
            return self._devices
        if stat.st_uid != os.getuid() or stat.st_mode & 0o077:
            # mkdir(mode=0o700) does not tighten a directory that already exists,
            # so the file itself is what gets checked: ours, and nobody else's to
            # read or replace.
            logger.error(
                "[Surface] device file %s must be owned by this user with mode 0600 "
                "(found mode %o); refusing every token", self.path, stat.st_mode & 0o777,
            )
            self._stamp, self._devices = stamp, ()
            return self._devices
        try:
            devices = self._read()
        except (OSError, ValueError, KeyError, TypeError) as exc:
            # Unreadable means nobody gets in. Type only: the content may hold digests.
            logger.error(
                "[Surface] device file %s is unreadable (%s); refusing every token",
                self.path, type(exc).__name__,
            )
            devices = ()
        self._stamp, self._devices = stamp, devices
        return devices

    def _read(self) -> tuple[Device, ...]:
        """Parse the file as it is now. Raises on anything unreadable."""
        raw = json.loads(self.path.read_text(encoding="utf-8"))
        return tuple(self._parse(entry) for entry in raw["devices"])

    def _read_for_write(self) -> list[Device]:
        """The current records, for a read-modify-write. Never guesses.

        An absent file is an empty store. A file that is there but cannot be
        parsed is an error: writing over it would discard every record in it.
        """
        if not self.path.exists():
            return []
        try:
            return list(self._read())
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise DeviceStoreError(
                f"{self.path} exists but cannot be read ({type(exc).__name__}); "
                "refusing to overwrite it. Repair or move it aside first."
            ) from None

    @contextlib.contextmanager
    def _locked(self) -> Iterator[None]:
        """Serialise read-modify-write across processes (two CLI runs at once)."""
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        lock_path = self.path.with_name(self.path.name + ".lock")
        fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield
        finally:
            os.close(fd)  # closing the descriptor releases the lock

    @staticmethod
    def _parse(entry: dict) -> Device:
        digest = entry["token_sha256"]
        if not isinstance(digest, str) or not _SHA256_RE.fullmatch(digest):
            raise ValueError("token_sha256 is not a sha256 hex digest")
        revoked = entry.get("revoked_at")
        if revoked is not None and not isinstance(revoked, str):
            raise ValueError("revoked_at must be a string or null")
        try:
            # Absent means "paired before personas were recorded": the default.
            personas = validate_personas(entry.get("personas", list(DEFAULT_PERSONAS)))
        except DeviceStoreError as exc:
            raise ValueError(str(exc)) from None
        return Device(
            id=str(entry["id"]),
            name=str(entry["name"]),
            created_at=str(entry["created_at"]),
            revoked_at=revoked,
            token_sha256=digest,
            personas=personas,
        )

    def list(self) -> tuple[Device, ...]:
        return self._load()

    def verify(self, token: str | None) -> Device | None:
        """The active device ``token`` belongs to, or None.

        Every stored digest is compared with ``hmac.compare_digest`` and the
        loop never exits early, so the time taken does not depend on which
        device matched or on how much of a digest was right. A revoked
        device's digest is still compared, and still refused.
        """
        if not isinstance(token, str) or not token or len(token) > MAX_TOKEN_CHARS:
            return None
        if not token.isascii():
            return None
        presented = hash_token(token)
        match: Device | None = None
        for device in self._load():
            same = hmac.compare_digest(presented, device.token_sha256)
            if same and device.active:
                match = device
        return match

    # ---- writing ------------------------------------------------------------

    def create(
        self, name: str, personas: tuple[str, ...] | list[str] | None = None
    ) -> tuple[Device, str]:
        """Pair a device. Returns it and the plaintext token — shown once, never stored."""
        allowed = DEFAULT_PERSONAS if personas is None else validate_personas(personas)
        if not isinstance(name, str) or not _NAME_RE.fullmatch(name):
            raise DeviceStoreError(
                "device name must be 1-64 characters: letters, digits, space, '.', '_' or '-'"
            )
        with self._locked():
            devices = self._read_for_write()
            if any(d.active and d.name.lower() == name.lower() for d in devices):
                raise DeviceStoreError(
                    f"an active device named {name!r} already exists; revoke it first"
                )
            token = TOKEN_PREFIX + secrets.token_urlsafe(32)
            taken = {d.id for d in devices}
            device_id = secrets.token_hex(4)
            while device_id in taken:
                device_id = secrets.token_hex(4)
            device = Device(
                id=device_id,
                name=name,
                created_at=_now(),
                token_sha256=hash_token(token),
                personas=allowed,
            )
            self._write([*devices, device])
            return device, token

    def revoke(self, device_id: str) -> Device:
        """Revoke one device by id. The record is kept, so the history stays readable."""
        with self._locked():
            devices = self._read_for_write()
            for index, device in enumerate(devices):
                if device.id == device_id:
                    if not device.active:
                        raise DeviceStoreError(f"device {device_id} is already revoked")
                    revoked = dataclasses.replace(device, revoked_at=_now())
                    devices[index] = revoked
                    self._write(devices)
                    return revoked
            raise DeviceStoreError(f"no device with id {device_id}")

    def _write(self, devices: list[Device]) -> None:
        """Atomic replace, 0600, in a 0700 directory."""
        payload = {
            "version": _STORE_VERSION,
            "devices": [
                {
                    "id": d.id,
                    "name": d.name,
                    "created_at": d.created_at,
                    "revoked_at": d.revoked_at,
                    "token_sha256": d.token_sha256,
                    "personas": list(d.personas),
                }
                for d in devices
            ],
        }
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        fd, tmp = tempfile.mkstemp(dir=self.path.parent, prefix=".devices-", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(payload, handle, indent=2)
                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())
            os.chmod(tmp, 0o600)
            os.replace(tmp, self.path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
        self._stamp = None  # force a re-read in this process, whatever stat says
