"""Companion surface — the only part of nephilim meant to be reached from another machine.

A small authenticated reverse proxy that sits in front of the coordinator and
forwards a fixed allowlist of routes. It is a SEPARATE PROCESS on its own
loopback port, deliberately:

* Tailscale Serve connects to its backend from loopback, so the coordinator
  cannot tell a remote caller from the local React UI or the Telegram gateway
  by source address. "Remote" therefore has to be a property of WHICH LISTENER
  was reached, not of anything a request carries.
* The unit Tailscale Serve publishes is a port. Publishing this port publishes
  this allowlist and nothing else; the coordinator's own port (wallet routes,
  /docs, AUTH_REQUIRED=false) is never published.
* Local callers keep using 127.0.0.1:8000 unchanged, with no token.

This package imports NOTHING from ``coordinator`` — it must never load the
coordinator's settings, its ``.env`` or its databases. A test asserts it.
"""

__version__ = "1"
