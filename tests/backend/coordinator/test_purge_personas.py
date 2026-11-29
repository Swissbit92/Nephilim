"""`scripts/utils/purge_personas.py` -- the data half of deleting a persona.

Two groups. The SQLite and pure-planning tests run in the normal suite against a
throwaway database built from the real migrations. The GRAPH tests need Neo4j and run
via `scripts/checks/graph_tests.sh` (they are registered in its MODULES list); every
write they make carries a scratch operator / persona name starting with `_`, which is
what `tests/conftest.py`'s write guard enforces. `apply_graph` is handed explicit
operators and explicit keys, so a test can never match a real one.

What is pinned:
  * the dry run writes nothing and counts every store;
  * `--apply` is refused without `--expect`, the two owner flags, or on a mismatch;
  * a schema the script does not know about refuses `--apply`;
  * everything is ONE transaction: a failed assertion leaves the database untouched;
  * kept personas are byte-for-byte untouched; the purge creates no orphan;
  * both owner choices do exactly what the dry run says;
  * the CONTINUES chain over the kept episodes is one ordered chain afterwards, even
    when the chain was already stale before the purge (as the live one is).
"""

from __future__ import annotations

import hashlib
import importlib.util
import os
import sqlite3
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[3]
_spec = importlib.util.spec_from_file_location(
    "purge_personas", ROOT / "scripts/utils/purge_personas.py"
)
pp = importlib.util.module_from_spec(_spec)
sys.modules["purge_personas"] = pp
_spec.loader.exec_module(pp)

GONE = ["nephilim_nyx", "Gojo", "nephilim_gojo"]


# --------------------------------------------------------------------------
# a throwaway database built from the real migrations
# --------------------------------------------------------------------------


@pytest.fixture
def db(tmp_path, monkeypatch) -> Path:
    path = tmp_path / "chats.db"
    monkeypatch.setenv("COORDINATOR_DB_PATH", str(path))
    monkeypatch.chdir(ROOT)
    from alembic.config import Config

    from alembic import command

    command.upgrade(Config(str(ROOT / "alembic.ini")), "head")
    from src.coordinator.repositories.wallet_flow_repository import WalletFlowRepository

    WalletFlowRepository(str(path))  # creates wallet_flow_state, which has no migration
    con = sqlite3.connect(path)
    con.execute("PRAGMA foreign_keys=ON")
    now = "2026-01-01T00:00:00"

    def run(sql, *a):
        con.execute(sql, a)

    for uid, total, rank in (("u1", 150, "Acolyte"), ("u2", 20, "Initiate")):
        run("INSERT INTO user_profiles VALUES (?,?,?,?)", uid, now, now, "{}")
        run(
            "INSERT INTO seeker_profiles (user_id, rank_name, total_resonance, created_at, updated_at)"
            " VALUES (?,?,?,?,?)",
            uid,
            rank,
            total,
            now,
            now,
        )
    sessions = {
        "k_gwen": "gwen",
        "k_eeva": "nephilim_eeva",
        "d_nyx1": "nephilim_nyx",
        "d_nyx2": "nephilim_nyx",
        "d_gojo": "Gojo",
    }
    for sid, persona in sessions.items():
        run("INSERT INTO chat_sessions VALUES (?,?,?,?,?)", sid, persona, "t", now, now)
        for i in range(2):
            run(
                "INSERT INTO messages (id, session_id, role, content, timestamp) VALUES (?,?,?,?,?)",
                f"{sid}-m{i}",
                sid,
                "user",
                "x",
                now,
            )
        run("INSERT INTO user_sessions VALUES (?,?,?)", "u1", sid, now)
        run("INSERT INTO emotional_states (session_id) VALUES (?)", sid)
    run(
        "INSERT INTO conversation_summaries (session_id, message_range, summary_text, created_at)"
        " VALUES (?,?,?,?)",
        "d_nyx1",
        "1-2",
        "s",
        now,
    )
    run(
        "INSERT INTO conversation_summaries (session_id, message_range, summary_text, created_at)"
        " VALUES (?,?,?,?)",
        "k_gwen",
        "1-2",
        "s",
        now,
    )
    run("INSERT INTO session_notes VALUES (?,?,?)", "d_nyx1", "n", now)
    run("INSERT INTO session_media_dirs VALUES (?,?,?)", "d_nyx1", "media/d_nyx1", now)
    run("INSERT INTO session_media_dirs VALUES (?,?,?)", "k_gwen", "media/k_gwen", now)
    run(
        "INSERT INTO image_jobs (id, session_id, persona_key, prompt, created_at) VALUES (?,?,?,?,?)",
        "j1",
        "d_nyx2",
        "nephilim_nyx",
        "p",
        now,
    )
    run(
        "INSERT INTO image_jobs (id, session_id, persona_key, prompt, created_at) VALUES (?,?,?,?,?)",
        "j2",
        "k_gwen",
        "gwen",
        "p",
        now,
    )
    run(
        "INSERT INTO wallet_flow_state (session_id, step, user_id, updated_at) VALUES (?,?,?,?)",
        "d_nyx1",
        "x",
        "u1",
        now,
    )
    run(
        "INSERT INTO wallet_flow_state (session_id, step, user_id, updated_at) VALUES (?,?,?,?)",
        "k_eeva",
        "x",
        "u1",
        now,
    )
    for persona in ("nephilim_eeva", "nephilim_nyx", "nephilim_gojo"):  # the last never had a card
        run(
            "INSERT INTO persona_affinity (user_id, persona_key, created_at, updated_at) VALUES (?,?,?,?)",
            "u1",
            persona,
            now,
            now,
        )
    for uid, persona, amount in (
        ("u1", "nephilim_eeva", 40),
        ("u1", "nephilim_nyx", 70),
        ("u1", "nephilim_gojo", 10),
        ("u2", "NEPHILIM_NYX", 5),
    ):
        run(
            "INSERT INTO resonance_log (user_id, amount, reason, persona_key, timestamp) VALUES (?,?,?,?,?)",
            uid,
            amount,
            "r",
            persona,
            now,
        )
    run(
        "INSERT INTO unlocked_lore (user_id, persona_key, fragment_id, unlocked_at) VALUES (?,?,?,?)",
        "u1",
        "nephilim_eeva",
        "f1",
        now,
    )
    run(
        "INSERT INTO unlocked_lore (user_id, persona_key, fragment_id, unlocked_at) VALUES (?,?,?,?)",
        "u1",
        "nephilim_nyx",
        "f1",
        now,
    )
    run(
        "INSERT INTO memory_entities (entity_id, user_id, name, entity_type, created_at, updated_at)"
        " VALUES (?,?,?,?,?,?)",
        "e1",
        "u1",
        "n",
        "person",
        now,
        now,
    )
    for fid, src in ((1, "d_nyx1"), (2, "k_gwen"), (3, None)):
        run(
            "INSERT INTO memory_facts (id, user_id, subject_id, predicate, object, valid_from,"
            " source_session_id, created_at) VALUES (?,?,?,?,?,?,?,?)",
            fid,
            "u1",
            "e1",
            "p",
            "o",
            now,
            src,
            now,
        )
    con.commit()
    con.close()
    return path


def counts(path: Path) -> dict:
    con = sqlite3.connect(path)
    try:
        return pp.whole_table_counts(con)
    finally:
        con.close()


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def keys():
    return pp.deleted_keys_lower()


def run_main(db: Path, tmp_path: Path, *extra: str) -> int:
    return pp.main(["--db", str(db), "--no-graph", "--backup-dir", str(tmp_path / "bk"), *extra])


APPLY = ["--apply", "--expect", "3", "--memory-facts", "keep", "--resonance", "keep-total"]


# --------------------------------------------------------------------------
# the dry run
# --------------------------------------------------------------------------


class TestDryRun:
    def test_it_counts_every_store(self, db):
        con = sqlite3.connect(db)
        inv = pp.sqlite_inventory(con, keys())
        con.close()
        assert inv["chat_sessions"] == 3
        assert inv["messages"] == 6
        assert inv["user_sessions"] == 3
        assert inv["emotional_states"] == 3
        assert inv["conversation_summaries"] == 1
        assert inv["session_notes"] == 1
        assert inv["session_media_dirs"] == 1
        assert inv["image_jobs"] == 1
        assert inv["wallet_flow_state"] == 1
        assert inv["persona_affinity"] == 2  # nyx + the card-less `nephilim_gojo`
        assert inv["resonance_log"] == 3  # nyx, card-less gojo, and NEPHILIM_NYX (case-insensitive)
        assert inv["unlocked_lore"] == 1
        assert inv["memory_facts (sourced from a purged session)"] == 1

    def test_it_writes_nothing(self, db, tmp_path, capsys):
        before = digest(db)
        assert run_main(db, tmp_path) == 0
        assert digest(db) == before
        assert not (tmp_path / "bk").exists()
        out = capsys.readouterr().out
        assert "DRY RUN" in out and "--expect 3" in out

    def test_it_prints_both_owner_decisions_with_their_effect(self, db, tmp_path, capsys):
        run_main(db, tmp_path)
        out = capsys.readouterr().out
        assert "--memory-facts" in out and "--resonance" in out
        # u1 has 80 deleted points (70+10), u2 has 5
        assert "lose 85 point(s)" in out
        assert "Acolyte -> Initiate" in out

    def test_resonance_effect(self, db):
        con = sqlite3.connect(db)
        eff = pp.resonance_effect(con, keys())
        con.close()
        assert eff["users"] == 2 and eff["points"] == 85
        assert eff["rank_changes"] == {"Acolyte -> Initiate": 1}


# --------------------------------------------------------------------------
# refusals
# --------------------------------------------------------------------------


class TestApplyRefuses:
    @pytest.mark.parametrize(
        "drop",
        [("--expect", "3"), ("--memory-facts", "keep"), ("--resonance", "keep-total")],
    )
    def test_each_required_flag_has_no_default(self, db, tmp_path, drop, capsys):
        args = list(APPLY)
        i = args.index(drop[0])
        del args[i : i + 2]
        before = digest(db)
        assert run_main(db, tmp_path, *args) == 1
        assert digest(db) == before
        assert drop[0] in capsys.readouterr().err

    def test_a_wrong_expect_refuses_before_any_write(self, db, tmp_path):
        before = digest(db)
        args = [a if a != "3" else "4" for a in APPLY]
        assert run_main(db, tmp_path, *args) == 1
        assert digest(db) == before

    def test_the_owner_flags_only_accept_their_choices(self, db, tmp_path):
        with pytest.raises(SystemExit):
            run_main(
                db,
                tmp_path,
                "--apply",
                "--expect",
                "3",
                "--memory-facts",
                "maybe",
                "--resonance",
                "keep-total",
            )

    def test_a_table_the_script_does_not_know_refuses_apply(self, db, tmp_path, capsys):
        con = sqlite3.connect(db)
        con.execute("CREATE TABLE rogue (id INTEGER, persona_key TEXT)")
        con.commit()
        con.close()
        before = digest(db)
        assert run_main(db, tmp_path, *APPLY) == 1
        assert digest(db) == before
        assert "UNCOVERED rogue(persona_key)" in capsys.readouterr().out

    def test_the_real_schema_has_no_uncovered_table(self, db):
        con = sqlite3.connect(db)
        assert pp.schema_audit(con) == []
        con.close()


# --------------------------------------------------------------------------
# apply
# --------------------------------------------------------------------------


def kept_rows(path: Path) -> dict:
    con = sqlite3.connect(path)
    try:
        return pp.kept_snapshot(con)
    finally:
        con.close()


class TestApply:
    def test_keep_and_keep_total(self, db, tmp_path):
        kept_before = kept_rows(db)
        assert run_main(db, tmp_path, *APPLY) == 0
        con = sqlite3.connect(db)
        con.execute("PRAGMA foreign_keys=ON")
        try:
            assert [
                r[0] for r in con.execute("SELECT persona_key FROM chat_sessions ORDER BY 1")
            ] == ["gwen", "nephilim_eeva"]
            inv = pp.sqlite_inventory(con, keys())
            assert {k: v for k, v in inv.items() if not k.startswith("memory_facts")} == {
                k: 0 for k in inv if not k.startswith("memory_facts")
            }
            assert list(con.execute("PRAGMA foreign_key_check")) == []
            # keep: the fact stays, pointing at a session that is gone
            assert con.execute("SELECT count(*) FROM memory_facts").fetchone()[0] == 3
            # keep-total: totals and ranks are untouched
            assert dict(con.execute("SELECT user_id, total_resonance FROM seeker_profiles")) == {
                "u1": 150,
                "u2": 20,
            }
            assert (
                dict(con.execute("SELECT user_id, rank_name FROM seeker_profiles"))["u1"]
                == "Acolyte"
            )
        finally:
            con.close()
        assert kept_rows(db) == kept_before

    def test_delete_and_recompute(self, db, tmp_path):
        assert (
            run_main(
                db,
                tmp_path,
                "--apply",
                "--expect",
                "3",
                "--memory-facts",
                "delete",
                "--resonance",
                "recompute",
            )
            == 0
        )
        con = sqlite3.connect(db)
        try:
            assert sorted(r[0] for r in con.execute("SELECT id FROM memory_facts")) == [2, 3]
            totals = dict(con.execute("SELECT user_id, total_resonance FROM seeker_profiles"))
            ranks = dict(con.execute("SELECT user_id, rank_name FROM seeker_profiles"))
            assert totals == {"u1": 70, "u2": 15}  # 150-80, 20-5
            assert ranks == {
                "u1": "Initiate",
                "u2": "Initiate",
            }  # a rank can drop; the dry run said so
            # the kept personas' own resonance rows are still there
            assert con.execute(
                "SELECT amount FROM resonance_log WHERE persona_key='nephilim_eeva'"
            ).fetchall() == [(40,)]
        finally:
            con.close()

    def test_a_backup_is_taken_first_and_is_whole(self, db, tmp_path):
        before = counts(db)
        run_main(db, tmp_path, *APPLY)
        backup = tmp_path / "bk" / f"{db.name}.pre-persona-purge"
        assert backup.exists()
        assert counts(backup) == before  # the pre-purge state, not the post
        assert counts(db) != before

    def test_an_alias_that_never_had_a_card_is_purged_too(self, db, tmp_path):
        run_main(db, tmp_path, *APPLY)
        con = sqlite3.connect(db)
        left = con.execute(
            "SELECT count(*) FROM persona_affinity WHERE persona_key = 'nephilim_gojo'"
        ).fetchone()[0]
        con.close()
        assert left == 0

    def test_a_pre_existing_orphan_is_not_the_purges_to_delete_but_it_creates_none(
        self, db, tmp_path
    ):
        con = sqlite3.connect(db)  # foreign keys OFF: this is how the live 129 got there
        con.execute(
            "INSERT INTO user_sessions VALUES ('u1', 'ghost-session', '2026-01-01T00:00:00')"
        )
        con.commit()
        con.close()
        assert run_main(db, tmp_path, *APPLY) == 0
        con = sqlite3.connect(db)
        assert (
            con.execute(
                "SELECT count(*) FROM user_sessions WHERE session_id='ghost-session'"
            ).fetchone()[0]
            == 1
        )
        con.close()

    def test_one_transaction_a_failed_assertion_changes_nothing(self, db, tmp_path):
        """Booby-trap: deleting a session also deletes a KEPT row. The kept-count
        assertion must catch it and ROLL BACK every earlier statement."""
        con = sqlite3.connect(db)
        con.execute(
            "CREATE TRIGGER sabotage AFTER DELETE ON chat_sessions BEGIN "
            "DELETE FROM persona_affinity WHERE persona_key = 'nephilim_eeva'; END"
        )
        con.commit()
        con.close()
        before = counts(db)
        rc = run_main(db, tmp_path, *APPLY)
        assert rc == 1
        assert counts(db) == before, "a failed purge must leave the database exactly as it was"

    def test_it_is_idempotent_in_effect_a_second_run_refuses_on_expect(self, db, tmp_path):
        assert run_main(db, tmp_path, *APPLY) == 0
        assert run_main(db, tmp_path, *APPLY) == 1  # 0 sessions left, --expect 3 no longer true


# --------------------------------------------------------------------------
# chain planning (pure; no graph)
# --------------------------------------------------------------------------


def eps(*pairs):
    return [(i, f"2026-01-01T00:00:{n:02d}") for i, n in pairs]


class TestChainPlanning:
    def test_the_expected_chain_is_consecutive_and_newer_points_at_older(self):
        kept = eps(("a", 1), ("b", 2), ("c", 3))
        assert pp.expected_chain(kept) == {("b", "a"), ("c", "b")}

    def test_ties_break_on_the_id_like_link_chronology_does(self):
        kept = [("b", "2026-01-01T00:00:01"), ("a", "2026-01-01T00:00:01")]
        assert pp.order_episodes(kept) == ["a", "b"]

    def test_deleting_a_middle_episode_needs_a_bridge_edge(self):
        kept = eps(("a", 1), ("c", 3))
        want, drop, add = pp.plan_chain(kept, set())
        assert want == add == {("c", "a")} and drop == set()

    def test_a_stale_edge_is_dropped_so_the_invariants_can_hold(self):
        kept = eps(("a", 1), ("b", 2), ("c", 3))
        stale = {("b", "a"), ("c", "a")}  # c has TWO predecessors once relinked
        _w, drop, add = pp.plan_chain(kept, stale)
        assert drop == {("c", "a")} and add == {("c", "b")}
        assert pp.chain_violations(kept, stale | add)  # relinking alone would leave a violation
        assert pp.chain_violations(kept, (stale - drop) | add) == []

    def test_violations_name_what_is_wrong(self):
        kept = eps(("a", 1), ("b", 2), ("c", 3))
        assert any("2 outgoing" in v for v in pp.chain_violations(kept, {("c", "a"), ("c", "b")}))
        assert any("against started_at" in v for v in pp.chain_violations(kept, {("a", "b")}))
        assert any("not kept" in v for v in pp.chain_violations(kept, {("c", "zzz")}))
        assert any("missing" in v for v in pp.chain_violations(kept, {("b", "a")}))

    def test_rank_for_matches_the_repository_rule(self):
        from src.coordinator.repositories.seeker_progression_repository import RANK_THRESHOLDS

        repo_rank = {}
        for total in (0, 99, 100, 499, 500, 2000, 10000):
            expect = "Initiate"
            for name, t in RANK_THRESHOLDS.items():
                if total >= t:
                    expect = name
            repo_rank[total] = expect
            assert pp.rank_for(total, RANK_THRESHOLDS) == expect


# --------------------------------------------------------------------------
# graph (needs Neo4j: run via scripts/checks/graph_tests.sh)
# --------------------------------------------------------------------------

needs_graph = pytest.mark.skipif(
    not os.getenv("NEO4J_BASE_URL"),
    reason="needs NEO4J_BASE_URL -- run via scripts/checks/graph_tests.sh",
)

OP = "_purge_scratch"
OP2 = "_purge_scratch_other"
GONE_A, GONE_B, KEPT = "_purge_gone_a", "_purge_gone_b", "_purge_kept"


@pytest.fixture()
def graph():
    from src.coordinator.graph_driver import build_driver, write
    from src.coordinator.repositories.episode_repository import EpisodeRepository

    drv = build_driver(
        os.environ["NEO4J_BASE_URL"], os.getenv("NEO4J_USER", "neo4j"), os.environ["NEO4J_PASSWORD"]
    )
    dbname = os.getenv("NEO4J_DATABASE", "neo4j")
    repo = EpisodeRepository(drv, dbname)
    repo.ensure_schema()

    def wipe():
        for op in (OP, OP2):
            write(
                drv,
                "MATCH (e:Episode {operator_id: $operator_id}) DETACH DELETE e",
                dbname,
                operator_id=op,
            )
            write(
                drv,
                "MATCH (f:Fact {operator_id: $operator_id}) DETACH DELETE f",
                dbname,
                operator_id=op,
            )
        for pid in (GONE_A, GONE_B, KEPT):
            write(drv, "MATCH (n {persona_id: $pid}) DETACH DELETE n", dbname, pid=pid)
            write(drv, "MATCH (p:Persona {persona_id: $pid}) DETACH DELETE p", dbname, pid=pid)

    wipe()
    yield drv, dbname, repo
    wipe()
    drv.close()


def make_episodes(repo, op, plan):
    """plan: [(session, persona, second)] -> episode ids, in plan order."""
    ids = []
    for sid, persona, sec in plan:
        ids.append(
            repo.record_episode(
                op,
                sid,
                started_at=f"2026-01-01T00:00:{sec:02d}",
                message_count=2,
                persona_key=persona,
            )
        )
    return ids


@needs_graph
class TestGraphPurge:
    PLAN = [
        ("s1", KEPT, 1),
        ("s2", GONE_A, 2),
        ("s3", KEPT, 3),
        ("s4", GONE_B, 4),
        ("s5", GONE_A, 5),
        ("s6", KEPT, 6),
    ]

    def test_dry_run_inventory_is_read_only_and_exact(self, graph):
        from src.coordinator.graph_driver import write

        drv, db, repo = graph
        make_episodes(repo, OP, self.PLAN)
        repo.link_chronology(OP)
        write(
            drv,
            "CREATE (:Fact {fact_id: $f, operator_id: $operator_id, learned_by: $lb})",
            db,
            f="_f1",
            operator_id=OP,
            lb=GONE_A,
        )
        inv = pp.graph_inventory(drv, db, [GONE_A, GONE_B], [OP], ["s2"])
        assert inv[":Episode of a deleted persona"] == 3
        assert (
            inv["CONTINUES edges touching them (go with DETACH DELETE)"] == 5
        )  # a 6-chain has 5 edges; all touch
        assert inv[":Fact with learned_by in the deleted set"] == 1
        assert len(pp.graph_episodes(drv, db, OP)) == 6, "a dry run must not delete"

    def test_the_chain_prediction_matches_what_apply_then_does(self, graph):
        drv, db, repo = graph
        make_episodes(repo, OP, self.PLAN)
        repo.link_chronology(OP)
        pred = pp.predict_chain(drv, db, [GONE_A, GONE_B], OP)
        assert pred["kept_episodes"] == 3 and pred["edges_after"] == 2
        assert pred["edges_to_add"] == 2 and pred["stale_edges_to_drop"] == 0

    def test_apply_deletes_relinks_and_leaves_one_ordered_chain(self, graph):
        drv, db, repo = graph
        ids = make_episodes(repo, OP, self.PLAN)
        repo.link_chronology(OP)
        res = pp.apply_graph(drv, db, [GONE_A, GONE_B], [OP], kept_personas=(KEPT,))
        assert res["episodes_deleted"] == 3
        left = pp.graph_episodes(drv, db, OP)
        assert sorted(e["session_id"] for e in left) == ["s1", "s3", "s6"]
        assert {e["persona_key"] for e in left} == {KEPT}
        kept = [(e["episode_id"], str(e["started_at"])) for e in left]
        edges = pp.graph_chain_edges(drv, db, OP)
        assert pp.chain_violations(kept, edges) == []
        assert edges == {(ids[2], ids[0]), (ids[5], ids[2])}  # s3->s1 and s6->s3

    def test_a_stale_chain_is_repaired_not_just_relinked(self, graph):
        """The live chain is ALREADY stale (extra and missing edges), so a bare
        `link_chronology` after the delete would leave an episode with two
        predecessors. This is the case that makes the cleanup step necessary."""
        from src.coordinator.graph_driver import write

        drv, db, repo = graph
        ids = make_episodes(repo, OP, self.PLAN)
        repo.link_chronology(OP)
        # a stale extra edge between two KEPT episodes, and one missing edge
        write(
            drv,
            "MATCH (a:Episode {episode_id: $a, operator_id: $operator_id}) "
            "MATCH (b:Episode {episode_id: $b, operator_id: $operator_id}) MERGE (b)-[:CONTINUES]->(a)",
            db,
            operator_id=OP,
            a=ids[0],
            b=ids[5],
        )
        write(
            drv,
            "MATCH (b:Episode {episode_id: $b, operator_id: $operator_id})-[r:CONTINUES]->() DELETE r",
            db,
            operator_id=OP,
            b=ids[2],
        )
        pred = pp.predict_chain(drv, db, [GONE_A, GONE_B], OP)
        assert pred["stale_edges_to_drop"] >= 1 and pred["violations_if_only_relinked"] >= 1
        res = pp.apply_graph(drv, db, [GONE_A, GONE_B], [OP], kept_personas=(KEPT,))
        assert res["stale_edges_dropped"] >= 1
        kept = [(e["episode_id"], str(e["started_at"])) for e in pp.graph_episodes(drv, db, OP)]
        assert pp.chain_violations(kept, pp.graph_chain_edges(drv, db, OP)) == []

    def test_another_operators_episodes_are_never_touched(self, graph):
        drv, db, repo = graph
        make_episodes(repo, OP, self.PLAN)
        make_episodes(repo, OP2, [("t1", GONE_A, 1), ("t2", KEPT, 2)])
        repo.link_chronology(OP)
        repo.link_chronology(OP2)
        pp.apply_graph(drv, db, [GONE_A, GONE_B], [OP], kept_personas=(KEPT,))
        assert len(pp.graph_episodes(drv, db, OP2)) == 2, "OP2 was not named, so it is not touched"

    def test_apply_needs_explicit_operators(self, graph):
        drv, db, _repo = graph
        with pytest.raises(RuntimeError, match="explicit operator"):
            pp.apply_graph(drv, db, [GONE_A], [])

    def test_facts_of_a_deleted_persona_go_and_kept_ones_stay(self, graph):
        from src.coordinator.graph_driver import write

        drv, db, repo = graph
        make_episodes(repo, OP, self.PLAN)
        repo.link_chronology(OP)
        for fid, lb in (("_f1", GONE_A), ("_f2", KEPT), ("_f3", None)):
            write(
                drv,
                "CREATE (:Fact {fact_id: $f, operator_id: $operator_id, learned_by: $lb})",
                db,
                f=fid,
                operator_id=OP,
                lb=lb,
            )
        write(
            drv,
            "CREATE (p:Persona {persona_id: $pid})-[:HAS_TRAIT]->(:Trait {persona_id: $pid, name: 'y'})",
            db,
            pid=KEPT,
        )
        res = pp.apply_graph(drv, db, [GONE_A, GONE_B], [OP], kept_personas=(KEPT,))
        assert res["facts_deleted"] == 1 and res["personas_deleted"] == 0
        from src.coordinator.graph_driver import read

        assert read(
            drv, "MATCH (f:Fact {operator_id: $o}) RETURN f.fact_id AS id ORDER BY id", db, o=OP
        ) == [{"id": "_f2"}, {"id": "_f3"}]
        assert (
            read(drv, "MATCH (p:Persona {persona_id: $p}) RETURN count(p) AS n", db, p=KEPT)[0]["n"]
            == 1
        )

    def test_a_deleted_persona_node_is_refused_before_any_delete(self, graph):
        from src.coordinator.graph_driver import write

        drv, db, repo = graph
        make_episodes(repo, OP, self.PLAN)
        repo.link_chronology(OP)
        write(
            drv,
            "CREATE (p:Persona {persona_id: $pid})-[:HAS_TRAIT]->(:Trait {persona_id: $pid, name: 'x'})",
            db,
            pid=GONE_A,
        )
        from src.coordinator.graph_driver import read

        n_ep = read(drv, "MATCH (e:Episode {operator_id: $o}) RETURN count(e) AS n", db, o=OP)
        with pytest.raises(RuntimeError, match="refusing to cascade-delete"):
            pp.apply_graph(drv, db, [GONE_A, GONE_B], [OP], kept_personas=(KEPT,))
        assert read(drv, "MATCH (e:Episode {operator_id: $o}) RETURN count(e) AS n", db, o=OP) == n_ep
        assert (
            read(drv, "MATCH (t:Trait {persona_id: $p}) RETURN count(t) AS n", db, p=GONE_A)[0]["n"]
            == 1
        )

    def test_the_export_holds_what_is_about_to_be_deleted(self, graph, tmp_path):
        import json

        drv, db, repo = graph
        make_episodes(repo, OP, self.PLAN)
        repo.link_chronology(OP)
        out = pp.export_graph(drv, db, [GONE_A, GONE_B], [OP], tmp_path / "g.json")
        dump = json.loads(out.read_text())
        assert len(dump["operators"][OP]["deleted_episodes"]) == 3
        assert len(dump["operators"][OP]["continues_edges_before"]) == 5
        assert oct(out.stat().st_mode & 0o777) == "0o600"

    def test_the_write_guard_refuses_a_real_persona_key(self, graph):
        """The apply path passes each key as `pid`, which tests/conftest.py's guard
        recognises -- so a test (or a typo) naming a REAL persona cannot reach it."""
        drv, db, _repo = graph
        with pytest.raises(AssertionError, match="scratch persona"):
            pp.apply_graph(drv, db, ["nephilim_aegis"], [OP])
