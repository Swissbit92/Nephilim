# src/coordinator/turn_timing.py
"""Where a companion turn spends its time: one record per session turn.

Before this, `messages.latency_ms` was NULL on every assistant row. The column
existed and `_persist_turn_messages` passed `response.get("latency")` into it,
but nothing ever set a "latency" key, so the value was always None. Nobody
knew how long a real turn took, which is the number voice and desktop work
are judged against.

The record travels in a ContextVar, for the same reason `research_trace` and
`current_session_id` do: the turn runs synchronously in the request's own
thread, and the services that call the model take no argument for it. When no
turn is open every function here is a no-op, so stateless `/persona/chat`,
greetings, background workers and tests pay nothing and record nothing.

Stages are INCLUSIVE wall time and nest, so they do not sum. `generate`
contains `chat_prep` and then one lane:

* tool-brain lane (most companion turns): `tool_brain` contains the main
  reply's model call and, when they run, `research`, `image_handoff` and
  `groundedness_gate`; the `rule_check` that follows is inside `generate`
  but outside `tool_brain`. Research enforces its own rules inline, so a
  research turn has no `rule_check`.
* legacy lanes: the completion, `groundedness_gate` and `rule_check` sit
  directly inside `generate`.

`rule_check` contains `rule_retry`. Subtracting the other stages from
`generate` double-counts whatever nested inside `tool_brain`.

Model time (load / prefill / decode, from Ollama's own `*_duration` fields)
is attributed to the INNERMOST open stage. So the main reply's model time is
in `model_by_stage["tool_brain"]` on the tool-brain lane and in
`model_by_stage["generate"]` on the legacy completion lanes, and
`model_by_stage["rule_retry"]` is what a retry cost.

`model` totals only the calls made BEFORE the reply was ready; calls after it
(summarization, post-turn work) go to `model_post_reply`, so a cold load in
post-turn work cannot mark the reply as cold. `model_by_stage` holds both.

`error` is the exception's class name when the turn raised (never its
message), so expected control flow such as an HTTP 4xx or a busy machine can
be told apart from a real failure.

`reply_ready_ms` is the persisted `latency_ms`: from receiving the user turn
to the final reply being ready, after every safety, groundedness and rule
check (they all run inside `generate`). Persistence, summarization and the
post-turn updates run AFTER it but still before the HTTP response returns, so
`total_ms` is what the caller actually waited.

Nothing here writes a file or a row. The record is logged once per turn as
`[TurnTiming] {json}` and the backend log is where it persists;
`scripts/latency_report.py` reads it back. No message text is logged.
"""

from __future__ import annotations

import functools
import json
import logging
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Any, TypeVar

logger = logging.getLogger(__name__)

#: Prefix of the one log line per turn. `scripts/latency_report.py` keys on it.
LOG_MARKER = "[TurnTiming] "

#: A call whose `load_duration` is at least this long had to load the model.
#: CHOSEN, not measured: a resident model reports a load of milliseconds, and
#: loading 16-19 GiB of weights from disk cannot finish in one second. The raw
#: `max_load_ms` is recorded beside the flag so the boundary can be refitted.
COLD_LOAD_MS = 1000

_current: ContextVar[dict[str, Any] | None] = ContextVar("turn_timing", default=None)

_MODEL_FIELDS = ("calls", "load_ms", "prefill_ms", "decode_ms", "prompt_tokens", "output_tokens")

#: Keys :func:`note` may not overwrite: replacing one would corrupt the record.
_RESERVED = frozenset(
    {
        "ts",
        "persona",
        "session_id",
        "kind",
        "stages",
        "model",
        "model_post_reply",
        "model_by_stage",
        "reply_ready_ms",
        "total_ms",
        "error",
        "_started",
        "_stack",
    }
)

F = TypeVar("F", bound=Callable[..., Any])


def _now() -> float:
    return time.monotonic()


def _new_model_bucket() -> dict[str, int]:
    return dict.fromkeys(_MODEL_FIELDS, 0)


@contextmanager
def turn(persona: str, session_id: str, kind: str = "chat") -> Iterator[dict[str, Any]]:
    """Time one session turn. Logged on exit, including when the body raises."""
    record: dict[str, Any] = {
        "ts": datetime.now(UTC).isoformat(timespec="seconds"),
        "persona": persona,
        "session_id": session_id,
        "kind": kind,
        "stages": {},
        "model": {**_new_model_bucket(), "max_load_ms": 0, "cold_load": False},
        "model_post_reply": _new_model_bucket(),
        "model_by_stage": {},
        "summarized": False,
        "reply_ready_ms": None,
    }
    started = _now()
    stack: list[str] = []
    record["_started"] = started
    record["_stack"] = stack
    token = _current.set(record)
    try:
        yield record
    except BaseException as exc:
        record["error"] = type(exc).__name__
        raise
    finally:
        _current.reset(token)
        record["total_ms"] = round((_now() - started) * 1000)
        record.pop("_started", None)
        record.pop("_stack", None)
        _emit(record)


def _emit(record: dict[str, Any]) -> None:
    try:
        logger.info("%s%s", LOG_MARKER, json.dumps(record, sort_keys=True))
    except Exception as e:  # noqa: BLE001 - telemetry must never break a turn
        logger.warning(f"[TurnTiming] emit failed ({e})")


def elapsed_ms() -> int | None:
    """Milliseconds since the open turn started, or None outside a turn."""
    record = _current.get()
    if record is None:
        return None
    return round((_now() - record["_started"]) * 1000)


def mark_reply_ready() -> int | None:
    """Stamp the moment the final reply exists. Returns it, for `latency_ms`."""
    record = _current.get()
    if record is None:
        return None
    ms = elapsed_ms()
    record["reply_ready_ms"] = ms
    return ms


def add(name: str, ms: int) -> None:
    """Add `ms` to stage `name` of the open turn (for spans that are not a block)."""
    record = _current.get()
    if record is not None:
        stages = record["stages"]
        stages[name] = stages.get(name, 0) + int(ms)


def note(key: str, value: Any) -> None:
    """Set a top-level fact about the open turn, e.g. `summarized=True`.

    Structural keys are refused (logged, not raised: telemetry never breaks a turn).
    """
    record = _current.get()
    if record is None:
        return
    if key in _RESERVED:
        logger.debug(f"[TurnTiming] note({key!r}) refused: reserved key")
        return
    record[key] = value


@contextmanager
def stage(name: str) -> Iterator[None]:
    """Add this block's wall time to stage `name`. Re-entrant: time accumulates."""
    record = _current.get()
    if record is None:
        yield
        return
    stack = record["_stack"]
    stack.append(name)
    started = _now()
    try:
        yield
    finally:
        stack.pop()
        add(name, round((_now() - started) * 1000))


def timed_stage(name: str) -> Callable[[F], F]:
    """Decorator form of :func:`stage`."""

    def wrap(fn: F) -> F:
        @functools.wraps(fn)
        def inner(*args: Any, **kwargs: Any) -> Any:
            with stage(name):
                return fn(*args, **kwargs)

        return inner  # type: ignore[return-value]

    return wrap


def _field(obj: Any, key: str) -> Any:
    if obj is None:
        return None
    if isinstance(obj, dict):
        return obj.get(key)
    return getattr(obj, key, None)


def _ns_to_ms(value: Any) -> int:
    try:
        return int(value or 0) // 1_000_000
    except (TypeError, ValueError):
        return 0


def _int(value: Any) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def note_ollama(resp: Any) -> Any:
    """Record one Ollama reply's own timing fields. Returns `resp` unchanged.

    Accepts a plain dict (the HTTP and langchain transports' generation_info)
    or the `ollama` package's response object. Ollama reports durations in
    NANOSECONDS. A reply without the fields counts as a call with zero time,
    which is the honest reading of "the transport did not say".
    """
    record = _current.get()
    if record is None:
        return resp
    try:
        load = _ns_to_ms(_field(resp, "load_duration"))
        row = {
            "calls": 1,
            "load_ms": load,
            "prefill_ms": _ns_to_ms(_field(resp, "prompt_eval_duration")),
            "decode_ms": _ns_to_ms(_field(resp, "eval_duration")),
            "prompt_tokens": _int(_field(resp, "prompt_eval_count")),
            "output_tokens": _int(_field(resp, "eval_count")),
        }
        after_reply = record["reply_ready_ms"] is not None
        total = record["model_post_reply" if after_reply else "model"]
        stack = record["_stack"]
        where = stack[-1] if stack else "unstaged"
        bucket = record["model_by_stage"].setdefault(where, _new_model_bucket())
        for k, v in row.items():
            total[k] += v
            bucket[k] += v
        if not after_reply:
            if load > total["max_load_ms"]:
                total["max_load_ms"] = load
            if load >= COLD_LOAD_MS:
                total["cold_load"] = True
    except Exception as e:  # noqa: BLE001 - telemetry must never break a turn
        logger.debug(f"[TurnTiming] note_ollama skipped ({e})")
    return resp


class _ObservedClient:
    """Wraps an `ollama` client so every `.chat(...)` reply is noted.

    Everything else passes straight through, so a test double that records its
    calls keeps working unchanged.
    """

    def __init__(self, inner: Any) -> None:
        self._inner = inner

    def chat(self, *args: Any, **kwargs: Any) -> Any:
        return note_ollama(self._inner.chat(*args, **kwargs))

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)


def observed(client: Any) -> Any:
    """Return `client` wrapped so its chat replies are timed (idempotent)."""
    if client is None or isinstance(client, _ObservedClient):
        return client
    return _ObservedClient(client)
