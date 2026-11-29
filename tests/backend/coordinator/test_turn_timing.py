"""Turn timing: `latency_ms` is populated and the per-stage breakdown is logged.

Before this, `messages.latency_ms` was NULL on every assistant row because
`_persist_turn_messages` read `response.get("latency")`, a key nothing set.
These tests use a fake clock and fake model replies; no live service is touched.
"""

from __future__ import annotations

import importlib.util
import logging
import sqlite3
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from src.coordinator import turn_timing  # noqa: E402
from src.coordinator.services import chat_session_service as css  # noqa: E402

NS = 1_000_000  # Ollama reports nanoseconds


def _load_report():
    spec = importlib.util.spec_from_file_location(
        "latency_report", ROOT / "scripts" / "latency_report.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


report = _load_report()


class FakeClock:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t

    def advance(self, ms):
        self.t += ms / 1000


@pytest.fixture
def clock(monkeypatch):
    c = FakeClock()
    monkeypatch.setattr(turn_timing, "_now", c)
    return c


def _ollama(load_ms=0, prefill_ms=0, decode_ms=0, prompt_tokens=0, output_tokens=0):
    return {
        "load_duration": load_ms * NS,
        "prompt_eval_duration": prefill_ms * NS,
        "eval_duration": decode_ms * NS,
        "prompt_eval_count": prompt_tokens,
        "eval_count": output_tokens,
    }


# ─── the module ──────────────────────────────────────────────────────────────


def test_everything_is_a_noop_outside_a_turn():
    resp = _ollama(load_ms=5000)
    assert turn_timing.note_ollama(resp) is resp
    assert turn_timing.elapsed_ms() is None
    assert turn_timing.mark_reply_ready() is None
    with turn_timing.stage("generate"):
        turn_timing.add("x", 5)
        turn_timing.note("summarized", True)


def test_stages_nest_and_model_time_goes_to_the_innermost(clock):
    with turn_timing.turn("gwen", "s1") as rec:
        with turn_timing.stage("generate"):
            clock.advance(100)
            turn_timing.note_ollama(
                _ollama(
                    load_ms=20, prefill_ms=300, decode_ms=900, prompt_tokens=1200, output_tokens=80
                )
            )
            with turn_timing.stage("rule_retry"):
                clock.advance(50)
                turn_timing.note_ollama(_ollama(prefill_ms=40, decode_ms=700))
        with turn_timing.stage("generate"):  # re-entry accumulates
            clock.advance(10)
    assert rec["stages"] == {"generate": 160, "rule_retry": 50}
    assert rec["model"]["calls"] == 2
    assert rec["model"]["prefill_ms"] == 340
    assert rec["model"]["decode_ms"] == 1600
    assert rec["model"]["prompt_tokens"] == 1200
    assert rec["model_by_stage"]["generate"]["decode_ms"] == 900
    assert rec["model_by_stage"]["rule_retry"]["decode_ms"] == 700
    assert rec["model"]["cold_load"] is False
    assert rec["total_ms"] == 160


def test_a_long_load_is_flagged_cold(clock):
    with turn_timing.turn("gwen", "s1") as rec:
        turn_timing.note_ollama(_ollama(load_ms=turn_timing.COLD_LOAD_MS + 1))
        turn_timing.note_ollama(_ollama(load_ms=3))
    assert rec["model"]["cold_load"] is True
    assert rec["model"]["max_load_ms"] == turn_timing.COLD_LOAD_MS + 1
    assert rec["model_by_stage"]["unstaged"]["calls"] == 2


def test_note_ollama_reads_the_ollama_package_response_object(clock):
    resp = SimpleNamespace(
        load_duration=0,
        prompt_eval_duration=12 * NS,
        eval_duration=34 * NS,
        prompt_eval_count=5,
        eval_count=6,
    )
    with turn_timing.turn("gwen", "s1") as rec:
        turn_timing.note_ollama(resp)
    assert rec["model"]["prefill_ms"] == 12
    assert rec["model"]["decode_ms"] == 34


def test_a_reply_without_duration_fields_is_a_call_with_zero_time(clock):
    with turn_timing.turn("gwen", "s1") as rec:
        turn_timing.note_ollama({"response": "hi"})
        turn_timing.note_ollama(None)
    assert rec["model"]["calls"] == 2
    assert rec["model"]["decode_ms"] == 0


def test_observed_client_passes_calls_through_and_notes_them(clock):
    inner = MagicMock()
    inner.chat.return_value = _ollama(decode_ms=77)
    inner.other.return_value = "untouched"
    wrapped = turn_timing.observed(inner)
    assert turn_timing.observed(wrapped) is wrapped
    assert turn_timing.observed(None) is None
    with turn_timing.turn("gwen", "s1") as rec:
        out = wrapped.chat(model="m", messages=[])
    assert out == _ollama(decode_ms=77)
    inner.chat.assert_called_once_with(model="m", messages=[])
    assert wrapped.other() == "untouched"
    assert rec["model"]["decode_ms"] == 77


def test_the_record_is_logged_once_even_when_the_turn_raises(clock, caplog):
    caplog.set_level(logging.INFO, logger=turn_timing.__name__)
    with pytest.raises(RuntimeError):
        with turn_timing.turn("gwen", "s1"):
            raise RuntimeError("boom")
    lines = [r.getMessage() for r in caplog.records if turn_timing.LOG_MARKER in r.getMessage()]
    assert len(lines) == 1
    (rec,) = report.parse_timing_lines(lines)
    assert rec["error"] is True
    assert "_stack" not in rec and "_started" not in rec


def test_the_report_keys_on_the_same_marker():
    assert report.LOG_MARKER == turn_timing.LOG_MARKER


# ─── the session turn ────────────────────────────────────────────────────────


def _deps():
    deps = {
        k: MagicMock()
        for k in (
            "session_repo",
            "message_repo",
            "summary_repo",
            "emotional_state_repo",
            "memory_manager",
            "user_profile_repo",
            "episodic_memory_rag",
            "fact_extractor",
        )
    }
    deps["session_repo"].get_persona_key.return_value = "gwen"
    return deps


@pytest.fixture
def stubbed_phases(monkeypatch, clock):
    """Phases 1-3 and 6 replaced by clock advances, so only timing is under test."""
    monkeypatch.setattr(css, "_load_session_identity", lambda s, d: clock.advance(5))
    monkeypatch.setattr(css, "_build_turn_prompt", lambda s, d: clock.advance(10))
    monkeypatch.setattr(css, "_select_turn_history", lambda s, d: clock.advance(15))
    monkeypatch.setattr(css, "_apply_post_turn_updates", lambda s, d: clock.advance(40))
    summarized = {"value": False}

    def summarize(session_id, persona_key, deps):
        clock.advance(2000)
        return summarized["value"]

    monkeypatch.setattr(css, "_check_and_summarize", summarize)
    return summarized


def _chat_function(clock):
    def chat(body):
        with turn_timing.stage("groundedness_gate"):
            clock.advance(200)
        clock.advance(1000)
        turn_timing.note_ollama(_ollama(load_ms=4000, prefill_ms=250, decode_ms=700))
        return {"answer": ["one", "two"], "metadata": {"source_type": "llm"}}

    return chat


def test_latency_ms_is_reply_ready_and_lands_on_the_first_bubble(stubbed_phases, clock, caplog):
    caplog.set_level(logging.INFO, logger=turn_timing.__name__)
    added = []
    css.handle_session_chat(
        session_id="s1",
        message="hi",
        deps=_deps(),
        chat_function=_chat_function(clock),
        add_message_function=lambda sid, body: (clock.advance(3), added.append(body)),
    )
    user, first, second = added
    assert user.role == "user" and user.latency_ms is None
    # 5 + 10 + 15 assembly + 1200 generate. Persist, summarization and the
    # post-turn work come after the reply is ready and are NOT in latency_ms.
    assert first.latency_ms == 1230
    assert second.latency_ms is None

    (rec,) = report.parse_timing_lines(
        r.getMessage() for r in caplog.records if turn_timing.LOG_MARKER in r.getMessage()
    )
    assert rec["persona"] == "gwen" and rec["kind"] == "chat"
    assert rec["reply_ready_ms"] == 1230
    assert rec["stages"] == {
        "prompt_assembly": 30,
        "generate": 1200,
        "groundedness_gate": 200,
        "persist": 9,
        "summarization": 2000,
        "post_turn": 40,
    }
    assert rec["total_ms"] == 1230 + 9 + 2000 + 40
    assert rec["model"]["cold_load"] is True
    assert rec["model_by_stage"]["generate"]["prefill_ms"] == 250
    assert rec["summarized"] is False


def test_summarization_inside_the_turn_is_its_own_stage_and_flag(stubbed_phases, clock, caplog):
    stubbed_phases["value"] = True
    caplog.set_level(logging.INFO, logger=turn_timing.__name__)
    css.handle_session_chat(
        session_id="s1",
        message="hi",
        deps=_deps(),
        chat_function=_chat_function(clock),
        add_message_function=lambda *a: None,
    )
    (rec,) = report.parse_timing_lines(
        r.getMessage() for r in caplog.records if turn_timing.LOG_MARKER in r.getMessage()
    )
    assert rec["summarized"] is True
    assert rec["stages"]["summarization"] == 2000


def test_control_verbs_are_kind_control_and_skip_post_turn(stubbed_phases, clock, caplog):
    caplog.set_level(logging.INFO, logger=turn_timing.__name__)
    css.handle_session_chat(
        session_id="s1",
        message="hi",
        deps=_deps(),
        chat_function=_chat_function(clock),
        add_message_function=lambda *a: None,
        persist_user=False,
        run_post_turn_updates=False,
    )
    (rec,) = report.parse_timing_lines(
        r.getMessage() for r in caplog.records if turn_timing.LOG_MARKER in r.getMessage()
    )
    assert rec["kind"] == "control"
    assert "summarization" not in rec["stages"] and "post_turn" not in rec["stages"]


def test_check_and_summarize_reports_whether_it_ran():
    def deps_for(messages, summaries):
        mr, sr, summ = MagicMock(), MagicMock(), MagicMock()
        mr.get_messages_by_session.return_value = [{"role": "user", "content": "x"}] * messages
        sr.count_summaries.return_value = summaries
        summ.llm_client = object()
        summ.summarize_segment.return_value = {
            "summary_text": "s",
            "emotional_developments": "",
            "topics_discussed": "",
            "token_count": 1,
        }
        return {"message_repo": mr, "summary_repo": sr, "conversation_summarizer": summ}

    assert css._check_and_summarize("s1", "gwen", deps_for(29, 0)) is False
    assert css._check_and_summarize("s1", "gwen", deps_for(30, 0)) is True
    broken = deps_for(30, 0)
    broken["message_repo"].get_messages_by_session.side_effect = RuntimeError("db")
    assert css._check_and_summarize("s1", "gwen", broken) is False


# ─── the call sites that feed it ─────────────────────────────────────────────


def test_route_gates_are_timed_stages(clock, monkeypatch):
    from src.coordinator.routes import chat as chat_route

    monkeypatch.setattr(chat_route, "check_reply", lambda answer, msg: [SimpleNamespace(rule="r")])
    monkeypatch.setattr(chat_route, "reinforcement_for", lambda v: "[fix]")
    monkeypatch.setattr(chat_route.get_settings().graph, "enforce_rules", True)

    def retry(card, system, user, log_context):
        clock.advance(600)
        turn_timing.note_ollama(_ollama(decode_ms=500))
        return "retried"

    monkeypatch.setattr(chat_route, "_complete_or_503", retry)
    with turn_timing.turn("gwen", "s1") as rec:
        out, _still = chat_route._regenerate_once_on_violation(
            {}, "sys", "user", "msg", "attempt one", MagicMock(), log_context="t"
        )
    assert out == "retried"
    assert rec["stages"]["rule_check"] == 600
    assert rec["stages"]["rule_retry"] == 600
    assert rec["rule_retry"] is True
    assert rec["model_by_stage"]["rule_retry"]["decode_ms"] == 500

    for name in ("_apply_groundedness_gate", "_research_turn", "_try_tool_brain"):
        assert hasattr(getattr(chat_route, name), "__wrapped__"), name


def test_completion_transport_notes_ollama_stats(clock):
    from src.coordinator.services.llm_completion_service import LLMCompletionService

    gen = SimpleNamespace(text=" hi ", generation_info=_ollama(prefill_ms=11, decode_ms=22))
    svc = object.__new__(LLMCompletionService)
    svc.llm = MagicMock()
    svc.llm.generate.return_value = SimpleNamespace(generations=[[gen]])
    with turn_timing.turn("gwen", "s1") as rec:
        assert svc._generate_with_stats("p")[0] == "hi"
    assert rec["model"]["prefill_ms"] == 11
    assert rec["model"]["decode_ms"] == 22


def test_http_transport_keeps_the_duration_fields():
    from src.coordinator.services.ollama_http import OllamaHTTPClient

    c = object.__new__(OllamaHTTPClient)
    c._post = lambda prompt: {"response": "ok", **_ollama(load_ms=1, prefill_ms=2, decode_ms=3)}
    info = c.generate(["p"]).generations[0][0].generation_info
    assert info["prompt_eval_duration"] == 2 * NS
    assert info["eval_duration"] == 3 * NS
    assert info["load_duration"] == 1 * NS


def test_tool_brain_calls_are_observed(clock, monkeypatch):
    from src.coordinator.services.tool_brain_service import ToolBrainService

    fake = MagicMock()
    fake.chat.return_value = {"message": {"content": "an answer"}, **_ollama(decode_ms=321)}
    svc = ToolBrainService(MagicMock(), ollama_client=fake)
    with turn_timing.turn("gwen", "s1") as rec:
        answer, refused = svc.synthesize(system_prompt="s", question="q", evidence="e")
    assert answer == "an answer" and refused is False
    assert rec["model"]["decode_ms"] == 321


# ─── the report ──────────────────────────────────────────────────────────────


def test_percentile_is_nearest_rank():
    assert report.percentile([], 50) is None
    assert report.percentile([5], 90) == 5
    vals = list(range(1, 11))
    assert report.percentile(vals, 50) == 5
    assert report.percentile(vals, 90) == 9
    assert report.percentile(vals, 100) == 10


def test_parse_skips_junk_and_other_lines():
    lines = [
        "INFO  [x] [Chat] Request received",
        'INFO  [src.coordinator.turn_timing] [TurnTiming] {"persona": "gwen", "stages": {}}',
        "INFO  [src.coordinator.turn_timing] [TurnTiming] {not json",
        "INFO  [src.coordinator.turn_timing] [TurnTiming] [1, 2]",
    ]
    assert list(report.parse_timing_lines(lines)) == [{"persona": "gwen", "stages": {}}]


def test_stage_samples_omit_absent_stages():
    recs = [
        {
            "stages": {"generate": 100, "research": 50},
            "reply_ready_ms": 120,
            "total_ms": 130,
            "model": {"calls": 1, "load_ms": 0, "prefill_ms": 10, "decode_ms": 80},
        },
        {
            "stages": {"generate": 300},
            "reply_ready_ms": 310,
            "total_ms": 320,
            "model": {"calls": 0},
        },
    ]
    s = report.stage_samples(recs)
    assert s["generate"] == [100, 300]
    assert s["research"] == [50]
    assert s["model.decode_ms"] == [80]


def _tmp_db(path: Path):
    conn = sqlite3.connect(path)
    conn.executescript("""
        CREATE TABLE chat_sessions (session_id TEXT PRIMARY KEY, persona_key TEXT);
        CREATE TABLE messages (id TEXT PRIMARY KEY, session_id TEXT, role TEXT, content TEXT,
                               timestamp TEXT, latency_ms INTEGER);
        INSERT INTO chat_sessions VALUES ('a', 'gwen'), ('b', 'eeva');
        INSERT INTO messages VALUES
          ('1','a','user','x','2026-11-29T10:00:00Z',NULL),
          ('2','a','assistant','x','2026-11-29T10:00:05Z',4000),
          ('3','a','assistant','x','2026-11-29T10:00:05Z',NULL),
          ('4','a','assistant','x','2026-11-30T10:00:05Z',8000),
          ('5','b','assistant','x','2026-11-29T10:00:05Z',2000);
    """)
    conn.commit()
    conn.close()


def test_db_latencies_and_the_connection_is_read_only(tmp_path):
    db = tmp_path / "chats.db"
    _tmp_db(db)
    conn = report._open_ro(db)
    try:
        assert report.db_latencies(conn) == {"gwen": [4000, 8000], "eeva": [2000]}
        assert report.db_latencies(conn, since="2026-11-30") == {"gwen": [8000]}
        assert report.db_null_count(conn) == 1
        with pytest.raises(sqlite3.OperationalError):
            conn.execute("DELETE FROM messages")
    finally:
        conn.close()


def test_main_end_to_end(tmp_path, capsys):
    db = tmp_path / "chats.db"
    _tmp_db(db)
    log = tmp_path / "backend.err.log"
    log.write_text(
        "noise\n"
        'INFO  [t] [TurnTiming] {"ts": "2026-11-29T10:00:00+00:00", "persona": "gwen", '
        '"kind": "chat", "stages": {"generate": 3000, "summarization": 1500}, '
        '"reply_ready_ms": 3100, "total_ms": 4700, "summarized": true, '
        '"model": {"calls": 1, "load_ms": 2500, "prefill_ms": 300, "decode_ms": 2000, '
        '"cold_load": true}}\n'
        'INFO  [t] [TurnTiming] {"ts": "2026-11-29T10:01:00+00:00", "persona": "gwen", '
        '"kind": "control", "stages": {"generate": 9999}, "reply_ready_ms": 9999}\n'
    )
    assert report.main(["--db", str(db), "--log", str(log)]) == 0
    out = capsys.readouterr().out
    assert "latency_ms per persona" in out
    assert "summarization" in out
    assert "cold model loads: 1" in out
    assert "summarization inside the turn: 1" in out
    assert "9.99s" not in out  # the control turn is filtered out by default
