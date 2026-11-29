#!/usr/bin/env python3
"""Purge the data of the deleted personas. DRY RUN BY DEFAULT.

The personas `Gojo`, `nephilim_aegis`, `nephilim_aurora`, `nephilim_cipher`,
`nephilim_nyx` and `nephilim_solace` were deleted (Plan A). Their cards and UI went
with the code; their DATA did not, and it lives in more places than the one that is
easy to see. This script finds and removes all of it, or refuses.

What it covers (every store keyed by a persona or a session):

SQLite `data/chats.db`
  keyed by persona    chat_sessions, persona_affinity, resonance_log, unlocked_lore,
                      image_jobs
  keyed by session    messages, user_sessions, emotional_states, conversation_summaries,
                      session_notes, session_media_dirs, image_jobs   (all ON DELETE CASCADE)
                      wallet_flow_state                               (NO foreign key)
  provenance          memory_facts.source_session_id                  (NO foreign key)
  derived             seeker_profiles.total_resonance / rank_name     (includes points
                      earned with the deleted personas)
Neo4j
  :Episode            one per session; deleted, then the CONTINUES chain is rebuilt
  :Fact               with `learned_by` in the deleted set
  :Persona + children and any node carrying `persona_id` in the deleted set
RAG / vector stores   NONE on disk. `memory_rag` keeps its FAISS indexes in process
                      memory, keyed by session id, and rebuilds them; there is nothing
                      under `data/` to purge. (Checked 2026-11-29.)

A schema audit runs first: any table with a persona- or session-shaped column that is
not on the list above makes `--apply` REFUSE, so the next table somebody adds cannot be
silently skipped.

Two owner decisions are REQUIRED on `--apply`, with no default:

  --memory-facts keep|delete       memory_facts rows sourced from a purged session.
  --resonance keep-total|recompute seeker_profiles.total_resonance includes points the
                                   user earned with the deleted personas. `keep-total`
                                   leaves every total (and rank) alone, so a total no
                                   longer equals its remaining resonance_log. `recompute`
                                   subtracts the deleted points, clamps at 0 and
                                   re-derives rank_name, so a rank can DROP.

Graph `:Fact` nodes are deliberately NOT governed by `--memory-facts`: they are the
operator's facts and the graph is their system of record, so only a fact whose
`learned_by` names a deleted persona is removed. Facts merely *sourced from* a purged
session are counted and reported, never deleted.

THE ORDER MATTERS (deploy runbook)
  1. dry run, read the numbers        scripts/utils/purge_personas.py
  2. apply, BEFORE the new code runs  ... --apply --expect N --expect-episodes M
                                      --memory-facts X --resonance Y
  3. merge to main
  4. kickstart com.nephilim.backend
Why before: startup calls `cleanup_orphaned_sessions()`, which deletes every session
whose persona has no card -- sessions only, none of the other stores -- so a kickstart
first would leave this script with 0 sessions to count (`--expect` would refuse) and
the persona-keyed rows behind. And between a merge and a kickstart the OLD process
re-reads cards from disk on every request, so it would answer a surviving old session
from whichever card sorts first.

Safety
  * `--apply` needs `--expect N` (sessions) and, when the graph is in scope,
    `--expect-episodes M`; a mismatch refuses before anything is written.
  * Backups first: `sqlite3 .backup` of chats.db (verified), and a JSON export of every
    graph node and edge about to be deleted (plus the operator's whole CONTINUES chain).
  * SQLite runs in ONE transaction with PRAGMA foreign_keys=ON; zero orphans and
    unchanged kept-persona counts are asserted before COMMIT, else ROLLBACK.
  * The graph delete is per operator and takes the operator explicitly; it can never
    match another operator's data.
  * `session_repository.delete_sessions_by_persona` is NOT reused: it opens its own
    connection and commits inside the call, so it cannot join the single transaction
    above, and it matches case-sensitively.

Exit: 0 ok / dry run done · 1 refused or verification failed · 2 could not determine.
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import pathlib
import sqlite3
import sys
from collections import Counter, OrderedDict
from collections.abc import Iterable, Sequence
from typing import Any

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
DEFAULT_DB = ROOT / "data" / "chats.db"

#: Canonical keys of the deleted personas (card `key` values).
DELETED_KEYS: tuple[str, ...] = (
    "Gojo",
    "nephilim_aegis",
    "nephilim_aurora",
    "nephilim_cipher",
    "nephilim_nyx",
    "nephilim_solace",
)
#: Spellings that never had a card but reached the DB anyway (see
#: `persona_loader.resolve_persona_strict`: `nephilim_gojo` carried
#: persona_affinity / resonance_log rows credited through a prefix gate).
ALIAS_KEYS: tuple[str, ...] = ("gojo", "nephilim_gojo")
#: Personas that stay. Their counts must be identical before and after.
KEPT_KEYS: tuple[str, ...] = ("gwen", "gwen_dev", "nephilim_eeva")

#: Tables this script handles. The schema audit refuses `--apply` when any OTHER table
#: has a persona- or session-shaped column.
HANDLED_TABLES = frozenset(
    {
        "chat_sessions",
        "messages",
        "user_sessions",
        "emotional_states",
        "conversation_summaries",
        "session_notes",
        "session_media_dirs",
        "image_jobs",
        "wallet_flow_state",
        "persona_affinity",
        "resonance_log",
        "unlocked_lore",
        "memory_facts",
    }
)
_PERSONA_COLUMNS = frozenset({"persona_key", "persona", "persona_id", "learned_by"})

MEMORY_FACTS_CHOICES = ("keep", "delete")
RESONANCE_CHOICES = ("keep-total", "recompute")


# ---------------------------------------------------------------------------
# keys
# ---------------------------------------------------------------------------


def deleted_keys_lower(extra: Iterable[str] = ()) -> list[str]:
    """Every spelling to match, lower-cased (matching is case-insensitive)."""
    return sorted({k.lower() for k in (*DELETED_KEYS, *ALIAS_KEYS, *extra)})


def _marks(n: int) -> str:
    return ",".join("?" * n)


# ---------------------------------------------------------------------------
# SQLite: inventory
# ---------------------------------------------------------------------------


def _tables(con: sqlite3.Connection) -> set[str]:
    return {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def _scalar(con: sqlite3.Connection, sql: str, params: Sequence[Any] = ()) -> int:
    row = con.execute(sql, params).fetchone()
    return int(row[0] or 0) if row else 0


def purged_session_ids(con: sqlite3.Connection, keys: Sequence[str]) -> list[str]:
    return [
        r[0]
        for r in con.execute(
            f"SELECT id FROM chat_sessions WHERE lower(persona_key) IN ({_marks(len(keys))})",
            list(keys),
        )
    ]


def schema_audit(con: sqlite3.Connection) -> list[str]:
    """Tables with a persona- or session-shaped column that this script does not handle."""
    uncovered: list[str] = []
    for table in sorted(_tables(con)):
        if table in HANDLED_TABLES or table.startswith(("sqlite_", "alembic")):
            continue
        cols = [r[1] for r in con.execute(f"PRAGMA table_info({table})")]
        shaped = [c for c in cols if c in _PERSONA_COLUMNS or c.endswith("session_id")]
        if shaped:
            uncovered.append(f"{table}({', '.join(shaped)})")
    return uncovered


def sqlite_inventory(con: sqlite3.Connection, keys: Sequence[str]) -> OrderedDict[str, int]:
    """Rows that would be deleted, per store."""
    have = _tables(con)
    k = list(keys)
    km = _marks(len(k))
    sess = f"SELECT id FROM chat_sessions WHERE lower(persona_key) IN ({km})"
    inv: OrderedDict[str, int] = OrderedDict()

    def put(name: str, sql: str, params: Sequence[Any]) -> None:
        table = name.split()[0]
        inv[name] = _scalar(con, sql, params) if table in have else 0

    put(
        "chat_sessions", f"SELECT count(*) FROM chat_sessions WHERE lower(persona_key) IN ({km})", k
    )
    for t in (
        "messages",
        "user_sessions",
        "emotional_states",
        "conversation_summaries",
        "session_notes",
        "session_media_dirs",
    ):
        put(t, f"SELECT count(*) FROM {t} WHERE session_id IN ({sess})", k)
    put(
        "image_jobs",
        f"SELECT count(*) FROM image_jobs WHERE lower(persona_key) IN ({km}) "
        f"OR session_id IN ({sess})",
        k + k,
    )
    put(
        "wallet_flow_state",
        f"SELECT count(*) FROM wallet_flow_state WHERE session_id IN ({sess})",
        k,
    )
    for t in ("persona_affinity", "resonance_log", "unlocked_lore"):
        put(t, f"SELECT count(*) FROM {t} WHERE lower(persona_key) IN ({km})", k)
    put(
        "memory_facts (sourced from a purged session)",
        f"SELECT count(*) FROM memory_facts WHERE source_session_id IN ({sess})",
        k,
    )
    return inv


def resonance_effect(con: sqlite3.Connection, keys: Sequence[str]) -> dict[str, Any]:
    """What `--resonance recompute` would do, computed read-only."""
    from src.coordinator.repositories.seeker_progression_repository import RANK_THRESHOLDS

    if not {"resonance_log", "seeker_profiles"} <= _tables(con):
        return {"users": 0, "points": 0, "rank_changes": {}, "keep_total_excess": 0}
    km = _marks(len(keys))
    rows = con.execute(
        f"""SELECT s.user_id, s.total_resonance, s.rank_name, SUM(r.amount)
            FROM resonance_log r JOIN seeker_profiles s ON s.user_id = r.user_id
            WHERE lower(r.persona_key) IN ({km})
            GROUP BY s.user_id""",
        list(keys),
    ).fetchall()
    changes: Counter = Counter()
    points = 0
    for _uid, total, rank, deleted in rows:
        deleted = int(deleted or 0)
        points += deleted
        new_total = max(0, int(total or 0) - deleted)
        new_rank = rank_for(new_total, RANK_THRESHOLDS)
        if new_rank != rank:
            changes[f"{rank} -> {new_rank}"] += 1
    return {
        "users": len(rows),
        "points": points,
        "rank_changes": dict(changes),
        "keep_total_excess": points,
    }


def rank_for(total: int, thresholds: dict[str, int]) -> str:
    """Highest rank whose threshold `total` reaches (same rule as the repository)."""
    rank = next(iter(thresholds))
    for name, threshold in thresholds.items():
        if total >= threshold:
            rank = name
    return rank


def report_only_sqlite(con: sqlite3.Connection, keys: Sequence[str]) -> dict[str, int]:
    """Things found but NOT changed by the script. Printed so a human can judge."""
    have = _tables(con)
    km = _marks(len(keys))
    sess = f"SELECT id FROM chat_sessions WHERE lower(persona_key) IN ({km})"
    out: dict[str, int] = {}
    if "resonance_log" in have:
        out["resonance_log rows of KEPT personas that cite a purged session"] = _scalar(
            con,
            f"SELECT count(*) FROM resonance_log WHERE session_id IN ({sess}) "
            f"AND lower(persona_key) NOT IN ({km})",
            list(keys) + list(keys),
        )
    if "session_media_dirs" in have:
        out["media directories on disk (rows are removed; files are left in place)"] = _scalar(
            con, f"SELECT count(*) FROM session_media_dirs WHERE session_id IN ({sess})", list(keys)
        )
    if "user_profiles" in have:
        like = " OR ".join(["lower(profile_data) LIKE ?"] * len(DELETED_KEYS))
        names = [f"%{n.split('_')[-1].lower()}%" for n in DELETED_KEYS]
        out["user_profiles.profile_data text mentioning a deleted name (free text; NOT edited)"] = (
            _scalar(con, f"SELECT count(*) FROM user_profiles WHERE {like}", names)
        )
    return out


# ---------------------------------------------------------------------------
# SQLite: kept-persona snapshot
# ---------------------------------------------------------------------------


def kept_snapshot(
    con: sqlite3.Connection, kept: Sequence[str] = KEPT_KEYS
) -> dict[str, dict[str, int]]:
    """Per kept persona, row counts in every persona/session-keyed store."""
    have = _tables(con)
    snap: dict[str, dict[str, int]] = {}
    for key in kept:
        k = key.lower()
        sess = "SELECT id FROM chat_sessions WHERE lower(persona_key) = ?"
        row: dict[str, int] = {
            "chat_sessions": _scalar(
                con, "SELECT count(*) FROM chat_sessions WHERE lower(persona_key) = ?", (k,)
            )
        }
        for t in (
            "messages",
            "user_sessions",
            "emotional_states",
            "conversation_summaries",
            "session_notes",
            "session_media_dirs",
            "wallet_flow_state",
        ):
            row[t] = (
                _scalar(con, f"SELECT count(*) FROM {t} WHERE session_id IN ({sess})", (k,))
                if t in have
                else 0
            )
        for t in ("persona_affinity", "resonance_log", "unlocked_lore", "image_jobs"):
            row[t] = (
                _scalar(con, f"SELECT count(*) FROM {t} WHERE lower(persona_key) = ?", (k,))
                if t in have
                else 0
            )
        snap[key] = row
    return snap


def whole_table_counts(con: sqlite3.Connection) -> dict[str, int]:
    """Row count of every table, for the 'nothing else moved' check."""
    return {t: _scalar(con, f"SELECT count(*) FROM {t}") for t in sorted(_tables(con))}


# ---------------------------------------------------------------------------
# SQLite: apply (one transaction)
# ---------------------------------------------------------------------------


def fk_violations(con: sqlite3.Connection) -> set[tuple]:
    """Every current foreign-key violation, as (table, rowid, parent, fk index)."""
    return {tuple(r) for r in con.execute("PRAGMA foreign_key_check")}


def orphan_report(con: sqlite3.Connection, allowed: set[tuple] = frozenset()) -> list[str]:
    """Orphans NOT already present before the purge, plus FK-less session pointers.

    `allowed` is the violation set measured BEFORE any write. The live database
    already holds 129 `user_sessions` rows that point at sessions which no longer
    exist (measured 2026-11-29, read-only) -- stale rows from before foreign keys were
    enforced, not rows of the deleted personas and not this script's to delete. So
    "zero orphans" is asserted as "the purge created none", which is the claim the
    script can honestly make; the pre-existing ones are printed by the dry run.
    """
    problems = [f"foreign_key_check: {r}" for r in sorted(fk_violations(con) - set(allowed))]
    have = _tables(con)
    if "wallet_flow_state" in have:
        n = _scalar(
            con,
            "SELECT count(*) FROM wallet_flow_state WHERE session_id NOT IN "
            "(SELECT id FROM chat_sessions)",
        )
        if n:
            problems.append(f"wallet_flow_state: {n} row(s) point at no session")
    return problems


def apply_sqlite(
    db: pathlib.Path,
    keys: Sequence[str],
    *,
    memory_facts: str,
    resonance: str,
    expect_sessions: int,
) -> dict[str, Any]:
    """Delete everything in ONE transaction; roll back unless every assertion holds."""
    from src.coordinator.repositories.seeker_progression_repository import RANK_THRESHOLDS

    con = sqlite3.connect(str(db), isolation_level=None)  # explicit BEGIN/COMMIT below
    try:
        con.execute("PRAGMA busy_timeout=30000")  # the live backend may hold the write lock briefly
        con.execute("PRAGMA foreign_keys=ON")
        assert _scalar(con, "PRAGMA foreign_keys") == 1, "foreign_keys pragma did not take"
        have = _tables(con)
        k = list(keys)
        km = _marks(len(k))
        sess = f"SELECT id FROM chat_sessions WHERE lower(persona_key) IN ({km})"

        con.execute("BEGIN IMMEDIATE")
        try:
            orphans_before = fk_violations(con)
            before_kept = kept_snapshot(con)
            before_tables = whole_table_counts(con)
            planned = sqlite_inventory(con, keys)
            if planned["chat_sessions"] != expect_sessions:
                raise RuntimeError(
                    f"--expect {expect_sessions} but the database holds "
                    f"{planned['chat_sessions']} session(s) to purge"
                )

            # 1. memory_facts sourced from a purged session
            if "memory_facts" in have and memory_facts == "delete":
                # a superseded_by pointer from a kept fact must not dangle
                con.execute(
                    f"UPDATE memory_facts SET superseded_by = NULL WHERE superseded_by IN "
                    f"(SELECT id FROM memory_facts WHERE source_session_id IN ({sess}))",
                    k,
                )
                con.execute(f"DELETE FROM memory_facts WHERE source_session_id IN ({sess})", k)

            # 2. resonance totals (must read resonance_log BEFORE it is deleted)
            recomputed = 0
            if resonance == "recompute" and {"resonance_log", "seeker_profiles"} <= have:
                now = _dt.datetime.now(_dt.UTC).isoformat()
                for uid, total, _rank, deleted in con.execute(
                    f"""SELECT s.user_id, s.total_resonance, s.rank_name, SUM(r.amount)
                            FROM resonance_log r JOIN seeker_profiles s ON s.user_id = r.user_id
                            WHERE lower(r.persona_key) IN ({km}) GROUP BY s.user_id""",
                    k,
                ).fetchall():
                    new_total = max(0, int(total or 0) - int(deleted or 0))
                    new_rank = rank_for(new_total, RANK_THRESHOLDS)
                    con.execute(
                        "UPDATE seeker_profiles SET total_resonance=?, rank_name=?, updated_at=? "
                        "WHERE user_id=?",
                        (new_total, new_rank, now, uid),
                    )
                    recomputed += 1

            # 3. FK-less tables, then persona-keyed tables, then the sessions (cascade)
            if "wallet_flow_state" in have:
                con.execute(f"DELETE FROM wallet_flow_state WHERE session_id IN ({sess})", k)
            for t in ("persona_affinity", "resonance_log", "unlocked_lore", "image_jobs"):
                if t in have:
                    con.execute(f"DELETE FROM {t} WHERE lower(persona_key) IN ({km})", k)
            con.execute(f"DELETE FROM chat_sessions WHERE lower(persona_key) IN ({km})", k)

            # 4. assertions -- any failure rolls everything back
            leftover = sqlite_inventory(con, keys)
            nonzero = {n: v for n, v in leftover.items() if v and not n.startswith("memory_facts")}
            if nonzero:
                raise RuntimeError(f"rows for the deleted personas remain: {nonzero}")
            if (
                memory_facts == "delete"
                and leftover["memory_facts (sourced from a purged session)"]
            ):
                raise RuntimeError("memory_facts sourced from purged sessions remain")
            problems = orphan_report(con, orphans_before)
            if problems:
                raise RuntimeError("orphans after the purge: " + "; ".join(problems))
            after_kept = kept_snapshot(con)
            if after_kept != before_kept:
                raise RuntimeError(
                    f"kept-persona counts moved: before={before_kept} after={after_kept}"
                )
            after_tables = whole_table_counts(con)
            expected_tables = dict(before_tables)
            for name, n in planned.items():
                table = name.split()[0]
                if table == "memory_facts":
                    if memory_facts == "delete":
                        expected_tables["memory_facts"] -= n
                    continue
                if table in expected_tables:
                    expected_tables[table] -= n
            # image_jobs is counted once in the inventory, and cascade + persona delete
            # remove the same rows; the arithmetic above already reflects that.
            if after_tables != expected_tables:
                diff = {
                    t: (expected_tables.get(t), after_tables.get(t))
                    for t in after_tables
                    if expected_tables.get(t) != after_tables.get(t)
                }
                raise RuntimeError(
                    f"a table changed by an unexpected amount (expected, got): {diff}"
                )
            con.execute("COMMIT")
        except BaseException:
            con.execute("ROLLBACK")
            raise
        return {
            "deleted": planned,
            "preexisting_orphans": len(orphans_before),
            "kept_before": before_kept,
            "kept_after": after_kept,
            "resonance_profiles_updated": recomputed,
        }
    finally:
        con.close()


# ---------------------------------------------------------------------------
# SQLite: backup
# ---------------------------------------------------------------------------


def backup_sqlite(db: pathlib.Path, dest: pathlib.Path) -> pathlib.Path:
    """`sqlite3 .backup` (the online-backup API), then prove the copy is whole."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    src = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    dst = sqlite3.connect(str(dest))
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    chk = sqlite3.connect(f"file:{dest}?mode=ro", uri=True)
    src2 = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        if chk.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise RuntimeError(f"backup {dest} failed integrity_check")
        if whole_table_counts(chk) != whole_table_counts(src2):
            raise RuntimeError(f"backup {dest} does not match the source row counts")
    finally:
        chk.close()
        src2.close()
    os.chmod(dest, 0o600)
    return dest


# ---------------------------------------------------------------------------
# Graph: chain planning (pure)
# ---------------------------------------------------------------------------

Edge = tuple[str, str]  # (newer, older): `(newer)-[:CONTINUES]->(older)`


def order_episodes(episodes: Sequence[tuple[str, str]]) -> list[str]:
    """Episode ids ordered the way `link_chronology` orders them: (started_at, id)."""
    return [eid for eid, _s in sorted(episodes, key=lambda e: (str(e[1]), e[0]))]


def expected_chain(episodes: Sequence[tuple[str, str]]) -> set[Edge]:
    """One edge from each episode to its immediate predecessor."""
    ids = order_episodes(episodes)
    return {(nxt, prev) for prev, nxt in zip(ids, ids[1:], strict=False)}


def plan_chain(
    kept: Sequence[tuple[str, str]], edges: set[Edge]
) -> tuple[set[Edge], set[Edge], set[Edge]]:
    """(expected, to_drop, to_add) for the kept episodes, given the edges among them."""
    want = expected_chain(kept)
    return want, edges - want, want - edges


def chain_violations(kept: Sequence[tuple[str, str]], edges: set[Edge]) -> list[str]:
    """Why `edges` is not one ordered chain over `kept`. Empty means it is."""
    start = dict(kept)
    out: list[str] = []
    outs = Counter(b for b, _a in edges)
    ins = Counter(a for _b, a in edges)
    for eid, _s in kept:
        if outs[eid] > 1:
            out.append(f"{eid}: {outs[eid]} outgoing CONTINUES edges")
        if ins[eid] > 1:
            out.append(f"{eid}: {ins[eid]} incoming CONTINUES edges")
    for b, a in edges:
        if b not in start or a not in start:
            out.append(f"edge {b}->{a} touches an episode that is not kept")
        elif (str(start[a]), a) > (str(start[b]), b):
            out.append(f"edge {b}->{a} runs against started_at order")
    want = expected_chain(kept)
    if edges != want and not out:
        out.append(
            f"chain is not the consecutive chain: {len(want - edges)} missing, "
            f"{len(edges - want)} extra"
        )
    return out


# ---------------------------------------------------------------------------
# Graph: reads and writes (the ONLY place Cypher lives; see CYPHER_SOURCES)
# ---------------------------------------------------------------------------


def _gd():
    # Looked up at CALL time so tests/conftest.py's write guard (which patches the
    # module attribute) is the one in force.
    from src.coordinator import graph_driver

    return graph_driver


def graph_episodes(drv, db: str, operator: str) -> list[dict[str, Any]]:
    return _gd().read(
        drv,
        """
        MATCH (e:Episode {operator_id: $operator_id})
        RETURN e.episode_id AS episode_id, e.session_id AS session_id,
               e.persona_key AS persona_key, e.started_at AS started_at,
               e.message_count AS message_count
        """,
        db,
        operator_id=operator,
    )


def graph_chain_edges(drv, db: str, operator: str) -> set[Edge]:
    rows = _gd().read(
        drv,
        """
        MATCH (b:Episode {operator_id: $operator_id})-[:CONTINUES]->(a:Episode {operator_id: $operator_id})
        RETURN b.episode_id AS b, a.episode_id AS a
        """,
        db,
        operator_id=operator,
    )
    return {(r["b"], r["a"]) for r in rows}


def graph_operators_with(drv, db: str, keys: Sequence[str]) -> list[str]:
    rows = _gd().read(
        drv,
        "MATCH (e:Episode) WHERE toLower(e.persona_key) IN $keys "
        "RETURN DISTINCT e.operator_id AS operator_id ORDER BY operator_id",
        db,
        keys=list(keys),
    )
    return [r["operator_id"] for r in rows if r["operator_id"]]


def graph_inventory(
    drv, db: str, keys: Sequence[str], operators: Sequence[str], purged_sessions: Sequence[str] = ()
) -> OrderedDict[str, int]:
    """Graph objects that would be deleted (or are merely reported), per kind."""
    gd = _gd()
    inv: OrderedDict[str, int] = OrderedDict()
    ops = list(operators)
    inv[":Episode of a deleted persona"] = sum(
        len(
            [
                e
                for e in graph_episodes(drv, db, op)
                if str(e["persona_key"] or "").lower() in set(keys)
            ]
        )
        for op in ops
    )
    touching = 0
    for op in ops:
        eps = graph_episodes(drv, db, op)
        gone = {e["episode_id"] for e in eps if str(e["persona_key"] or "").lower() in set(keys)}
        touching += len([1 for b, a in graph_chain_edges(drv, db, op) if b in gone or a in gone])
    inv["CONTINUES edges touching them (go with DETACH DELETE)"] = touching
    inv[":Fact with learned_by in the deleted set"] = gd.read(
        drv,
        "MATCH (f:Fact) WHERE toLower(f.learned_by) IN $keys RETURN count(f) AS n",
        db,
        keys=list(keys),
    )[0]["n"]
    inv[":Persona with persona_id in the deleted set"] = gd.read(
        drv,
        "MATCH (p:Persona) WHERE toLower(p.persona_id) IN $keys RETURN count(p) AS n",
        db,
        keys=list(keys),
    )[0]["n"]
    inv["nodes owned by those personas (HAS_* children, rules, proposals)"] = gd.read(
        drv,
        "MATCH (p:Persona)-[]->(c) WHERE toLower(p.persona_id) IN $keys "
        "WITH DISTINCT c RETURN count(c) AS n",
        db,
        keys=list(keys),
    )[0]["n"]
    inv["other nodes carrying persona_id in the set (not :Persona)"] = gd.read(
        drv,
        "MATCH (n) WHERE NOT n:Persona AND NOT (:Persona)-[]->(n) "
        "AND toLower(n.persona_id) IN $keys RETURN count(n) AS n",
        db,
        keys=list(keys),
    )[0]["n"]
    # report only -- never deleted
    inv["(reported, kept) :Fact sourced from a purged session"] = (
        gd.read(
            drv,
            "MATCH (f:Fact) WHERE f.source_session_id IN $sids RETURN count(f) AS n",
            db,
            sids=list(purged_sessions),
        )[0]["n"]
        if purged_sessions
        else 0
    )
    return inv


def graph_kept_counts(
    drv, db: str, operators: Sequence[str], keys: Sequence[str], kept: Sequence[str] = KEPT_KEYS
) -> dict[str, Any]:
    """Episodes per kept persona, and the totals the purge must not move."""
    out: dict[str, Any] = {"episodes": {}, "facts_total": 0}
    kept_l = {k.lower() for k in kept}
    for op in operators:
        for e in graph_episodes(drv, db, op):
            p = str(e["persona_key"] or "")
            if p.lower() in kept_l:
                out["episodes"][p] = out["episodes"].get(p, 0) + 1
    # Scoped to the operators in play and to facts the purge will not remove, so
    # a concurrent write by someone else (the live app, another test) cannot move it.
    out["facts_total"] = _gd().read(
        drv,
        "MATCH (f:Fact) WHERE f.operator_id IN $operators "
        "AND NOT toLower(coalesce(f.learned_by, '')) IN $keys RETURN count(f) AS n",
        db,
        operators=list(operators),
        keys=[k.lower() for k in keys],
    )[0]["n"]
    return out


def export_graph(
    drv, db: str, keys: Sequence[str], operators: Sequence[str], dest: pathlib.Path
) -> pathlib.Path:
    """JSON export of what is about to be deleted, plus the whole CONTINUES chain."""
    gd = _gd()
    dump: dict[str, Any] = {
        "exported_at": _dt.datetime.now(_dt.UTC).isoformat(),
        "keys": list(keys),
        "operators": {},
        "facts_learned_by_deleted": gd.read(
            drv,
            "MATCH (f:Fact) WHERE toLower(f.learned_by) IN $keys RETURN properties(f) AS props",
            db,
            keys=list(keys),
        ),
        "personas": gd.read(
            drv,
            "MATCH (p:Persona) WHERE toLower(p.persona_id) IN $keys "
            "OPTIONAL MATCH (p)-[r]->(c) RETURN properties(p) AS persona, type(r) AS rel, "
            "labels(c) AS child_labels, properties(c) AS child",
            db,
            keys=list(keys),
        ),
        "other_persona_nodes": gd.read(
            drv,
            "MATCH (n) WHERE NOT n:Persona AND toLower(n.persona_id) IN $keys "
            "RETURN labels(n) AS labels, properties(n) AS props",
            db,
            keys=list(keys),
        ),
    }
    for op in operators:
        dump["operators"][op] = {
            "deleted_episodes": gd.read(
                drv,
                "MATCH (e:Episode {operator_id: $operator_id}) WHERE toLower(e.persona_key) IN $keys "
                "RETURN properties(e) AS props",
                db,
                operator_id=op,
                keys=list(keys),
            ),
            "continues_edges_before": sorted([list(e) for e in graph_chain_edges(drv, db, op)]),
            "episodes_before": [
                {
                    "episode_id": e["episode_id"],
                    "started_at": e["started_at"],
                    "persona_key": e["persona_key"],
                }
                for e in graph_episodes(drv, db, op)
            ],
        }
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(dump, indent=2, default=str, sort_keys=True))
    os.chmod(dest, 0o600)
    return dest


def predict_chain(drv, db: str, keys: Sequence[str], operator: str) -> dict[str, int]:
    """Read-only: what the rebuild will do for one operator."""
    k = set(keys)
    eps = graph_episodes(drv, db, operator)
    kept = [
        (e["episode_id"], str(e["started_at"]))
        for e in eps
        if str(e["persona_key"] or "").lower() not in k
    ]
    kept_ids = {i for i, _ in kept}
    edges = {
        (b, a) for b, a in graph_chain_edges(drv, db, operator) if b in kept_ids and a in kept_ids
    }
    want, drop, add = plan_chain(kept, edges)
    naive = chain_violations(kept, edges | want)  # relink WITHOUT dropping stale edges
    return {
        "kept_episodes": len(kept),
        "edges_kept_between_kept": len(edges),
        "edges_after": len(want),
        "stale_edges_to_drop": len(drop),
        "edges_to_add": len(add),
        "violations_if_only_relinked": len(naive),
    }


def apply_graph(
    drv,
    db: str,
    keys: Sequence[str],
    operators: Sequence[str],
    kept_personas: Sequence[str] = KEPT_KEYS,
) -> dict[str, Any]:
    """Delete, rebuild the chain, assert the invariants. Per operator, explicitly."""
    from src.coordinator.repositories.episode_repository import EpisodeRepository

    if not operators:
        raise RuntimeError("apply_graph needs an explicit operator list; it never discovers one")
    gd = _gd()
    k = {x.lower() for x in keys}
    result: dict[str, Any] = {
        "episodes_deleted": 0,
        "stale_edges_dropped": 0,
        "edges_added": 0,
        "personas_deleted": 0,
        "facts_deleted": 0,
    }
    # A :Persona node owns identity and rule nodes that other code may share, so the purge
    # never cascades through one. Live count was 0 on 2026-11-29. Checked BEFORE any delete,
    # so a refusal leaves the graph untouched; a human decides what its out-neighbours are.
    np_ = gd.read(
        drv,
        "MATCH (p:Persona) WHERE toLower(p.persona_id) IN $keys RETURN count(p) AS n",
        db,
        keys=sorted(k),
    )
    if np_ and int(np_[0]["n"]):
        raise RuntimeError(
            f"{np_[0]['n']} :Persona node(s) exist for a deleted persona; refusing to "
            "cascade-delete them. Inspect their out-neighbours and delete by hand."
        )
    before = graph_kept_counts(drv, db, operators, keys, kept_personas)
    for op in operators:
        rows = gd.write(
            drv,
            """
            MATCH (e:Episode {operator_id: $operator_id}) WHERE toLower(e.persona_key) IN $keys
            WITH collect(e) AS es
            WITH es, size(es) AS n
            FOREACH (x IN es | DETACH DELETE x)
            RETURN n
            """,
            db,
            operator_id=op,
            keys=sorted(k),
        )
        result["episodes_deleted"] += int(rows[0]["n"]) if rows else 0

        eps = graph_episodes(drv, db, op)
        kept = [(e["episode_id"], str(e["started_at"])) for e in eps]
        edges = graph_chain_edges(drv, db, op)
        _want, drop, _add = plan_chain(kept, edges)
        for b, a in sorted(drop):
            gd.write(
                drv,
                "MATCH (b:Episode {episode_id: $b, operator_id: $operator_id})"
                "-[r:CONTINUES]->(a:Episode {episode_id: $a, operator_id: $operator_id}) DELETE r",
                db,
                operator_id=op,
                b=b,
                a=a,
            )
        result["stale_edges_dropped"] += len(drop)
        # The repository's own builder: MERGE on each consecutive pair, ordered by started_at.
        made = EpisodeRepository(drv, db).link_chronology(op)
        result["edges_added"] += made

        final_edges = graph_chain_edges(drv, db, op)
        bad = chain_violations(kept, final_edges)
        if bad:
            raise RuntimeError(f"CONTINUES chain invariants failed for {op}: {bad[:5]}")

    # Fact / persona nodes owned by the deleted personas (none expected; handled anyway).
    # One write per key, with the key passed as `pid`: tests/conftest.py's write guard
    # recognises that spelling and refuses any key that is not a scratch persona, so a
    # test can never reach a real persona's nodes through here.
    for name in ("facts_deleted", "personas_deleted", "other_persona_nodes_deleted"):
        result[name] = 0
    for key in sorted(k):
        f = gd.write(
            drv,
            "MATCH (f:Fact) WHERE toLower(f.learned_by) = $pid "
            "WITH collect(f) AS fs WITH fs, size(fs) AS n "
            "FOREACH (x IN fs | DETACH DELETE x) RETURN n",
            db,
            pid=key,
        )
        result["facts_deleted"] += int(f[0]["n"]) if f else 0
        o = gd.write(
            drv,
            "MATCH (n) WHERE NOT n:Persona AND toLower(n.persona_id) = $pid "
            "WITH collect(n) AS ns WITH ns, size(ns) AS n "
            "FOREACH (x IN ns | DETACH DELETE x) RETURN n",
            db,
            pid=key,
        )
        result["other_persona_nodes_deleted"] += int(o[0]["n"]) if o else 0

    after = graph_kept_counts(drv, db, operators, keys, kept_personas)
    if after != before:
        raise RuntimeError(f"kept-persona graph counts moved: before={before} after={after}")
    result["kept_before"], result["kept_after"] = before, after
    return result


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def _print_table(title: str, rows: dict[str, Any]) -> None:
    print(f"\n{title}")
    width = max([len(str(k)) for k in rows] + [10])
    for name, n in rows.items():
        print(f"  {str(name):<{width}}  {n}")


def _graph_driver():
    from src.coordinator.config import get_settings
    from src.coordinator.graph_driver import build_driver

    cfg = get_settings().graph
    if not cfg.enabled:
        return None, cfg
    return build_driver(cfg.base_url, cfg.username, cfg.password), cfg


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument(
        "--db", default=str(DEFAULT_DB), help="chats.db to purge (default: data/chats.db)"
    )
    ap.add_argument("--no-graph", action="store_true", help="skip Neo4j entirely")
    ap.add_argument(
        "--operator",
        action="append",
        default=[],
        help="restrict the graph part to this operator id (repeatable); "
        "default: every operator that has an episode of a deleted persona",
    )
    ap.add_argument("--apply", action="store_true", help="actually delete (default is a dry run)")
    ap.add_argument(
        "--expect", type=int, help="number of SESSIONS the dry run reported (required with --apply)"
    )
    ap.add_argument(
        "--expect-episodes",
        type=int,
        help="number of :Episode nodes the dry run reported (required with --apply "
        "unless --no-graph)",
    )
    ap.add_argument(
        "--memory-facts",
        choices=MEMORY_FACTS_CHOICES,
        help="owner decision, REQUIRED with --apply: memory_facts sourced from a purged session",
    )
    ap.add_argument(
        "--resonance",
        choices=RESONANCE_CHOICES,
        help="owner decision, REQUIRED with --apply: seeker_profiles.total_resonance",
    )
    ap.add_argument(
        "--backup-dir", help="where backups go (default: <db dir>/purge_personas_<UTC stamp>)"
    )
    a = ap.parse_args(argv)

    db = pathlib.Path(a.db)
    if not db.exists():
        print(f"could not determine: {db} does not exist", file=sys.stderr)
        return 2
    keys = deleted_keys_lower()

    if a.apply:
        missing = [
            n
            for n, v in (
                ("--expect", a.expect),
                ("--memory-facts", a.memory_facts),
                ("--resonance", a.resonance),
            )
            if v is None
        ]
        if not a.no_graph and a.expect_episodes is None:
            missing.append("--expect-episodes")
        if missing:
            print(
                f"REFUSING: --apply requires {', '.join(missing)} (no defaults: these are "
                f"owner decisions / dry-run counts)",
                file=sys.stderr,
            )
            return 1

    ro = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        inv = sqlite_inventory(ro, keys)
        uncovered = schema_audit(ro)
        res = resonance_effect(ro, keys)
        info = report_only_sqlite(ro, keys)
        sessions = purged_session_ids(ro, keys)
        kept_before = kept_snapshot(ro)
        pre_orphans = len(fk_violations(ro))
    finally:
        ro.close()

    print(f"=== purge deleted personas ({'APPLY' if a.apply else 'DRY RUN'}) ===")
    print(f"  database : {db}")
    print(
        f"  keys     : {', '.join(DELETED_KEYS)}  (+ aliases {', '.join(ALIAS_KEYS)}; case-insensitive)"
    )
    _print_table("SQLite: rows that would be deleted", inv)
    if uncovered:
        print(
            "\n  SCHEMA AUDIT: tables with a persona/session-shaped column this script does NOT handle:"
        )
        for u in uncovered:
            print(f"    UNCOVERED {u}")
    else:
        print("\n  schema audit: every persona/session-keyed table is handled")
    _print_table("SQLite: reported, not changed by the script", info)

    print(
        f"\n  pre-existing foreign-key orphans (NOT touched, not the deleted personas' rows): {pre_orphans}"
    )
    print("\nOwner decision --memory-facts:")
    n_mf = inv["memory_facts (sourced from a purged session)"]
    print(f"  keep    {n_mf} row(s) stay; source_session_id then points at a deleted session")
    print(f"  delete  {n_mf} row(s) removed")
    print("\nOwner decision --resonance:")
    print(
        f"  keep-total  {res['users']} user(s) keep totals that exceed their remaining "
        f"resonance_log by {res['keep_total_excess']} point(s) in all; ranks untouched"
    )
    print(
        f"  recompute   {res['users']} user(s) lose {res['points']} point(s) in all; "
        f"rank changes: {res['rank_changes'] or 'none'}"
    )

    # ---- graph ----
    drv, cfg = (None, None)
    graph_inv: dict[str, int] | None = None
    operators: list[str] = []
    if not a.no_graph:
        try:
            drv, cfg = _graph_driver()
        except Exception as e:  # noqa: BLE001
            print(f"could not determine: graph driver failed ({type(e).__name__})", file=sys.stderr)
            return 2
        if drv is None:
            print(
                "could not determine: GRAPH_ENABLED is false (use --no-graph to skip it)",
                file=sys.stderr,
            )
            return 2
        try:
            operators = list(a.operator) or graph_operators_with(drv, cfg.database, keys)
            graph_inv = graph_inventory(drv, cfg.database, keys, operators, sessions)
            _print_table(
                f"Neo4j: objects that would be deleted (operators: {len(operators)})", graph_inv
            )
            for op in operators:
                _print_table(
                    f"Neo4j: CONTINUES rebuild for operator #{operators.index(op) + 1}",
                    predict_chain(drv, cfg.database, keys, op),
                )
            graph_kept = graph_kept_counts(drv, cfg.database, operators, keys)
            print(
                f"\nNeo4j kept-persona episodes (must be unchanged): {graph_kept['episodes']}; "
                f":Fact total {graph_kept['facts_total']}"
            )
        except Exception as e:  # noqa: BLE001
            print(
                f"could not determine: graph read failed ({type(e).__name__}: {str(e)[:120]})",
                file=sys.stderr,
            )
            return 2

    print("\nSQLite kept-persona counts (must be unchanged):")
    for key, row in kept_before.items():
        print(f"  {key:<16} " + ", ".join(f"{t}={n}" for t, n in row.items() if n))

    if not a.apply:
        print(
            "\nDRY RUN - nothing written. Re-run with --apply --expect "
            f"{inv['chat_sessions']}"
            + (
                f" --expect-episodes {graph_inv[':Episode of a deleted persona']}"
                if graph_inv
                else ""
            )
            + " --memory-facts keep|delete --resonance keep-total|recompute"
        )
        print("ORDER: apply BEFORE merging/kickstarting the new code (see the module docstring).")
        if drv:
            drv.close()
        return 0

    # ---- apply ----
    phase = "setup"
    try:
        if uncovered:
            print("REFUSING: the schema audit found uncovered tables (above).", file=sys.stderr)
            return 1
        if inv["chat_sessions"] != a.expect:
            print(
                f"REFUSING: --expect {a.expect} but the dry run counts {inv['chat_sessions']} session(s)",
                file=sys.stderr,
            )
            return 1
        if (
            graph_inv is not None
            and graph_inv[":Episode of a deleted persona"] != a.expect_episodes
        ):
            print(
                f"REFUSING: --expect-episodes {a.expect_episodes} but the graph holds "
                f"{graph_inv[':Episode of a deleted persona']}",
                file=sys.stderr,
            )
            return 1

        stamp = _dt.datetime.now(_dt.UTC).strftime("%Y%m%dT%H%M%SZ")
        bdir = pathlib.Path(a.backup_dir) if a.backup_dir else db.parent / f"purge_personas_{stamp}"
        sq_backup = backup_sqlite(db, bdir / f"{db.name}.pre-persona-purge")
        print(f"\nbackup: {sq_backup}")
        if drv:
            gj = export_graph(drv, cfg.database, keys, operators, bdir / "graph_nodes_edges.json")
            print(f"backup: {gj}")

        phase = "sqlite"
        out = apply_sqlite(
            db, keys, memory_facts=a.memory_facts, resonance=a.resonance, expect_sessions=a.expect
        )
        _print_table("SQLite: deleted", out["deleted"])
        print(
            f"  foreign-key orphans before the purge (unchanged by it): {out['preexisting_orphans']}"
        )
        print(f"  seeker_profiles recomputed: {out['resonance_profiles_updated']}")
        print(f"  kept-persona counts unchanged: {out['kept_before'] == out['kept_after']}")
        if drv:
            phase = "graph"
            g = apply_graph(drv, cfg.database, keys, operators)
            _print_table(
                "Neo4j: applied", {k: v for k, v in g.items() if not k.startswith("kept_")}
            )
            print(f"  kept-persona graph counts unchanged: {g['kept_before'] == g['kept_after']}")
        print("\nAPPLIED. Now merge, then kickstart com.nephilim.backend.")
        return 0
    except Exception as e:  # noqa: BLE001
        if phase == "graph":
            ops = " ".join(f"--operator {o}" for o in sorted(operators)) or "--operator <id>"
            print(
                f"FAILED in the GRAPH phase: {type(e).__name__}: {e}\n"
                "SQLite is ALREADY COMMITTED (the purged sessions are gone); the graph is "
                "partly or not at all purged. Backups above are intact. To finish the graph "
                "part, re-run the dry run, then:\n"
                f"  purge_personas.py --apply --expect 0 --expect-episodes <dry-run count> "
                f"{ops} --memory-facts {a.memory_facts} --resonance {a.resonance}",
                file=sys.stderr,
            )
        else:
            print(
                f"FAILED before or during the SQLite phase ({phase}); SQLite rolled back and "
                f"nothing was deleted. Backups above are intact: {type(e).__name__}: {e}",
                file=sys.stderr,
            )
        return 1
    finally:
        if drv:
            drv.close()


if __name__ == "__main__":
    raise SystemExit(main())
