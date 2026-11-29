"""Pair, list and revoke companion devices.

    scripts/companion_devices.py create "macbook-pro"
    scripts/companion_devices.py list
    scripts/companion_devices.py revoke <id>

``create`` prints the token once. Only its SHA-256 is written to disk, so a
lost token cannot be recovered — revoke the device and create it again.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence

from .config import SurfaceConfig
from .tokens import DeviceStore, DeviceStoreError


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="companion_devices.py", description="Per-device tokens for the companion surface."
    )
    parser.add_argument(
        "--store",
        help="device file (default: COMPANION_SURFACE_TOKEN_FILE, else data/companion_surface/devices.json)",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    create = sub.add_parser("create", help="pair a device and print its token once")
    create.add_argument("name", help='a label for the device, e.g. "macbook-pro"')
    sub.add_parser("list", help="list devices (never prints a token or its hash)")
    revoke = sub.add_parser("revoke", help="revoke one device by id")
    revoke.add_argument("id", help="device id, from `list`")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    store = DeviceStore(args.store or SurfaceConfig.from_env().token_file)

    try:
        if args.command == "create":
            device, token = store.create(args.name)
            print(f"Paired {device.name!r} (id {device.id}).")
            print("Token — shown once, store it in the device's Keychain now:")
            print()
            print(f"  {token}")
            print()
            print(f"Revoke with: companion_devices.py revoke {device.id}")
            return 0

        if args.command == "list":
            devices = store.list()
            if not devices:
                print("No devices paired.")
                return 0
            print(f"{'ID':<10}{'STATUS':<10}{'CREATED':<22}{'REVOKED':<22}NAME")
            for d in devices:
                status = "active" if d.active else "revoked"
                print(f"{d.id:<10}{status:<10}{d.created_at:<22}{d.revoked_at or '-':<22}{d.name}")
            return 0

        if args.command == "revoke":
            device = store.revoke(args.id)
            print(f"Revoked {device.name!r} (id {device.id}). Effective on its next request.")
            return 0
    except DeviceStoreError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 2  # unreachable: argparse requires a known command
