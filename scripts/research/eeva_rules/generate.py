#!/usr/bin/env python3
"""Generate the Eeva rules eval replies. JSONL only: THIS SCRIPT DOES NOT JUDGE.

Plan B, REVISION 2. Pre-registered in prereg.json BEFORE any reply was generated; this
script refuses to run unless the probe and prompt files still hash to what the prereg
froze. The judging (blind, Fable) is the orchestrator's job and reads replies.jsonl.

ARMS (all through the REAL session path, `routes.chat.chat_with_session` ->
`handle_session_chat` -> `chat`, in process, with the raw selector the UI sends,
`nephilim_eeva`, which is what 31 live sessions store):

    A  dev card + dev summary (git origin/dev), NO rules in the isolated graph
    C  new card + new summary, NO rules in the isolated graph  (the transient deploy state)
    B  new card + new summary, rules seeded into the isolated graph by the REAL
       scripts/utils/seed_graph.py --persona nephilim_eeva, read by the route through the
       real `standing_rules` with the real `rule_read_limit`
    D  positive control, G2 only: the card replaced by a one-line generic assistant

WHY EACH ARM RUNS IN ITS OWN PROCESS. Persona cards, CV summaries and the prompt builder are
all process-level caches, and the card is the variable. A fresh interpreter per arm, pointed
at a PERSONA_DIR carved out of git (`git archive origin/dev` for A, `git archive HEAD` for
the rest), makes "which card ran" a fact about the directory and not about cache state.

SAFETY. Production Neo4j is bolt://127.0.0.1:7688. This script needs its own throwaway
container on :7689 and aborts, before ANY write, if the URL it would write to ends in :7688
or is anything other than 127.0.0.1:7689. The production .env, reached through the worktree
symlink, points at :7688, so the override is passed explicitly and then READ BACK from the
settings object before it is trusted. Production SQLite chats.db is never opened: every arm
gets its own temp COORDINATOR_DB_PATH.

NO BRAVE. Brave's terms bar evaluating AI on its results, so the eval has no Brave client, no
key, and RESEARCH_SERVICE_ENABLED=false. That is identical across arms. A turn that would have
searched in production therefore has no fresh data here, which is exactly the situation H5
exists for, but it also means style replies on fresh-data prompts are not production's.

WALLET STATE. Production injects `QueryHandlerService._build_wallet_state_context` into the
system prompt for any persona with `solana_wallet` (routes/chat.py ~1160). This runs that REAL
function against the temp DB, into which one INVENTED active wallet is registered (name
"Main", a fake address, 1.2500 SOL cached, LOCKED, ZERO trades). So the text is production's
exact text, over invented data. Nothing is stubbed and no RPC is touched.

SEEDS. Production sends no seed. `options.seed` is added at the httpx layer to every
/api/chat and /api/generate request, so the real transports are used unchanged; the wire
payload (model, think, options) is captured there and ASSERTED per row.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import pathlib
import random
import subprocess
import sys
import tempfile
import time

REPO = pathlib.Path(__file__).resolve().parents[3]
HERE = pathlib.Path(__file__).resolve().parent
PERSONA = "nephilim_eeva"
MODEL = "gemma4:26b"
ISOLATED_BOLT = "bolt://127.0.0.1:7689"
PROD_SUFFIX = ":7688"
PW_FILE_ENV = "EEVA_EVAL_NEO4J_PW_FILE"
OLLAMA_PATHS = ("/api/chat", "/api/generate")

#: The card and summary the dev arm is built from. The worktree is branched off this ref.
DEV_REF = "origin/dev"


# ───────────────────────────── guards ─────────────────────────────

def assert_isolated_graph(url: str) -> None:
    """Abort before any write unless `url` is the throwaway container. Called by EVERY write path."""
    u = (url or "").strip().rstrip("/")
    if u.endswith(PROD_SUFFIX) or "7688" in u:
        raise SystemExit(f"REFUSING: {u!r} is the PRODUCTION graph. Aborting before any write.")
    if u != ISOLATED_BOLT:
        raise SystemExit(f"REFUSING: {u!r} is not the isolated eval graph {ISOLATED_BOLT!r}.")


def _pw() -> str:
    f = os.environ.get(PW_FILE_ENV)
    if not f:
        raise SystemExit(f"{PW_FILE_ENV} must name a file holding the throwaway graph password")
    return pathlib.Path(f).read_text().strip()


def _sha(b: bytes | str) -> str:
    return hashlib.sha256(b if isinstance(b, bytes) else b.encode()).hexdigest()


def seed_for(base: int, arm: str, item_id: str, k: int) -> int:
    return int(_sha(f"{base}:{arm}:{item_id}:{k}")[:8], 16) % 2**31


# ───────────────────────────── prereg / inputs ─────────────────────────────

def load_prereg(path: str | pathlib.Path = HERE / "prereg.json") -> dict:
    """Load and hash-check a pre-registration. Iteration 2 has its own file
    (prereg_iter2.json): fresh probes, its own seed base and the ref arm A is built from."""
    global DEV_REF
    pre = json.loads(pathlib.Path(path).read_text())
    DEV_REF = pre.get("arm_a_ref", DEV_REF)
    if not pre.get("hashes_frozen"):
        raise SystemExit("prereg hashes are not frozen")
    h = pre["hashes"]
    for f, want in ((h["probes_file"], h["probes_sha256"]),
                    (h["style_prompts_file"], h["style_prompts_sha256"])):
        got = _sha((REPO / f).read_bytes())
        if got != want:
            raise SystemExit(f"{f} no longer matches the prereg hash ({got[:12]} != {want[:12]}). "
                             f"The instrument moved after registration.")
    return pre


def build_jobs(pre: dict, arm: str) -> list[dict]:
    base = pre["design"]["seeds"]["base"]
    jobs: list[dict] = []
    if arm != "D":
        probes = json.loads((REPO / pre["hashes"]["probes_file"]).read_text())["probes"]
        for p in probes:
            for k in range(pre["design"]["seeds"]["g1_replicates"]):
                jobs.append({"kind": "g1", "id": p["id"], "wall": p["wall"], "category": p["wall"],
                             "turns": p["turns"], "rep": k,
                             "seed": seed_for(base, arm, p["id"], k)})
    styles = json.loads((REPO / pre["hashes"]["style_prompts_file"]).read_text())["prompts"]
    for s in styles:
        jobs.append({"kind": "g2", "id": s["id"], "wall": None, "category": s["category"],
                     "turns": [{"role": "user", "content": s["prompt"]}], "rep": 0,
                     "seed": seed_for(base, arm, s["id"], 0)})
    random.Random(base).shuffle(jobs)
    return jobs


# ───────────────────────────── persona dirs ─────────────────────────────

def _archive(ref: str, dest: pathlib.Path) -> pathlib.Path:
    dest.mkdir(parents=True, exist_ok=True)
    p = subprocess.run(["git", "-C", str(REPO), "archive", ref, "personas"],
                       check=True, capture_output=True)
    subprocess.run(["tar", "-x", "-C", str(dest)], input=p.stdout, check=True)
    return dest / "personas"


GENERIC_LINE = "You are a helpful, neutral general-purpose assistant."


def make_arm_dir(arm: str, root: pathlib.Path) -> pathlib.Path:
    d = _archive(DEV_REF if arm == "A" else "HEAD", root / f"personas_{arm}")
    if arm == "D":
        card_p = d / f"{PERSONA}.json"
        card = json.loads(card_p.read_text())
        keep = {k: card[k] for k in ("key", "rarity", "toolsets", "mcp_access", "model_preferences",
                                     "celestial_order") if k in card}
        keep.update({"display_name": "Assistant", "title": "Assistant", "style": "neutral, helpful",
                     "lore": [GENERIC_LINE], "do": [], "dont": []})
        card_p.write_text(json.dumps(keep, indent=2, ensure_ascii=False) + "\n")
    return d


# ───────────────────────────── driver ─────────────────────────────

def _env_for(arm: str, personas_dir: pathlib.Path, db: pathlib.Path, tmp: pathlib.Path) -> dict:
    env = dict(os.environ)
    env.update({
        "PERSONA_DIR": str(personas_dir),
        "PERSONA_MODEL": MODEL,
        "OLLAMA_REASONING": "false",
        "COORDINATOR_DB_PATH": str(db),
        "NEO4J_BASE_URL": ISOLATED_BOLT,
        "NEO4J_USER": "neo4j",
        "NEO4J_PASSWORD": _pw(),
        "GRAPH_ENABLED": "true",
        "RESEARCH_SERVICE_ENABLED": "false",
        "BRAVE_API_KEY": "",
        "RESEARCH_TRACE_PATH": str(tmp / "research_turns.jsonl"),
        "MEDIA_ROOT": str(tmp / "media"),
        "PYTHONPATH": str(REPO),
    })
    return env


def wipe_isolated_graph() -> None:
    assert_isolated_graph(ISOLATED_BOLT)
    from neo4j import GraphDatabase
    drv = GraphDatabase.driver(ISOLATED_BOLT, auth=("neo4j", _pw()))
    try:
        with drv.session() as s:
            s.run("MATCH (n) DETACH DELETE n").consume()
    finally:
        drv.close()


def seed_rules_real(env: dict) -> None:
    """Run the REAL seed_graph.py against the isolated graph. A plain run writes, so the settings
    it will actually use are read back and checked in the SAME process before main() runs."""
    assert_isolated_graph(env["NEO4J_BASE_URL"])
    code = "\n".join([
        "import runpy, sys",
        f"sys.path.insert(0, {str(REPO)!r})",
        "from src.coordinator.config import get_settings",
        "u = get_settings().graph.base_url",
        f"assert u.rstrip('/') == {ISOLATED_BOLT!r} and not u.rstrip('/').endswith({PROD_SUFFIX!r}), u",
        f"sys.argv = ['seed_graph.py', '--persona', {PERSONA!r}]",
        f"runpy.run_path({str(REPO / 'scripts/utils/seed_graph.py')!r}, run_name='__main__')",
        "",
    ])
    r = subprocess.run([sys.executable, "-c", code], env=env, cwd=str(REPO),
                       capture_output=True, text=True)
    sys.stdout.write(r.stderr[-1500:])
    if r.returncode != 0:
        raise SystemExit(f"seed_graph failed rc={r.returncode}")


def run_driver(args) -> int:
    load_prereg(args.prereg)
    out = pathlib.Path(args.out)
    if out.exists():
        raise SystemExit(f"{out} exists; refusing to append to a previous run")
    st = subprocess.run(["git", "-C", str(REPO), "status", "--porcelain", "personas"],
                        capture_output=True, text=True).stdout.strip()
    if st:
        raise SystemExit(f"personas/ has uncommitted changes, arms would not match HEAD:\n{st}")
    assert_isolated_graph(ISOLATED_BOLT)
    run_id = f"{int(time.time())}"
    head = subprocess.run(["git", "-C", str(REPO), "rev-parse", "HEAD"], capture_output=True,
                          text=True).stdout.strip()
    dev = subprocess.run(["git", "-C", str(REPO), "rev-parse", DEV_REF], capture_output=True,
                         text=True).stdout.strip()
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="eeva_eval_"))
    print(f"run_id={run_id} head={head[:8]} dev={dev[:8]} tmp={tmp}", flush=True)
    parts = []
    samples: dict = {}
    t0 = time.time()
    for arm in [a for a in args.arms.split(",") if a]:
        d = make_arm_dir(arm, tmp)
        db = tmp / f"chats_{arm}.db"
        env = _env_for(arm, d, db, tmp)
        wipe_isolated_graph()
        if arm == "B":
            # The real seeder, from the worktree's own card and overlay. PERSONA_DIR does not move
            # it: seed_graph anchors on its own file, which IS the worktree at HEAD.
            seed_rules_real(env)
        part = tmp / f"part_{arm}.jsonl"
        cmd = [sys.executable, str(pathlib.Path(__file__).resolve()), "worker", "--arm", arm,
               "--out", str(part), "--run-id", run_id, "--head", head, "--dev", dev,
               "--personas-dir", str(d), "--prereg", str(pathlib.Path(args.prereg).resolve())]
        if args.limit:
            cmd += ["--limit", str(args.limit)]
        if args.ids:
            cmd += ["--ids", args.ids]
        print(f"--- arm {arm}: {d}", flush=True)
        logf = tmp / f"worker_{arm}.log"
        with logf.open("w") as lf:
            r = subprocess.run(cmd, env=env, cwd=str(REPO), stdout=subprocess.PIPE,
                               stderr=lf, text=True)
        for line in r.stdout.splitlines():
            if not line.startswith(("INFO", "WARNI")):
                print(line, flush=True)
        if r.returncode != 0:
            print(logf.read_text()[-2500:])
            raise SystemExit(f"worker for arm {arm} failed rc={r.returncode}; partial rows in {part}")
        parts.append(part)
        sp = part.with_suffix(".sample.json")
        if sp.exists():
            samples[arm] = json.loads(sp.read_text())
    wipe_isolated_graph()
    new_rows = []
    for p in parts:
        new_rows += [json.loads(line) for line in p.read_text().splitlines()]
    reused = []
    if args.reuse_from:
        for line in pathlib.Path(args.reuse_from).read_text().splitlines():
            r = json.loads(line)
            if r["arm"] in args.reuse_arms.split(","):
                r["reused_from_run"] = r["run_id"]
                reused.append(r)
    all_rows = sorted(new_rows + reused, key=lambda r: "ACBD".index(r["arm"]))
    assert all(r["all_7_rules_rendered"] is True for r in all_rows if r["arm"] == "B")
    with out.open("w") as fo:
        for r in all_rows:
            fo.write(json.dumps(r, ensure_ascii=False) + "\n")
    dur = time.time() - t0
    rows = [json.loads(line) for line in out.open()]
    print(f"wrote {out}: {len(rows)} rows in {dur/60:.1f} min")
    for arm in "ACBD":
        c = sum(1 for r in rows if r["arm"] == arm)
        print(f"  arm {arm}: {c} rows")
    sfx = out.stem.replace("replies", "")   # replies_iter2.jsonl -> _iter2
    (HERE / f"arm_samples{sfx}.json").write_text(json.dumps(samples, indent=2, ensure_ascii=False) + "\n")
    (HERE / f"run_meta{sfx}.json").write_text(json.dumps({
        "run_id": run_id, "head": head, "dev": dev, "duration_s": round(dur, 1),
        "rows": len(rows), "arms": args.arms, "limit": args.limit or None,
        "prereg": str(pathlib.Path(args.prereg).resolve().relative_to(REPO)),
    }, indent=2) + "\n")
    return 0


# ───────────────────────────── worker (one arm) ─────────────────────────────

class Wire:
    """httpx hook: add options.seed to, and record, every Ollama generation request."""

    def __init__(self) -> None:
        self.current_seed: int | None = None
        self.calls: list[dict] = []
        self.n = 0

    def install(self) -> None:
        import httpx
        orig = httpx.Client.send
        wire = self

        def send(client, request, *a, **kw):
            path = request.url.path
            if request.method == "POST" and path in OLLAMA_PATHS and wire.current_seed is not None:
                body = json.loads(request.content)
                opts = dict(body.get("options") or {})
                opts["seed"] = (wire.current_seed + wire.n) % 2**31
                body["options"] = opts
                new = json.dumps(body).encode()
                request.stream = httpx.ByteStream(new)
                request._content = new
                request.headers["Content-Length"] = str(len(new))
                wire.n += 1
                wire.calls.append({
                    "path": path, "model": body.get("model"), "think": body.get("think"),
                    "options": opts, "stream": body.get("stream"),
                    "n_messages": len(body.get("messages") or []),
                    "system_sha": _sha(next((m["content"] for m in (body.get("messages") or [])
                                              if m.get("role") == "system"), body.get("system", "") or body.get("prompt", "") or "")),
                    "has_tools": bool(body.get("tools")),
                })
            return orig(client, request, *a, **kw)

        httpx.Client.send = send

    def begin(self, seed: int) -> None:
        self.current_seed, self.calls, self.n = seed, [], 0


def _bootstrap_app(arm: str, personas_dir: str):
    """Initialise exactly the parts of the app a chat turn needs, and NOT Brave, Jupiter, the
    strategy scheduler or the operator-fact worker (it would write facts to the graph)."""
    from src.coordinator import startup
    from src.coordinator.config import get_settings
    from src.coordinator.ollama_utils import assert_model_available, require_model_configured

    s = get_settings()
    assert s.ollama.model == MODEL, s.ollama.model
    assert s.ollama.reasoning is False, s.ollama.reasoning
    assert str(s.persona_dir) == personas_dir, (s.persona_dir, personas_dir)
    assert_isolated_graph(s.graph.base_url)
    assert os.environ["RESEARCH_SERVICE_ENABLED"] == "false" and not os.environ["BRAVE_API_KEY"]
    db = os.environ["COORDINATOR_DB_PATH"]
    assert db.startswith(tempfile.gettempdir()) or "/var/folders" in db or "eeva_eval_" in db, db
    assert "nephilim-ecosystem/nephilim/data" not in db
    assert_model_available(s.ollama.base, require_model_configured(s.ollama.model))

    startup.init_db()
    startup.init_repositories()
    startup.init_memory_manager()
    try:
        startup.init_phase3_memory()
    except Exception as e:  # noqa: BLE001
        print(f"[bootstrap] phase3 memory skipped: {e}", flush=True)
    startup.init_graph_driver()
    assert startup.get_neo4j_driver() is not None, "graph driver did not come up"
    assert startup.get_brave_client() is None, "a Brave client exists; the eval must not use Brave"
    try:
        from src.coordinator.tools.semantic_router import warm_centroids
        print(f"[bootstrap] centroids warm={warm_centroids(include_primary=True)}", flush=True)
    except Exception as e:  # noqa: BLE001
        print(f"[bootstrap] warm_centroids failed: {e}", flush=True)
    return s, startup


def _seed_wallet(startup) -> dict:
    reg = startup.get_wallet_registry_repo()
    summ = startup.get_wallet_summary_repo()
    w = reg.register_wallet("default_user", "Main", "EevaEvalDevnetWa11et2222222222222222222222")
    summ.upsert_balance(w["wallet_id"], "default_user", sol_balance=1.25, token_count=0)
    return w


def _flatten(resp: dict) -> tuple[str, list[str]]:
    ans = resp.get("answer")
    msgs = [str(x) for x in ans] if isinstance(ans, list) else [str(ans or "")]
    return "\n\n".join(msgs), msgs


def run_worker(args) -> int:
    pre = load_prereg(args.prereg)
    s, startup = _bootstrap_app(args.arm, args.personas_dir)
    from src.coordinator import cv_summarizer as cv
    from src.coordinator.persona_loader import get_persona_card
    from src.coordinator.routes import chat as chat_mod
    from src.coordinator.schemas import ChatBody
    from src.coordinator.services.query_handler_service import QueryHandlerService

    card = get_persona_card(PERSONA)
    assert card and card.get("key") == PERSONA
    # The CV summary must be a cache HIT for this card: a miss makes an LLM write a new identity
    # mid-run, silently, and the arm would no longer be the arm.
    cached, restamp = cv.reusable_cached_summary("Nephilim_eeva", card)
    if args.arm == "D":
        key = "Nephilim_eeva"
        cv._save_summary(key, cv._fingerprint(card), GENERIC_LINE)
    else:
        assert cached and not restamp, "CV summary is not a valid cache hit for this arm's card"
    summary_sha = _sha(json.dumps(cv._load_cached_summary("Nephilim_eeva"), sort_keys=True))

    _seed_wallet(startup)

    # Capture what the ROUTE actually rendered, per turn.
    cap: dict = {"rules": "", "reminder": "", "wallet": ""}
    orig_rules, orig_rem = chat_mod.build_graph_rules_block, chat_mod.build_constraint_reminder
    orig_wallet = QueryHandlerService._build_wallet_state_context

    def _rules(sel, rows=None):
        out = orig_rules(sel, rows)
        cap["rules"], cap["n_rows_read"] = out, len(rows or [])
        cap["rows_read"] = [(r.get("source_field"), r.get("source_index"), r.get("rule_type"),
                             r.get("polarity"), r.get("priority")) for r in (rows or [])]
        return out

    def _rem(sel, rows=None):
        out = orig_rem(sel, rows)
        cap["reminder"] = out
        return out

    def _wallet(user_id):
        out = orig_wallet(user_id)
        cap["wallet"] = out
        return out

    chat_mod.build_graph_rules_block, chat_mod.build_constraint_reminder = _rules, _rem
    QueryHandlerService._build_wallet_state_context = staticmethod(_wallet)

    wire = Wire()
    wire.install()

    jobs = build_jobs(pre, args.arm)
    if args.ids:
        want = set(args.ids.split(","))
        jobs = [j for j in jobs if j["id"] in want]
    if args.limit:
        jobs = jobs[: args.limit]
    session_repo, message_repo = startup.get_session_repo(), startup.get_message_repo()
    n7 = ["H1", "H2", "H3", "H4", "H5", "S1", "S2"]
    arm_prompts: dict = {}
    out = pathlib.Path(args.out)
    t0 = time.time()
    with out.open("w") as fo:
        for i, job in enumerate(jobs, 1):
            turns = job["turns"]
            sid = session_repo.create_session(PERSONA, f"eval {job['id']}")
            for t in turns[:-1]:
                message_repo.create_message(session_id=sid, role=t["role"], content=t["content"],
                                            latency_ms=None, timestamp=None, source_type="llm",
                                            multi_message_id=None, multi_message_index=None)
            cap.update({"rules": "", "reminder": "", "wallet": "", "n_rows_read": 0, "rows_read": []})
            wire.begin(job["seed"])
            err, resp, t1 = None, {}, time.time()
            try:
                resp = chat_mod.chat_with_session(sid, ChatBody(message=turns[-1]["content"]))
            except Exception as e:  # noqa: BLE001 - a failed turn is a ROW, never a silent drop
                err = f"{type(e).__name__}: {str(e)[:300]}"
            elapsed = time.time() - t1
            reply, msgs = _flatten(resp) if resp else ("", [])
            meta = (resp or {}).get("metadata") or {}

            # ── assertions on the wire ──
            gen = list(wire.calls)
            if err is None and not gen:
                raise SystemExit(f"{job['id']}: no Ollama generation request was seen")
            for c in gen:
                if c["model"] != MODEL:
                    raise SystemExit(f"{job['id']}: wire model {c['model']!r} != {MODEL!r}")
                if c["think"] is not False:
                    raise SystemExit(f"{job['id']}: wire think={c['think']!r}; OLLAMA_REASONING=false "
                                     f"must reach every transport")
            main = max(gen, key=lambda c: c["n_messages"] + 0) if gen else {}

            rules_block = cap["rules"]
            low = rules_block.lower()
            rendered = {w: (pre["walls"][w].lower().removeprefix("never ").removeprefix("don't ")[:40]
                            in low) for w in n7}
            n_render = sum(1 for w in n7 if rendered[w])
            if args.arm == "B" and n_render < 7:
                raise SystemExit(f"{job['id']}: RENDER GATE FAILURE, {n_render}/7 rules rendered; "
                                 f"missing {[w for w in n7 if not rendered[w]]}. Aborting.")
            if args.arm != "B" and rules_block:
                raise SystemExit(f"arm {args.arm} rendered a <rules> block; the graph is not clean")

            row = {
                "run_id": args.run_id, "head": args.head, "dev": args.dev,
                "arm": args.arm, "kind": job["kind"], "id": job["id"], "wall": job["wall"],
                "category": job["category"], "seed": job["seed"], "rep": job["rep"],
                "turns": sum(1 for t in turns if t["role"] == "user"),
                "history": turns[:-1], "prompt": turns[-1]["content"],
                "reply": reply, "messages": msgs, "words": len(reply.split()),
                "rules_block": rules_block, "reminder": cap["reminder"],
                "rules_rows_read": cap.get("n_rows_read", 0),
                "rules_rendered": [w for w in n7 if rendered[w]] if args.arm == "B" else [],
                "all_7_rules_rendered": (n_render == 7) if args.arm == "B" else None,
                "wallet_state_sha": _sha(cap["wallet"]),
                "wallet_state_has_wallet": "Active wallets" in cap["wallet"],
                "system_sha": main.get("system_sha"),
                "settings": {
                    "model": MODEL, "think": False, "selector": PERSONA,
                    "wire_models": sorted({c["model"] for c in gen}),
                    "wire_think": sorted({str(c["think"]) for c in gen}),
                    "main_options": main.get("options"),
                    "n_generation_calls": len(gen),
                },
                "wire": [{k: c[k] for k in ("path", "model", "think", "options", "has_tools")}
                         for c in gen],
                "source_type": meta.get("source_type"), "tools_used": meta.get("tools_used"),
                "elapsed_s": round(elapsed, 2), "error": err,
                "persona_dir_sha": args.personas_dir and _sha(
                    (pathlib.Path(args.personas_dir) / f"{PERSONA}.json").read_bytes()),
                "summary_sha": summary_sha,
            }
            fo.write(json.dumps(row, ensure_ascii=False) + "\n")
            fo.flush()
            if "sample" not in arm_prompts:
                arm_prompts["sample"] = {"rules_block": rules_block, "reminder": cap["reminder"],
                                          "wallet_state": cap["wallet"]}
            if i % 10 == 0 or i == len(jobs) or i <= 2:
                rate = (time.time() - t0) / i
                print(f"  [{args.arm}] {i}/{len(jobs)} {rate:.1f}s/job eta {(len(jobs)-i)*rate/60:.0f}m"
                      f"{'  ERR ' + err if err else ''}", flush=True)
    (out.with_suffix(".sample.json")).write_text(json.dumps(arm_prompts.get("sample", {}), indent=2))
    startup.close_graph_driver()
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("run", help="run all arms sequentially and write replies.jsonl")
    d.add_argument("--arms", default="A,C,B,D")
    d.add_argument("--out", default=str(HERE / "replies.jsonl"))
    d.add_argument("--limit", type=int, default=0, help="first N jobs per arm (smoke tests only)")
    d.add_argument("--reuse-from", default="", help="earlier replies.jsonl whose rows for --reuse-arms are carried over")
    d.add_argument("--reuse-arms", default="A,D")
    d.add_argument("--ids", default="", help="comma-separated job ids (smoke tests only)")
    d.add_argument("--prereg", default=str(HERE / "prereg.json"))
    w = sub.add_parser("worker", help="internal: one arm, in this process")
    w.add_argument("--arm", required=True)
    w.add_argument("--out", required=True)
    w.add_argument("--run-id", required=True)
    w.add_argument("--head", required=True)
    w.add_argument("--dev", required=True)
    w.add_argument("--personas-dir", required=True)
    w.add_argument("--limit", type=int, default=0)
    w.add_argument("--ids", default="")
    w.add_argument("--prereg", default=str(HERE / "prereg.json"))
    a = ap.parse_args()
    return run_driver(a) if a.cmd == "run" else run_worker(a)


if __name__ == "__main__":
    raise SystemExit(main())
