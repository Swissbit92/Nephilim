#!/usr/bin/env python3
"""Backfill `learned_by` / `scope` on existing `:Fact` nodes. Dry-run by default.

WHY. `OperatorFactRepository.facts_visible_to` FAILS CLOSED: a fact with no
`scope` is invisible to every persona. Run this BEFORE the deploy restart that
turns the scoped read on, and AGAIN after it (old code running in between may
have written unscoped facts).

HOW A FACT GETS ITS LABEL. Only facts whose `scope IS NULL` are touched, so the
script is idempotent and never overwrites a label.
  1. A fact with a `source_session_id` that resolves in `data/chats.db`
     `chat_sessions(id, persona_key)` is labelled `learned_by = scope = <the
     CANONICAL persona key>` automatically (the session stores a selector, which
     may be an alias).
  2. Everything else must be named in the labels JSON
     (`scripts/utils/fact_scope_labels.json`): fact_id -> {learned_by, scope}.
     The file holds IDS ONLY, never fact text, because it is committed.
An id in the labels file that is not a fact of this operator is REFUSED.

Exit: 0 every fact labelled (or would be) - 1 refused, or unlabelled facts
remain - 2 could not determine. Opens chats.db read-only; never prints
credentials.
"""
from __future__ import annotations

import argparse
import collections
import json
import pathlib
import sqlite3
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

DB = ROOT / "data" / "chats.db"
LABELS = ROOT / "scripts" / "utils" / "fact_scope_labels.json"


def session_personas(db: pathlib.Path, session_ids: list[str]) -> dict[str, str]:
    """session id -> raw persona selector, from a READ-ONLY connection."""
    if not session_ids:
        return {}
    if not db.exists():
        # A mistyped --db must not read as "no sessions": --apply would then write the
        # curated labels and leave every learned fact unlabelled.
        raise sqlite3.OperationalError(f"no such database file: {db}")
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        out: dict[str, str] = {}
        for i in range(0, len(session_ids), 500):
            chunk = session_ids[i:i + 500]
            marks = ",".join("?" * len(chunk))
            for sid, pk in con.execute(
                f"SELECT id, persona_key FROM chat_sessions WHERE id IN ({marks})",
                chunk,
            ):
                out[sid] = pk
        return out
    finally:
        con.close()


def plan_labels(facts: list[dict], sessions: dict[str, str], labels: dict,
                canonical) -> tuple[dict[str, dict], list[str]]:
    """Return ({fact_id: {learned_by, scope}} to write, [fact_ids left unlabelled]).

    Pure: no I/O, so it is testable without a graph. Only `scope is None` facts
    are considered; a manual label wins over an automatic one only when there is
    no resolvable session (the session is the stronger evidence).
    """
    todo: dict[str, dict] = {}
    left: list[str] = []
    for f in facts:
        if f.get("scope") is not None:
            continue
        fid = f["fact_id"]
        key = canonical(sessions.get(f.get("source_session_id") or "", ""))
        if key:
            todo[fid] = {"learned_by": key, "scope": key}
        elif fid in labels:
            todo[fid] = {"learned_by": labels[fid].get("learned_by"),
                         "scope": labels[fid]["scope"]}
        else:
            left.append(fid)
    return todo, left


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--operator", required=True, help="e.g. user_be5d9dbe")
    ap.add_argument("--apply", action="store_true",
                    help="write. Omit for a dry run, which is the default")
    ap.add_argument("--labels", default=str(LABELS))
    ap.add_argument("--db", default=str(DB))
    a = ap.parse_args()

    from src.coordinator.config import get_settings
    from src.coordinator.graph_driver import build_driver, read, write
    from src.coordinator.persona_loader import canonical_persona_key
    from src.coordinator.repositories.operator_fact_repository import (
        SCOPE_SHARED,
        validate_persona_key,
    )

    cfg = get_settings().graph
    if not cfg.enabled:
        print("could not determine: GRAPH_ENABLED is false", file=sys.stderr)
        return 2
    lp = pathlib.Path(a.labels)
    if not lp.exists():
        print(f"could not determine: {lp} does not exist", file=sys.stderr)
        return 2
    labels = json.loads(lp.read_text())
    for fid, lab in labels.items():
        try:
            for fld in ("scope", "learned_by"):
                v = lab.get(fld) if fld == "learned_by" else lab[fld]
                if v is None or (fld == "scope" and v == SCOPE_SHARED):
                    continue
                validate_persona_key(v, field=f"{fid}.{fld}")
                # Shape is not enough: an alias or typo ("Gwen") passes the shape
                # check and writes a fact no persona can see, and this script never
                # overwrites, so it could not repair it afterwards.
                if canonical_persona_key(v) != v:
                    raise ValueError(f"{fld}={v!r} is not a canonical persona key")
        except (ValueError, KeyError) as e:
            print(f"REFUSING: bad label for {fid}: {e}", file=sys.stderr)
            return 1

    read_q = """
        MATCH (f:Fact)-[:ABOUT]->(o:Operator {operator_id: $operator_id})
        RETURN f.fact_id AS fact_id, f.scope AS scope,
               f.source_session_id AS source_session_id,
               f.valid_to AS valid_to
    """
    drv = build_driver(cfg.base_url, cfg.username, cfg.password)
    try:
        facts = read(drv, read_q, cfg.database, operator_id=a.operator)
        known = {f["fact_id"] for f in facts}
        unknown = sorted(set(labels) - known)
        if unknown:
            print(f"REFUSING: {len(unknown)} id(s) in {lp.name} are not facts of "
                  f"{a.operator}: {unknown[:5]}", file=sys.stderr)
            return 1

        try:
            sessions = session_personas(
                pathlib.Path(a.db),
                sorted({f["source_session_id"] for f in facts
                        if f.get("source_session_id")}),
            )
        except sqlite3.Error as e:
            # A worktree's data/chats.db is an empty schema-less file; pass the live
            # tree's with --db. Nothing has been written at this point.
            print(f"could not determine: cannot read sessions from {a.db}: {e}",
                  file=sys.stderr)
            return 2
        todo, left = plan_labels(facts, sessions, labels, canonical_persona_key)

        by_scope = collections.Counter(v["scope"] for v in todo.values())
        already = sum(1 for f in facts if f.get("scope") is not None)
        print(f"=== fact scope backfill for {a.operator} ===")
        print(f"  facts (current + retired) : {len(facts)}")
        print(f"  already labelled          : {already}")
        print(f"  would label               : {len(todo)}  "
              f"{dict(sorted(by_scope.items()))}")
        print(f"  would remain unlabelled   : {len(left)}")

        if not a.apply:
            print("\nDRY RUN - nothing written. Re-run with --apply.")
            return 1 if left else 0

        for fid, lab in todo.items():
            # `scope IS NULL` in the write too: the plan was read earlier, and a
            # concurrent writer's label must not be overwritten.
            write(drv, """
                MATCH (f:Fact {fact_id: $fact_id})-[:ABOUT]->
                      (o:Operator {operator_id: $operator_id})
                WHERE f.scope IS NULL
                SET f.learned_by = $learned_by, f.scope = $scope
                """, cfg.database, fact_id=fid, operator_id=a.operator,
                learned_by=lab["learned_by"], scope=lab["scope"])
        after = read(drv, read_q, cfg.database, operator_id=a.operator)
        remaining = [f["fact_id"] for f in after if f.get("scope") is None]
        print(f"\nAPPLIED. labelled {len(todo)}; {len(remaining)} unlabelled remain")
        return 1 if remaining else 0
    finally:
        drv.close()


if __name__ == "__main__":
    raise SystemExit(main())
