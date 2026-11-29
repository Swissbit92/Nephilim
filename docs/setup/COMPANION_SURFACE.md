---
title: Companion surface — operator guide
status: active
created: 2026-11-29
last_reviewed_on: 2026-11-29
review_in: 6 months
applies_to: nephilim
threat_level: High
ai_summary: "Open before running, pairing a device with, or publishing the companion surface (the authenticated proxy a remote desktop client uses to reach the coordinator). Holds the run and pairing commands, which personas a device can reach and why the wallet persona is excluded, the per-device limits, the exact Tailscale Serve command, the tailnet policy suggestion, laptop hardening and the known limits. Publishing is a separate step the owner approves."
---

# Companion surface — operator guide

The companion surface is stage 1 of **Project Soul Vessel**, the programme that gives Gwen a
desktop presence. It lets a client on another machine (the desktop companion on the laptop) talk
to Gwen, whose brain stays on the Mac Mini. It is a small authenticated proxy in front of the
coordinator. Code: [`src/companion_surface/`](../../src/companion_surface/).

**Status: built, not published.** Nothing in this repo starts it, and no Tailscale configuration
was changed. Publishing is [a separate step](#publishing-separate-owner-approved) that the owner
runs by hand.

## Why it is a separate process

The coordinator on `127.0.0.1:8000` is built to run on loopback, where `AUTH_REQUIRED=false` is the
normal single-user setting. It serves the wallet routes (`POST /wallet/confirm/{proposal_id}`,
`POST /wallet/strategy/approve`), `/docs` and `/openapi.json`. That is acceptable only while
nothing off the machine can reach it.

- Tailscale Serve connects to its backend **from loopback**. The coordinator therefore cannot tell
  a remote caller from the local React UI or the Telegram gateway by source address, and a rule
  like "loopback callers need no token" inside the coordinator would exempt every remote caller too.
- Tailscale Serve publishes **a port**. The surface has its own port, so publishing it publishes
  its allowlist and nothing else. Port 8000 and port 3001 are never published.
- `scripts/serve_frontend.py` was the other candidate. It serves the local UI without a token,
  proxies `/api` and `/docs`, and is a single-threaded stdlib server. Adding authenticated remote
  access to it would put both audiences on one port.

Local callers are unchanged: the React UI and the Telegram gateway keep using port 8000 with no
token.

## What a paired device can reach

Default deny. A request is forwarded only when its method and raw path match one rule in
[`allowlist.py`](../../src/companion_surface/allowlist.py), **and** the persona it touches is one
the device may reach (next section).

| Area | Routes |
|---|---|
| Personas | `GET /personas`, `GET /personas/{key}/toolkit`, `POST /persona/summary` |
| Chat and greet | `POST /persona/chat`, `POST /persona/greet` |
| Sessions | `GET`/`POST /sessions`; `GET`/`PUT`/`DELETE /sessions/{id}`; `POST`/`DELETE /sessions/{id}/messages`; `POST /sessions/{id}/chat`, `greet`, `regenerate`, `continue`, `undo`, `narrate`, `impersonate`; `GET /sessions/{id}/meta`; `GET`/`PUT`/`DELETE /sessions/{id}/note` |
| Emotional state | `GET /sessions/{id}/emotional-state` |
| Media | `GET /sessions/{id}/media/{media_id}` |
| Notifications | `POST /notifications/claim`, `POST /notifications/{job_id}/nack`, `GET /notifications/jobs/{job_id}` |
| The surface itself | `GET /companion/whoami` (which device this token belongs to) |

Refused, with a valid token as well as without one:

- everything under `/wallet` (trade confirmation, strategy approval, wallet create and delete)
- `/docs`, `/redoc`, `/openapi.json`
- `/auth`, `/nephilim`, `/health`, `/ready`
- `/sessions/import`, `/sessions/{id}/export`, `/sessions/{id}/media/fixture`,
  `/sessions/{id}/image/generate`
- any other path, and any path that is percent-encoded, dotted or has an empty segment

A refused path answers `404` and the coordinator is not contacted. A request without a valid token
answers `401` for every method and path, so the surface cannot be used to find out which routes
exist. A connection that does not come from this machine answers `403` before either check; that
only happens if the process is started some other way than documented here.

## Which personas a device can reach

A device reaches a persona only when **both** hold:

1. The device is paired for it. The list is stored with the device record and defaults to
   `gwen`.
2. The persona is not wallet-capable. The surface asks the coordinator
   (`GET /personas/{key}/toolkit`, field `wallet_capable`) and caches the answer for 30 seconds.

"Wallet-capable" means **any** source on the persona's card enables wallet behaviour:
`solana_wallet` in `mcp_access`, `wallet` or `solana_wallet` in `toolsets`, or whatever the tool
registry resolves for the card. The coordinator computes it in
[`wallet_capability.py`](../../src/coordinator/wallet_capability.py), and the chat route's own
wallet gate is one of the things that function calls, so the surface's answer cannot disagree with
what chat will do. An earlier version asked the registry's `toolsets` alone. The registry lets
`toolsets` override `mcp_access`, while chat opens the wallet flow on `mcp_access`, so a card
could show no wallet tools and still return a recovery phrase.

**E.E.V.A. is not reachable from another machine.** Her card grants the wallet, and her chat can
run the guided wallet-creation flow, which returns a recovery phrase. Naming her in
`--personas` does not change that: condition 2 cannot be granted in the device file. Making her
reachable is an open owner decision (D3) and needs a code change, on purpose.

The surface needs a coordinator that sends `wallet_capable`. Against an older one it refuses
every persona, so restart the coordinator before starting the surface.

A persona name means one card. Chat and the toolkit route resolve names through the same
resolver (`persona_loader`): a key always beats another card's display name or label, and a
key or name that two cards claim resolves to neither. The surface therefore refuses a persona
whose key appears on two cards. Before this, the toolkit route could describe one card while
chat ran as another.

### What the surface cannot do, and the coordinator does

Pairing and the wallet-capable check decide **which persona** a device reaches. They say nothing
about what the model writes inside a turn with a persona the device is allowed to reach. A reply
that named the tool `execute_swap` used to be handed to the wallet handler for any persona, gwen
included, and three such turns returned a recovery phrase. That was true for the browser and
Telegram as well as for a device.

It is closed in the coordinator, in layers, so that no single one has to hold:

1. Human confirmation is offered only to a persona that holds the wallet grant.
2. The tool brain hands a call to the wallet only for such a persona.
3. Each of the three calls into the wallet handler sits behind the gate.
4. The wallet handler asks the gate itself before it touches anything.
5. The creation flow asks it at start, at every step, and again where the phrase is made.
6. A recovery phrase is removed from any reply by a persona without the grant.

A model-written tool name is also acted on only if that turn offered the tool.

How it applies:

| Request | What happens for a persona the device cannot reach |
|---|---|
| Names a persona (`/persona/chat`, `/persona/greet`, `/persona/summary`, `POST /sessions`, toolkit) | `403`. A missing persona is refused too, never defaulted |
| Addresses a session or an image job | `404`, the same answer as for one that does not exist |
| `GET /personas`, `GET /sessions` | The entry is left out of the list |
| `POST /notifications/claim` | The filter is always set to the device's personas |
| Names a different persona inside an existing session | `403`. A session's persona cannot be changed |

## What a request may carry

The surface rebuilds each request body from the fields its rule names and drops the rest. The
coordinator's request models hold fields meant for its own internal calls, and those never leave
a device:

- `extra_system_context` and `session_id` on a chat request
- `source_type`, `latency_ms`, `ts` and the multi-message fields on an appended message. The
  coordinator stamps the time, so a device cannot back-date a turn
- any `role` other than `user` on `POST /sessions/{id}/messages` (refused with `403`)
- any history role other than `user` or `assistant` on a stateless chat (refused with `400`)

Routes that take no body forward none. A query string is forwarded only on
`/notifications/claim`, rebuilt from `limit` and the device's personas.

## Per-device limits

| Limit | Default | Setting |
|---|---|---|
| Requests per minute | 120 | `COMPANION_SURFACE_REQUESTS_PER_MINUTE` |
| Image jobs per hour | 6 | `COMPANION_SURFACE_IMAGE_JOBS_PER_HOUR` |
| Requests in progress | 4 | fixed |

Over a limit the answer is `429` with `Retry-After`. A limit cannot be set to zero.

The image limit exists because the coordinator's own cooldown and quota are per session, and a
device can open sessions freely. A generating turn reserves one slot when it starts and gives it
back unless its reply says a job was queued, so turns in flight together cannot overshoot the
limit. Once a device is at its limit, **every generating turn is refused** (chat, regenerate,
continue, narrate) until the hour moves on, because the surface cannot tell in advance which
message will ask for a picture. A turn still in progress holds its slot until it answers.
Reading sessions and fetching images still works. The counts live in memory and reset when the
surface restarts.

## Run it on the Mac Mini (loopback only)

```bash
cd ~/nephilim-ecosystem/nephilim
.venv/bin/python -m src.companion_surface      # listens on 127.0.0.1:8100
```

The bind address is fixed to `127.0.0.1` and cannot be configured. Settings come from the process
environment only; the surface never reads the coordinator's `.env`.

| Variable | Default | Meaning |
|---|---|---|
| `COMPANION_SURFACE_PORT` | `8100` | Loopback port |
| `COMPANION_SURFACE_UPSTREAM` | `http://127.0.0.1:8000` | The coordinator. Must be an `http://` loopback address |
| `COMPANION_SURFACE_TOKEN_FILE` | `data/companion_surface/devices.json` | Hashed device tokens |
| `COMPANION_SURFACE_CORS_ORIGINS` | empty | Comma-separated exact origins. Wildcards and `null` are refused at startup |
| `COMPANION_SURFACE_REQUESTS_PER_MINUTE` | `120` | Per device |
| `COMPANION_SURFACE_IMAGE_JOBS_PER_HOUR` | `6` | Per device |

CORS is off unless an origin is listed. A native client (Rust or Node HTTP) sends no `Origin` and
needs none. A webview client does: Tauri on macOS is expected to send `tauri://localhost`. Confirm
the value the built client really sends before setting it (it was not measured here).

No launchd job is installed. To keep the surface running, add one as part of the publishing step,
modelled on `scripts/launchd/com.nephilim.backend.plist` with `-m src.companion_surface` as the
program arguments.

## Pair, list and revoke devices

```bash
.venv/bin/python scripts/companion_devices.py create "macbook-pro"                        # gwen only
.venv/bin/python scripts/companion_devices.py create "macbook-pro" --personas gwen,gwen_dev
.venv/bin/python scripts/companion_devices.py list
.venv/bin/python scripts/companion_devices.py revoke <id>
```

- `create` prints the token **once**. Only its SHA-256 is stored, so a lost token cannot be
  recovered: revoke the device and create it again.
- `revoke` takes effect on the device's next request. No restart is needed. Use the CLI, not a
  text editor: an edit made in place can go unnoticed until the surface restarts.
- One token per device. Do not reuse a token on a second machine.
- If the device file is missing or unreadable, every token is refused, and `create` and `revoke`
  refuse to write over a file they cannot read. The same goes for a file that is not owned by
  this user with mode `0600`.
- `GET /companion/whoami` shows the personas a token is paired for.

Check a token from the Mini:

```bash
curl -s -H "Authorization: Bearer <token>" http://127.0.0.1:8100/companion/whoami
curl -s -o /dev/null -w '%{http_code}\n' -H "Authorization: Bearer <token>" \
     -X POST http://127.0.0.1:8100/wallet/strategy/approve      # must print 404
```

## Publishing (separate, owner-approved)

Do this only when the owner has decided to. It is the one step that makes anything reachable from
another machine.

Before running it:

1. MagicDNS is on and **HTTPS Certificates** is enabled (admin console, DNS page). Enabling HTTPS
   writes the machine name and tailnet name to the public Certificate Transparency log.
2. The surface is running and `whoami` answers on `127.0.0.1:8100`.
3. `tailscale serve status` shows what is already published. The command below uses port 8443 and
   not 443, so it cannot collide with another app already served on 443.
4. No `funnel` entry exists in the policy file's `nodeAttrs`. Serve is tailnet-only; Funnel is
   public, and must stay off.

Publish only the surface port, over HTTPS, inside the tailnet:

```bash
tailscale serve --bg --https=8443 http://127.0.0.1:8100
```

Then:

```bash
tailscale serve status        # confirm any earlier mapping is still listed beside the new one,
                              # and that this one is reported as tailnet only (not Funnel)
```

Whether adding a second mapping leaves the first intact is not stated in the Tailscale CLI
reference, so read the status output rather than assuming it.

From the laptop:

```bash
curl -s -H "Authorization: Bearer <token>" https://<mini-name>.<tailnet>.ts.net:8443/companion/whoami
```

Take it down again (removes this mapping only):

```bash
tailscale serve --https=8443 off
```

Never run `tailscale serve reset` for this: it clears every mapping on the machine. Never publish
port 8000, 3001 or 11434. Ollama has no authentication at all.

## Tailnet policy suggestion

A new tailnet's default policy lets every device reach every port on every other device. Until
that rule is replaced, the laptop can reach the Mini's SSH port and anything else listening on its
tailnet address, whatever the surface refuses.

Suggested rule, in the grants syntax: the laptop reaches the Mini on the surface port and nothing
else.

```json
{
  "tagOwners": {
    "tag:mini": ["autogroup:admin"],
    "tag:companion-laptop": ["autogroup:admin"]
  },
  "grants": [
    { "src": ["tag:companion-laptop"], "dst": ["tag:mini"], "ip": ["tcp:8443"] }
  ]
}
```

Read this before applying it:

- It is a suggestion assembled from the documented `src`/`dst`/`ip` fields. Paste it into the
  policy editor and use its preview before saving.
- Grants are deny-by-default **once the default allow-all rule is removed**. Removing that rule
  also removes whatever else relies on it, such as another Serve mapping or SSH access to the
  Mini. Add a rule for each of those first.
- A tagged device is no longer owned by a user and its key expiry is disabled. If that is not
  wanted for the laptop, name it in `hosts` by its tailnet IP and use that as `src` instead.
- Tailscale Serve adds `Tailscale-User-Login` to requests from user-owned devices, and none for
  tagged ones. The surface does not read or forward that header today; the device token is the
  only credential.

## Laptop hardening

The laptop becomes a way into the always-on machine and everything else that runs on it. Treat
its token like a password to that machine.

- **FileVault on**, verified with `fdesetup status`.
- **Lock quickly**: require the password immediately after sleep or screen saver, and start the
  screen saver after a few minutes.
- **Token in the Keychain**, not in a file, a dotfile or shell history:
  `security add-generic-password -a "$USER" -s nephilim-companion -w` (it prompts for the value).
- **Lost or sold laptop**: `companion_devices.py revoke <id>` on the Mini, then remove the device
  from the tailnet in the admin console. Either one alone cuts access.
- Keep Tailscale key expiry on for the laptop, so a device that goes missing stops working
  on its own.

## Known limits

- **Sessions are scoped by persona, not by device.** There is one operator. A device paired for
  gwen can read and delete every gwen session, including the ones Telegram opened.
- **The persona check depends on the coordinator's answer.** If it cannot be asked, the request
  is refused. A persona whose card gains the wallet in `mcp_access` or `toolsets` is cut off
  within 30 seconds of the coordinator reloading the card.
- **The guards are structural, not proofs.** Tests fail when new code compares against a wallet
  string outside the shared predicate, or calls the wallet handler outside the gate. A wallet
  path that did neither (a new handler, or a gate on a persona key) would not be seen by them.
  The reply redaction is the line behind that, and it recognises a phrase only as 12 or more
  BIP39 words in a row.
- **Wallet turns typed on the host are ordinary messages.** A wallet name or password typed in
  E.E.V.A.'s creation flow is a user turn like any other and can be picked up by fact extraction.
  Operator facts are shared across personas, so another persona could later repeat one to a
  device. Not changed here. Before publishing, exclude wallet-flow turns from extraction or
  accept this.
- **`MediaItem.path` still carries the Mini's absolute path** in chat and notification responses.
  A remote client ignores it and fetches `GET /sessions/{id}/media/{media_id}`.
- **Notifications race.** `POST /notifications/claim` hands a finished image to whichever client
  asks first. With the Telegram gateway also polling, one of the two gets it. Presence-based
  routing is not built.
- **The image limit is blunt.** At the limit it stops all generating turns, not only drawing
  requests. It reads `metadata.tools_used` in the reply; if the coordinator stops writing
  `generate_image` there, a test fails and the limit needs a new signal.
- **Limits are per process.** They reset on restart and are brakes against a runaway client, not
  accounting.
- **No streaming.** Responses are relayed whole, which matches the coordinator today.
