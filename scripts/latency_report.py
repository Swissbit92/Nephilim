#!/usr/bin/env python3
"""Companion turn latency: p50/p90 per persona and per stage. READ-ONLY.

Two sources, because they hold different things:

* ``messages.latency_ms`` in the SQLite store: wall time from receiving the user
  turn to the final reply being ready, one value per assistant reply (the first
  bubble of a multi-bubble reply carries it, the rest are NULL). Rows written
  before turn timing shipped are NULL and are skipped, not counted as zero.
* ``[TurnTiming] {json}`` lines in the backend log (``src/coordinator/
  turn_timing.py``): the per-stage breakdown, Ollama's own load / prefill /
  decode split, whether the model was cold-loaded, and whether summarization
  ran inside the turn.

The database is opened with ``mode=ro``, so this script cannot write to it.

    .venv/bin/python scripts/latency_report.py
    .venv/bin/python scripts/latency_report.py --since 2026-11-29 --kind chat
    .venv/bin/python scripts/latency_report.py --db data/chats.db --log logs/launchd-backend.err.log
"""

from __future__ import annotations

import argparse
import json
import math
import sqlite3
import sys
from collections import defaultdict
from collections.abc import Iterable, Iterator
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DB = ROOT / "data" / "chats.db"
#: launchd sends the backend's INFO logging to the ERR file (stderr).
DEFAULT_LOGS = [ROOT / "logs" / "launchd-backend.err.log"]

#: Kept in step with ``turn_timing.LOG_MARKER`` (a test asserts it), and
#: duplicated so this script imports nothing from the backend.
LOG_MARKER = "[TurnTiming] "

MODEL_FIELDS = ("load_ms", "prefill_ms", "decode_ms")


def percentile(values: list[float], q: float) -> float | None:
    """Nearest-rank percentile (q in 0-100). None for an empty list."""
    if not values:
        return None
    ordered = sorted(values)
    rank = max(1, math.ceil(q / 100 * len(ordered)))
    return ordered[rank - 1]


def parse_timing_lines(lines: Iterable[str]) -> Iterator[dict]:
    """Yield every turn-timing record found in log lines; skip malformed ones."""
    for line in lines:
        at = line.find(LOG_MARKER)
        if at < 0:
            continue
        try:
            record = json.loads(line[at + len(LOG_MARKER) :])
        except ValueError:
            continue
        if isinstance(record, dict):
            yield record


#: The messages table records no turn kind, so it is inferred from the row
#: before the reply. A chat turn's reply follows the user row persisted in the
#: same turn. /continue follows the previous assistant row, and /narrate follows
#: a narrator row. /regenerate also follows a user row, so it counts as chat:
#: it is a fresh reply to the same user turn and skips only post-turn work,
#: which `latency_ms` excludes anyway. Order is (timestamp, rowid) because both
#: rows of a turn share one second-precision timestamp.
_DB_KIND_SQL = """
    SELECT persona_key, latency_ms, prev_role FROM (
        SELECT s.persona_key, m.latency_ms, m.role, m.timestamp,
               LAG(m.role) OVER (PARTITION BY m.session_id
                                 ORDER BY m.timestamp, m.rowid) AS prev_role
        FROM messages m JOIN chat_sessions s ON s.session_id = m.session_id
    )
    WHERE role = 'assistant' AND latency_ms IS NOT NULL {since}
"""


def db_latencies(
    conn: sqlite3.Connection, since: str | None = None, kind: str = "all"
) -> dict[str, list[int]]:
    """persona_key -> list of non-NULL assistant ``latency_ms`` for `kind`."""
    sql = _DB_KIND_SQL.format(since="AND timestamp >= ?" if since else "")
    params: tuple = (since,) if since else ()
    out: dict[str, list[int]] = defaultdict(list)
    for persona, ms, prev_role in conn.execute(sql, params):
        row_kind = "chat" if prev_role == "user" else "control"
        if kind in ("all", row_kind):
            out[persona or "?"].append(int(ms))
    return dict(out)


def db_null_count(conn: sqlite3.Connection, since: str | None = None) -> int:
    sql = "SELECT COUNT(*) FROM messages WHERE role = 'assistant' AND latency_ms IS NULL"
    params: tuple = ()
    if since:
        sql += " AND timestamp >= ?"
        params = (since,)
    row = conn.execute(sql, params).fetchone()
    return int(row[0]) if row else 0


def stage_samples(records: Iterable[dict]) -> dict[str, list[int]]:
    """stage -> list of per-turn ms, plus the model split and the turn totals.

    A stage absent from a turn is absent from that stage's sample (a turn
    without research does not contribute a 0 to ``research``). Turns that
    raised are excluded: one timeout would otherwise move every p90. They are
    counted separately by :func:`report`.

    ``reply_model.*`` is the model time of calls made before the reply was
    ready; ``post_reply_model.*`` is summarization and post-turn work.
    """
    out: dict[str, list[int]] = defaultdict(list)
    for r in records:
        if r.get("error"):
            continue
        for name, ms in (r.get("stages") or {}).items():
            out[name].append(int(ms))
        for key in ("reply_ready_ms", "total_ms"):
            if r.get(key) is not None:
                out[key].append(int(r[key]))
        for src, label in (("model", "reply_model"), ("model_post_reply", "post_reply_model")):
            model = r.get(src) or {}
            if model.get("calls"):
                for f in MODEL_FIELDS:
                    out[f"{label}.{f}"].append(int(model.get(f) or 0))
    return dict(out)


def _fmt(v: float | None) -> str:
    return "-" if v is None else f"{v / 1000:.2f}s"


def _table(title: str, samples: dict[str, list[int]]) -> list[str]:
    lines = [title, f"  {'':28} {'n':>6} {'p50':>9} {'p90':>9} {'max':>9}"]
    for name in sorted(samples):
        vals = samples[name]
        lines.append(
            f"  {name:28} {len(vals):>6} {_fmt(percentile(vals, 50)):>9} "
            f"{_fmt(percentile(vals, 90)):>9} {_fmt(max(vals) if vals else None):>9}"
        )
    return lines


def report(
    *,
    db_rows: dict[str, list[int]] | None,
    null_rows: int | None,
    records: list[dict],
    kind: str = "chat",
) -> str:
    out: list[str] = []
    if db_rows is not None:
        out += _table(
            f"latency_ms per persona (messages table, reply ready, kind={kind}; "
            "kind is inferred, regenerate counts as chat)",
            db_rows,
        )
        if null_rows is not None:
            out.append(
                f"  ({null_rows} assistant rows have NULL latency_ms: written before turn "
                "timing, non-first bubbles, or greetings)"
            )
        out.append("")

    if not records:
        out.append("No [TurnTiming] records in the logs read.")
        return "\n".join(out)

    by_persona: dict[str, list[int]] = defaultdict(list)
    for r in records:
        if not r.get("error") and r.get("reply_ready_ms") is not None:
            by_persona[r.get("persona") or "?"].append(int(r["reply_ready_ms"]))
    out += _table("reply_ready_ms per persona (turn-timing log)", dict(by_persona))
    out.append("")
    out += _table(
        "per stage, all personas (inclusive, nested: do not sum; on the tool-brain lane "
        "research, image_handoff, groundedness_gate and the reply's model call are inside "
        "tool_brain)",
        stage_samples(records),
    )
    for persona in sorted({r.get("persona") or "?" for r in records}):
        mine = [r for r in records if (r.get("persona") or "?") == persona]
        out.append("")
        out += _table(f"per stage, {persona} ({len(mine)} turns)", stage_samples(mine))

    ok = [r for r in records if not r.get("error")]
    cold = sum(1 for r in ok if (r.get("model") or {}).get("cold_load"))
    summ = sum(1 for r in ok if r.get("summarized"))
    retry = sum(1 for r in ok if r.get("rule_retry"))
    errors: dict[str, int] = defaultdict(int)
    for r in records:
        if r.get("error"):
            errors[str(r["error"]) if r["error"] is not True else "unknown"] += 1
    out.append("")
    out.append(
        f"turns: {len(ok)}  cold model loads (before reply): {cold}  "
        f"summarization inside the turn: {summ}  rule retries: {retry}"
    )
    if errors:
        listed = ", ".join(f"{k} {v}" for k, v in sorted(errors.items()))
        out.append(f"errored turns (excluded above): {sum(errors.values())} ({listed})")
    return "\n".join(out)


def _open_ro(path: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"file:{path}?mode=ro", uri=True)


def _read_logs(paths: list[Path]) -> Iterator[str]:
    for p in paths:
        if not p.exists():
            print(f"(log not found: {p})", file=sys.stderr)
            continue
        with open(p, encoding="utf-8", errors="replace") as f:
            yield from f


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--db", type=Path, default=DEFAULT_DB)
    ap.add_argument("--no-db", action="store_true", help="skip the messages table")
    ap.add_argument("--log", type=Path, action="append", help="backend log (repeatable)")
    ap.add_argument("--since", help="ISO date/time lower bound, e.g. 2026-11-29")
    ap.add_argument(
        "--kind",
        choices=("chat", "control", "all"),
        default="chat",
        help="'control' = ADR-011 regenerate/continue/narrate (default: chat)",
    )
    args = ap.parse_args(argv)

    db_rows = null_rows = None
    if not args.no_db:
        if not args.db.exists():
            print(f"(database not found: {args.db})", file=sys.stderr)
        else:
            conn = _open_ro(args.db)
            try:
                db_rows = db_latencies(conn, args.since, args.kind)
                null_rows = db_null_count(conn, args.since)
            finally:
                conn.close()

    records = [
        r
        for r in parse_timing_lines(_read_logs(args.log or DEFAULT_LOGS))
        if (args.kind == "all" or r.get("kind") == args.kind)
        and (not args.since or str(r.get("ts", "")) >= args.since)
    ]
    print(report(db_rows=db_rows, null_rows=null_rows, records=records, kind=args.kind))
    return 0


if __name__ == "__main__":
    sys.exit(main())
