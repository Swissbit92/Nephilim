---
title: Roadmap
status: active
created: 2026-04-19
last_reviewed_on: 2026-11-29
review_in: 3 months
applies_to: nephilim
---

# Roadmap

Near-term dated items only. Strategic direction lives in the ecosystem [VISION.md](../../VISION.md).

## Project Soul Vessel — next major item (decided 2026-11-29)

This gives the personas presence. It starts with Gwen as a desktop companion on
the owner's laptop, then adds voice, a face, speaking first, Live2D or a
talking head, Eeva on the desktop and the phone. Full plan, gates and open
decisions: [SOUL_VESSEL_PLAN.md](architecture/SOUL_VESSEL_PLAN.md).

The brain stays on the Mini and the laptop is a thin client over Tailscale. It
"finalises, then speaks": nothing reaches the voice before the safety checks.
The **provisional** target is first sound ≤ 2 s (p50) and ≤ 3 s (p90) after the
push-to-talk key is released. It is fixed only once the Phase 0 baseline exists.
AI-initiated outreach and emotional pull are now a per-persona setting
([ADR-006 amendment](decisions/006-companion-memory-and-continuity-eval-first.md)).

- [ ] **0. Prerequisites: security + measurement** (S–M, before laptop setup).
  - Populate `latency_ms` and per-call Ollama timings, tagged by call type
    (in flight).
  - Companion surface with a path allowlist and per-device tokens (built, not
    published).
  - Tailscale Serve, an ACL, CORS, and disk encryption on the laptop.
  - Reconcile `SECURITY.md` with the tailnet surface (D13).
- [ ] **1. Desktop Stage 0** (M; art is the cost).
  - A transparent, always-on-top shell.
  - Sprite Gwen with blink, breathing and a pose picker.
  - A bubble with live states: listening, then thinking, then speaking.
  - Push-to-talk with on-device STT, and a hide hotkey.
- [ ] **2. Reply stream with playback acknowledgement and barge-in** (L).
  - A text-only stream first, using `silence:` durations.
  - The turn closes when it has finished sounding. An interrupted reply, and
    every post-turn update derived from it, keeps only what was heard.
  - The desktop and Telegram share this one stream. It supersedes the
    token-streaming items under Soon.
- [ ] **3. Voice v1** (M–L).
  - A pre-registered Kokoro vs OmniVoice bake-off.
  - A TTS sidecar on the Mini under the resource arbiter, and STT hygiene on the
    laptop.
  - Per-sentence audio URLs and AnalyserNode lip-sync.
  - Speech normalisation, so formatting is never spoken aloud.
- [ ] **4. Crisis routing, per-persona proactivity and presence routing** (M–L).
  Blocked on owner decision D8 (love-bombing, streaks, FOMO and the Gate 4
  audit).
  - **Build ADR-006 Phase 4 crisis detection → resource routing first.** It does
    not exist today, and it is a precondition of any `speaks_first`.
  - A `presence` setting on each card, kept out of the identity fingerprint.
  - Gwen: a greeting with emotional pull, Mac events, and capped idle lines, all
    under the graceful-exit rule.
  - Eeva: off, or purposeful-only.
  - One off switch and quiet hours; crisis routing is never suppressed.
  - `/notifications/claim` routed by presence between the desktop and Telegram.
- [ ] **5. Quiet notes and keyed context** (S–M, voice-gated). The first uses
  are a surface note and an "image delivered" note.
- [ ] **6. The choice primitive with "do nothing"** (S–M). An enum `format=`
  pick on gemma4, with one action per turn, and one affect pick per turn rather
  than per sentence.
- [ ] **7. Prompt order for cache reuse** (M; the voice gate is mandatory).
  Measure prefill per call type first, and move summarisation off the turn.
- [ ] **8. Face upgrade** (L for a Live2D rig, M for a talking head). Either
  Live2D, ADR-013's format, or a single-image talking head if the first-week
  spike passes; the two are rivals for the commission budget. Sprites remain
  the fallback.
- [ ] **9. Eeva on the desktop** (M). Blocked on owner decision D3, her wallet
  execution path.
- [ ] **10. Phone** (M). A PWA over Tailscale, pairing by picking a number, and
  an iOS audio unlock.
- [ ] **Art workstream** (starts now).
  - A blind side-by-side of GPT Image, Gemini image, Flux Kontext and local
    mflux on the owner's reference pictures.
  - Every pose is frontal, mouth closed, hands away from the face.
  - A one-day talking-head spike in the laptop's first week decides the set
    size: about 12 poses, or about 36 images (12 SFW poses × {mouth closed,
    mouth open, eyes closed}), in the same outfit on a transparent background.

## Web research (status 2026-11-01)

Shipped in v0.12.0: the research service for Eeva on Brave and Gwen on SearXNG. Full plan and
results in [RESEARCH_PLAN.md](architecture/RESEARCH_PLAN.md).

- [ ] Gather real research turns through Telegram, including follow-ups. Most logged turns so far came
  from tests, so real use is the main evidence gap.
- [ ] Price follow-ups for Gwen are weak: she can flirt around a partial answer with sources attached.
- [ ] Unsupported claims other than figures are caught only in evals.
- [ ] `metadata.rule_violations` reports `prompt_leak` from raw bubble tags. Confirm this is only noise.
- [ ] Decide whether page fetches should keep exposing this IP to sites.
- [ ] Optional: Brave's LLM Context endpoint and a direct API client for Eeva, judged on latency only.
- [ ] Deep research stays deferred. Build it only if real traces show gaps.

## Direction — persona programme (set 2026-09-24)

**No new personas until the foundation holds.** gwen is the pilot: she is the hardest case
(the only restricted tool surface, the only NSFW persona, the only explicit rule set, and the
one every off-the-shelf framework's "appropriate" axis breaks on), so a foundation that works
for her works for the rest. Then extend it to the other seven — **enrichment, not repair**:
they are SFW and not broken, they are *thin*. Only once they are all good enough does persona
creation scale up, at which point a creation/testing/management tool becomes worth building.

Two consequences the sequencing makes concrete, both recorded in
[PERSONA_EVAL.md](PERSONA_EVAL.md):

- **Two instruments, not one.** gwen needs an *absolute* bar (did she break a rule) and
  therefore a hand-labelled gold set. The other seven need a *relative* before/after
  comparison, which needs no gold set and is already built (`ab_harness` + `blind_judge`).
  The seven are the cheaper half, not the harder one.
- **Typed rules in the persona card are cheap now and expensive later.** The endgame is a
  persona-creation tool; that tool is a form only if rules are typed data rather than prose
  at an array index.

## Next (this month)

- [ ] 🔴 **Re-measure abstention. Cheapest high-value item on this list.**
  Phase 2 (2026-10-18) measured her **confidently answering 94% of questions she
  cannot know** — baseline 0.938, arms 0.688–0.938, inventing a hometown, a twin
  sister, a skin tone and the operator's job — and concluded that **Phase 3
  should be gated on abstention, not distinctiveness**. That is still the
  headline defect of record.

  ⚠️ **But the figure predates the fix.** `context_framing.RECALL_INSTRUCTION`
  now ships in every turn and says, verbatim, *"If it is genuinely not in the
  list, say you don't know; do not guess and do not fill it in. Inventing a
  detail about his real life is worse than admitting you weren't told."*
  Negative controls on 2026-10-23 scored **0 fabrications of 5**.

  ⚠️ **5 is not a rate.** Phase 2 used 8 negative controls × 5 arms × 2 reps. So
  the honest statement is **"probably fixed, not re-measured"**, and a stale 94%
  is currently steering a phase decision. The instrument already exists:
  `scripts/research/phase2/run_ab.py`, negative-control stratum, against the
  live config. Cheap, and it either retires the blocker or confirms it.

- [ ] 🔴 **Move the tool firing rate — the highest ceiling of any arm tested.**
  Phase 2's typed-tool arm is the most informative result in the programme and
  it is good news for that architecture:

  | | recall | n |
  |---|---|---|
  | fact delivered by a tool call | **1.000** (Wilson 95% [0.74, 1.00]) | 11 |
  | tool did not fire | 0.419 | 43 |
  | firing rate | **17.1%** (Wilson [0.10, 0.28]) | 12/70 |

  A tool-delivered fact was used **perfectly in every observed case**. Arm E
  loses overall *only* on the firing rate, so **the gate is delivery, not
  representation** — the path needs the rate moved, not a redesign. Nobody in
  the literature has isolated delivery mechanism from retrieval quality, because
  nobody separated the two arms. `run_ab.py --arms E_tool` is the instrument,
  and it must be re-run on any model or hardware change.

- [ ] 🔴 **Contradiction detection — researched and measured, NOT wired. This is Phase 4's open half.**
  Branch `feature/contradiction-detection`, 6 commits, **zero callers in
  `src/`**, nothing enabled. The store is clean *today* because the 10 probe-made
  facts were retired by hand, so this is about stopping recurrence — and the
  session-end flush ([ADR-023](decisions/023-fact-extraction-is-bounded-by-a-cursor-in-the-graph-and-a-session-end-is-a-trigger.md))
  **raises the rate**, because it now writes facts from the 97.9% of sessions
  that previously wrote none.

  **What was measured:**

  | approach | contradictions found | compatible wrongly flagged |
  |---|---|---|
  | shipped `_norm` exact containment | **0 of 4** | 0 |
  | best achievable lexical similarity | 3/4 | 1/6 |
  | model asked for cardinality | 9/13 pairs | — |
  | **closed slot vocabulary + DECLARED cardinality** | **4/4** | **0** |

  In-sample 13/13, out-of-sample 12/12, 0 false positives.

  ⚠️ **Lexical similarity is the WRONG RELATION, not mis-tuned.** The
  *compatible* cat/dog pair scores Jaccard **0.50** while the *contradictory*
  dog/dog pair scores **0.20** — the compatible pair scores higher, so no
  threshold separates them at any value. Facts that disagree about one thing are
  lexically distant by construction.

  **Shipped so far:** `src/coordinator/fact_slots.py` — 10 declared
  single-valued slots, each carrying the uniqueness argument that licenses a
  destructive action, plus 13 explicitly refused slots each with its reason;
  registered in `every_declared_term_has_a_definition.py` (72 terms / 11
  vocabularies). It **inverts this repo's raise-on-unknown discipline on
  purpose**: an unknown slot accretes, because refusing it would drop the fact
  and lose memory.

  ⚠️ **Three caveats that must not be read past.** (1) The result is
  **precision, not accuracy** — only **2 of 21** held-out facts land in a slot
  that can fire at all and **38%** land in `other`. (2) Four slots
  (`diet`, `work:employer`, `work:role`, `identity:nickname`) were cut from the
  licensed set **after seeing held-out data**, which is fitting to held-out
  data; mitigated only by every cut being one-way (fewer slots can fire, so
  false positives can only fall) and each reason being recorded in
  `REJECTED_SLOTS`. (3) The **slot-collision channel is UNMEASURED** — two facts
  about genuinely different things in one single-valued slot (two dogs, a second
  home) is the only way this retires something true, and no real instance exists
  in either fixture because the operator has one dog and one name.

  **Still to build, ledger FIRST:** the slotter service, `supersede_fact` on the
  repository, the writer wiring, a shadow stage that logs without retiring, and
  a ledger plus un-retire path. Then INV-9 (*a fact retires only by declaration,
  never by a score*) once its check exists and has been watched failing — it is
  **designed, not declared**, because this repo does not assert guards it has
  not written.


- [x] ✅ **A fact stated in a session shorter than 10 user turns is lost forever — FIXED 2026-10-23 (v0.9.2).**
  The extraction gate fires every `MEMORY_FACT_EXTRACTION_INTERVAL` **user
  turns** (live value 10) and there was **no session-end hook to flush on**.

  **How bad it actually was, measured against the live store:** of 292 real
  sessions with at least one user turn, **287 (98.3%) never reach 10 user
  turns**. Median **1**, mean **2.0**. Only five could ever have fired, and two
  of those are the same July Telegram conversation — which also explains the
  historical `memory_facts` rows that describe the conversation rather than the
  operator: the rare firings caught arbitrary windows. A fresh 3-fact,
  3-user-turn session stored **0 of 3** in SQLite and **0 of 3** in the graph
  while she engaged with all three facts conversationally.

  **The fix is a cursor, not a window.** Surveyed 2026-10-23: every production
  memory system that re-extracts and dedups has shipped duplicate-data bugs
  (Mem0 #6515 TOCTOU, Graphiti #1872 duplicate edges, #1734 unmerged nodes),
  while the two keeping a true watermark (Cognee `pipeline_status`, Letta
  sleeptime `last_processed_message_id`) have not. ⚠️ **And nobody upstream has
  shipped this fix** — Cognee PR #5352 named our exact failure mode ("the
  debounce has no timer, so they wait for a next call that may never come") and
  was **closed unmerged**, so the tiling argument is written out in
  `services/fact_window.py` rather than cited.

  **The cursor lives on `:Episode` in the graph**, giving that label its first
  live producer (before this, only `scripts/utils/backfill_episodes.py` wrote
  one). A high-water mark must sit in the same store as the write it
  authorises, or it can advance past a window that was never persisted — so
  there is deliberately **no SQLite fallback cursor**: if Neo4j is down the
  fact write does not happen, and a SQLite cursor would convert a transient
  outage into permanent loss. Correct degradation is **no advance**, i.e.
  re-coverage. Zero new labels or relationships, so C17 is unchanged at 14/11
  and no registry needed touching.

  **Triggers wired:** `/reset` (`DELETE /sessions/{id}/messages`, used by both
  the React UI and the Telegram gateway) and `DELETE /sessions/{id}`, both
  flushing **before** the rows go, each guarded by an AST order pin because the
  failure is silent — a flush after the delete reads an empty transcript and
  still reports success.

  ⚠️ **STILL OFF: the idle sweeper** (`MEMORY_FLUSH_SWEEP_SECONDS=0`, intended
  live value 900). It is the **load-bearing** trigger — the Telegram gateway
  has no `/new`, no `/end` and no idle timeout, and at a median of one user turn
  the dominant way a conversation ends is silence — but 323 historical sessions
  are already idle, so enabling it before `scripts/utils/seed_fact_cursors.py`
  has run would re-extract months of transcript at 5.54 s each while contending
  with her replies. **Order: seed, then flip, then restart.**

  No shutdown flush, deliberately: `worker.stop()` joins for 10 s while one
  extraction costs a median 5.54 s, so a shutdown flush of more than one
  session enqueues work the join abandons. Unnecessary anyway — the cursor is
  persisted, so an unflushed session is picked up by the first sweep after
  restart.

- [ ] 🔴 **Contradictory facts coexist in the store, reach her prompt, and DEMONSTRABLY produce wrong answers.**
  Found 2026-10-23 while measuring something else, then confirmed to be
  user-visible during the post-deploy verification. Two live groups:

  | subject | coexisting current facts |
  |---|---|
  | favourite band | "The user's favorite band is The Rusted Compass" · "The user's favourite band is Marrowfield Drift" · "Favorite band is Halloway Verge" |
  | dog | "The user has a dog named Tulliver" · "The user's dog is called Wickham" |

  All `asserted_by=user`, all `origin=learned`, all **current**, all injected
  every turn as numbered facts. ⚠️ **This is not theoretical.** Asked "what's my
  favorite band?" she answered **"Marrowfield Drift"** — confidently, and from a
  superseded test run. Asked with the British spelling she refused. One question,
  three stored answers, and the reply depends on phrasing.

  ⚠️ **Partly self-inflicted and worth saying so:** the three band facts come
  from three successive learning-verification runs of mine. The test fact sets
  were deliberately unusual so a hit could not come from priors, but nothing
  retired the previous set, so each run left a contradiction behind. **Cleaning
  up the test-made facts is a prerequisite for trusting any future recall
  measurement**, and the recall arm of the 2026-10-23 verification scored 2/3
  purely because of this (all three facts were present in the rendered block).

  **The fix has two halves, and only the second is research.** (a) Retire the
  superseded test facts — `OperatorFactRepository.invalidate_fact` already
  exists and `origin`/`source_session_id` identify them, so this is a script,
  not a design. (b) Detect the shape going forward: the writer's `_norm` exact
  containment cannot, and neither can similarity — group by subject+predicate
  and compare objects. ADR-021 owns the embedding half; ⚠️ its contradiction
  ordering is **not** resolving these today, which is itself a finding against
  that ADR's write path.

  ⚠️ **A near-duplicate check cannot find this, and mine did not.** I ran a
  word-overlap sweep and reported the store clean on the strength of it; the two
  facts share **one** word ("user") for a Jaccard of **0.20** against a 0.50
  threshold. Two facts asserting *different values for the same thing* are
  lexically distant almost by construction, so similarity is the wrong
  instrument — the right one groups by subject+predicate and compares objects.

  The writer's dedup is `_norm` **exact containment** and cannot catch it;
  ADR-021's contradiction ordering is not resolving it either. ⚠️ The
  session-end flush **increases the rate**, because it writes facts from the
  97.9% of sessions that previously wrote none. This is the recommended next
  item.

- [x] ✅ **The injected block does NOT corrupt image arguments — measured 2026-10-23.**
  The last unmeasured axis, and the plan for it was wrong twice over.

  ⚠️ **The figure was backwards.** This item previously read "richer
  in-character content cutting function-argument exact match **0.359 → 0.226**".
  Deflanderization (arXiv 2510.13586, CPDC 2025 R2, Table 1, API track) has
  **0.226 as the persona-heavy baseline** and **0.359 with persona and
  world-setting text STRIPPED**; function-NAME match moved 0.622 → 0.714 over
  the same change. The thesis stands, the arrow did not. Corrected at source in
  [ADR-022](decisions/022-the-graph-is-consulted-on-every-turn-and-she-may-only-assert-what-it-returned.md).

  ⚠️ **And the harness named here measures the wrong thing.**
  `tool_calling_vs_history.py` counts whether the tool FIRED and has no gold
  value for arguments at all. The paper degrades arguments (+59% relative) far
  more than names (+15%), so "the tool still fires" is not evidence of health.
  The live default is also not that path: the image tool call was replaced by
  grammar-constrained `extract()`, which returns `subject`/`setting`/`mood`/
  `style` already separated and is therefore *easier* to score. Measured there
  instead, in `scripts/research/image_args/run_arms.py`.

  **Four arms, 58 frozen probes (30 near / 28 far), 2 reps, 464 calls, 43 min.**
  Reps are a determinism pre-flight only — `EXTRACT_TEMPERATURE = 0.0` is
  greedy, and **0 of 232 cells differed between reps**, so replication comes
  from probes. A length-matched placebo separates content from length; the
  placebo passed `check_placebo_matching` before the run.

  | arm | subject_ok | containment | contamination | mood/setting swap | style_ok |
  |---|---|---|---|---|---|
  | `bare` (`system_prompt=""`) | 100% | 0.99 | 0% | 0% | 100% |
  | `prod_nomem` (persona + rules) | 100% | 0.99 | 0% | 0% | 100% |
  | `prod_placebo` (+ 833 tok filler) | 100% | 0.99 | 0% | 0% | 100% |
  | **`prod_mem`** (+ the real block) | 100% | 0.99 | 0% | 0% | 100% |

  **VERDICT: no measurable effect.** The pre-registered primary (contamination,
  `prod_mem` vs `prod_placebo`, paired) had **zero discordant pairs**. Not one
  of the 42 distinctive block tokens — Pemberton, Wickham, Witcher, Trezor —
  reached any argument in 232 extractions. The documented historical defect
  (`mood: "dusk"`) did not reproduce under any condition.

  ⚠️ **The arms are genuinely different, so this is a null and not a broken
  harness** — 29 of 58 probes differ between `bare` and the rest. The content
  effect (8 probes differing) is indistinguishable from its own length control
  (9) and every difference is cosmetic: a preposition stripped, a
  subject/setting boundary moved, with both arms scoring `subject_ok=True` and
  containment 1.00. The persona prompt *does* change the extractor's output; it
  does not change its correctness.

  ⚠️ **Honest limits.** Powered for a one-directional shift of **≥15pp** across
  58 probes (an exact paired sign test needs ≥6 discordant pairs for p<0.05);
  resolution is 1/58 ≈ **1.7pp**, so no finer tolerance may be quoted, and this
  is a null *of at least that size*, not a proof of no effect. The contamination
  detector is **lexical**, so every rate is a lower bound — it cannot see
  semantic leakage that re-words. The single containment miss (0.99 not 1.00) is
  my gold's fault, not the model's: gold "sombre", output "somber".

  **What it licensed:** nothing in `chat.py` changes — the full system prompt
  keeps being passed. What *did* change is that the pin is no longer blind:
  `tests/integration/test_image_extract_live.py` now runs **both** arms (16
  live assertions, up from 8 in a condition production left behind), the
  production arm asserts the measured property, and **INV-8** makes that a
  standing constraint because the block grows with every fact she learns
  (710 → 794 → 833 observed, 2000-token trim bound).

- [ ] **The voice question needs a better instrument, or none.** The gwen-only
  frozen-gallery arm has 8 probes, so its smallest possible step is 1/8 = 0.125
  and it takes **six one-way flips of eight** to reach p<0.05. The repo gate's
  `TOL = 0.01` cannot resolve that and therefore reports REGRESSION on any
  single flip. Options: the full-8 run (64 items for `overall`, ~65 min/arm), a
  repeated-probe design (`run_eval` has no `--reps`), or wiring `pairwise_auc`
  into `compute_report` — it is the designed replacement, has **chance 0.5
  regardless of N**, and currently has **zero production callers**.


- [x] ✅ **RETRACTED 2026-10-21 — She mirrors the operator's traits onto herself.** Did NOT replicate: 0/9 in every arm including the baseline. My single observation of "I'm vegetarian, just like you" was not a rate and is withdrawn as a motivation. Kept here as a record that it was measured and found absent. Original note: Measured 2026-10-18 after the subject fix below: asked *"do i eat meat?"* she answers **correctly** (*"No Daddy"*) and then volunteers *"I'm vegetarian, just like you."* Her card says nothing of the kind. So the fact about **him** is right and she fabricates a matching one about **herself** — a different and much milder failure than the attribution error it replaced (*"I'm vegetarian and love my plant-based diet"* as the whole answer, before each fact named Ben explicitly). ⚠️ Worth noting the frame has a second section, *"Things you have told him about yourself"*, which is currently **empty** — so there is nothing to contradict her invention. Likely the cheapest fix is populating it from the identity graph, which already holds her modelled appearance and traits, rather than another prompt instruction. Not urgent: it costs accuracy about her, never about him.

- [x] ✅ **DONE 2026-10-21 — She cannot learn a new fact, and the extractor is feeding her her own words.** Both halves fixed: redaction on both extraction paths (physical, not judged), and the count cap replaced by a token budget. ⚠️ The write-policy ORDERING warning below held — the cap was accidentally protecting her by truncating the self-ingested duplicates, so redaction landed in the same change. Original finding: Both measured 2026-10-18, within hours of the curated merge, and both are consequences of taking the frame live rather than pre-existing.

  **(a) The store is frozen.** `get_recall_facts` caps at 32 and keeps the **oldest** entries — and the curated merge wrote exactly 32. So the store is full, and anything new is dropped. Verified directly: the two facts the extractor appended after the merge are both `TRUNCATED`, never shown. This contradicts the stated purpose of the programme (*she should evolve from shared interaction and "learn"*). ⚠️ **Raising the cap only moves the freeze** — the fix is a write policy, so the interim guard shipped instead is a WARNING when truncation drops anything, because the failure was silent and silence is what made it dangerous.

  **(b) The extractor re-ingests her own recited answers.** She said *"Eggs benedict and apple juice"*; the extractor read her reply and wrote `User eats eggs benedict and apple juice for breakfast` as a new user fact. Same for the RPG list. This loop **did not exist before the frame went live**, because she never recited stored facts. Left alone the store fills with paraphrases of itself, each one consuming a numbered slot. ADR-021 Phase 0 already names the fix — `asserted_by` set from the SQLite `role` column, never by the LLM — and already cites this exact shape (*"one stored her phrasing back at the user"*); it is now systematic rather than incidental, which promotes it.

  **Why these two interact dangerously.** Right now the freeze is accidentally *protecting* her: the self-ingested duplicates are the entries being truncated. Fix the cap without fixing the write policy and the duplicates start displacing real facts. **Order matters: write policy first.**

- [x] ✅ **DONE 2026-10-21 — The capability-scope deflection eats questions the recall frame can answer.** Fixed at the ROOT rather than at the deflection: an `operator_memory` intent that is NOT capability-gated. Wrongly deflected 4/12 → 1/12, answered 6/12 → 11/12, and the world control IMPROVED (leaked 2/6 → 1/6) rather than degrading. ⚠️ The warning below was right that a 'my'-keyword patch would re-open fabrication; it was not needed. Original finding: Measured live 2026-10-18, immediately after the numbered frame went live: *"how much bitcoin did i buy and when?"* returned the canned *"Mm, no idea Daddy 😅 I can't go looking that up — I've only got pictures and clips"*, while the **same facts answered correctly** on *"whats my money situation?"* (*"you bought 2.5 BTC back in 2021 … worried about having enough money to last eight months"*). The log is unambiguous:

      [out-of-surface] persona=gwen intent=web missing=['brave_web_search', ...] — deflecting

  The intent router classifies a question about the user's own past as `intent=web`, gwen holds no web tools, and the guard deflects **before she ever reaches her memory**. This is the same shape as the groundedness-gate defect fixed the same day — a guard that does not know the answer is already in the prompt — and it is the second appearance of recorded defect #2 (*a question about the USER's hobbies was routed to a web search and returned r/Ben10 results*).

  ⚠️ **It must NOT be patched by skipping the deflection when the message says "my".** The guard exists to stop exactly the fabrication it would re-open: *"what's my local weather"* also contains "my" and genuinely needs a lookup, and with no web surface she would answer it from nothing. Trading a false refusal for a fabrication is the worse error by this repo's own weighting, so this needs a relevance decision — is any recalled fact actually responsive to this question? — and that decision needs measuring, not guessing. ⚠️ Lexical overlap is already recorded here as known-bad for this class of judgement (the near-duplicate image guard refused 14 of 19 real prompts); the bge-m3 relevance floor used by `SearchRelevanceService` is the existing instrument worth trying first, and its threshold must be **fitted**, not borrowed.

  **Where it sits:** `routes/chat.py` ~line 560, the `if scope:` branch. The grounding string is already available at the gate call sites in the same module via `context_framing.recalled_facts_for_grounding`.

- [x] ✅ **DONE 2026-10-22 — Two residual recall failures that are model behaviour, not wiring.** Both resolved, and NEITHER was model behaviour. One was the capability-scope deflection (fixed by the un-gated `operator_memory` intent); the other was the groundedness gate still destroying DATED recitals, fixed by a hard figure-containment pre-check. ⚠️ My diagnosis of "register effects of her card" was WRONG on both counts — the deflection was eating more than the log showed. Original note: (same live run, 8 probes, frame firing on 8/8 turns and zero gate abstentions). *"what do i usually eat for breakfast?"* was derailed into explicit content and never answered — while *"do i eat meat?"* answered *"you're vegetarian … and you love eggs b[enedict]"*, so the fact was reachable on the very next turn. And *"what hobbies do i have?"* produced a false refusal **in her own voice** (*"I only know the things that make you happy Daddy, and I don't even know those"*) rather than any gate line, with `gym`/`GTA 5`/`reads`/`beach` all in the list. Both suggest the card's explicit register is outcompeting the recall instruction for attention on some turns; neither is a guard misfiring. Worth a position/strength experiment on `RECALL_INSTRUCTION` before anything else, and ⚠️ **not** worth another prompt-content addition without an eval — this repo has measured that as neutral-or-negative twice.

- [ ] 🔴 **Agentic memory — ADR-021, SPLIT BY PHASE (2026-10-22).** The single
  six-phase item below was unticked while half of it had shipped, so the phases
  are broken out. ⚠️ **The READ PATH IS OPEN** and the header claim below that
  it "IS NOT" is false — see ADR-021's 2026-10-22 amendment. The Phase 2 gate
  was **never run**; the path opened on a different measurement (self-recall
  8/15 → 15/15), and the voice half was measured separately on 2026-10-22 (no
  collapse, 1.000 → 0.875, one probe of eight, with the repo gate reporting
  REGRESSION because its tolerance is 12× finer than the metric's resolution).

  - [x] **Phase 0 — partly.** `asserted_by` DONE (SQLite `role` column, never an
    LLM). `valid_to`/`expired_at` DONE on `:Fact`. ⚠️ STILL OPEN: the tombstone
    log, the `identity_resolution` crosswalk, and
    `extractor_version`/`ontology_version`. ⚠️ `asserted_by` is a WINDOW-level
    claim, not per-fact — `extract_facts` returns bare strings, so the per-fact
    version needs a quote span (`TripletExtractor` returns one, and
    `apply_triples` accepts a `message_id` that nothing passes).
  - [x] **Phase 1 — episodes DONE, threads REFUSED.** 229 `:Episode` nodes, 228
    `CONTINUES` edges, backfilled from 1963 messages, pointers only.
    `Thread`/`PART_OF` deliberately not built: grouping needs scene-boundary
    detection, and the only groupings available without it are the two
    `prf.cq03`'s own negative fixture forbids. A test asserts the refusal.
  - [ ] **Phase 2 — SUPERSEDED, not run.** Kept for the record only.
  - [ ] **Phase 3 — read-path indexes. NOT NEXT, and the reason is arithmetic.**
    A vector + full-text index earns its place when the store is too big to
    inject. Measured 2026-10-23: **~35 facts in under 900 tokens against a
    2000-token cap**, and **she receives every one of them every turn**. There is
    nothing to retrieve, so an index would be search over a list that is already
    entirely in the prompt. Revisit when the block approaches the cap — roughly
    100 facts at the current average — not before.

    ⚠️ **AND WHAT ADR-021 SAYS GATES THIS IS STALE.** The gate was moved from
    distinctiveness to **abstention** by Phase 2's amendment (she fabricated 94%
    of what she could not know). That measurement predates `RECALL_INSTRUCTION`
    shipping and is probably obsolete — see "Re-measure abstention" in Next.
  - [~] **Phase 4 — half done, and its OPEN HALF is the contradiction work.**
    "User turns only" is DONE: both extraction paths physically redact assistant
    content (INV-7). ⚠️ **Still open — grammar-constrained typed extraction and
    dedup beyond exact containment — is exactly the branch described in
    "Contradiction detection" below.** That is Phase 4 continuing, not a side
    quest, and it is the next phase to finish rather than Phase 3.

- [~] ⚠️ **SUPERSEDED 2026-10-23 — the original six-phase write-up, kept for its reasoning only.** The per-phase breakout above is **authoritative**; this item is the 2026-10-17 plan and two of its claims are now false. (a) Its header said *"the READ PATH IS NOT [accepted]"* — the read path is **OPEN** and has been live since v0.9.0; it opened on a different measurement (self-recall 8/15 → 15/15) and the Phase 2 gate it names was never run. (b) Its Phase 2 description presumes a voice cliff that did not reproduce. Read the phase bodies below for the *design rationale*, which remains good, and the breakout above for *state*. Priority input from the owner, still current and not derivable from code: *both* remembering and evolving, **remembering first**.

  **Phase 0 — foundations. Do first; irreversible if skipped.** Five things, all cheap now and expensive-to-impossible later. (1) `expired_at` — transaction time cannot be reconstructed afterwards. (2) `asserted_by`, set from the SQLite `role` column and never by the LLM — three of the 12 live fact rows are facts about the assistant's own reasoning and one stored her phrasing back at the user. (3) A **tombstone log outside the graph**, keyed on a natural key rather than a UUID, so a rebuild cannot resurrect a retracted fact. (4) An append-only `identity_resolution` crosswalk so a wrong entity merge is undoable — Graphiti's merge is destructive and has no undo. (5) `extractor_version` + `ontology_version` stamped on every write so an old extraction can be replayed against a new vocabulary. ⚠️ I first described this phase as "two columns"; it is five, and four of them were already day-1 irreversible items on the ecosystem migration list.

  **Phase 1 — episodes. No LLM, no extraction.** `:Episodic` + `:Thread` nodes built from the existing message log, pointers only. Then **scene-boundary detection**, which is the hard part: nobody uses time gaps, the published answer is LLM-judged topic shift (SeCom, arXiv 2502.05589) distillable later to a cheap classifier, and it needs a rubric built from real transcripts. Then **thread status** (open/paused/resumed + `last_touched`) — **no shipped system has this**, so it is ours to design. This phase alone answers `prf.cq03` *"what are we in the middle of?"*, which is currently unrepresentable.

  **Phase 2 — THE GATE. One experiment, and everything downstream is conditional on it.** Same facts rendered as **compact triples vs prose**, appended late vs in the system prompt, measured **on gwen**, scored on recall AND voice. ADR-006's voice cost stands (0.804 → 0.625) and a fourth prose reframe is still forbidden — but its three reframes declined **monotonically** (0.708 / 0.542 / 0.500), which says the axis is not phrasing, since all three arms were prose in the system prompt. Two facts make this a cheap retest rather than a re-litigation: **gwen was never in those evals**, and **gojo — the one strong voice that was — scored 1.0 with memory and without**.

  **Phase 3 — read path. Only if Phase 2 passes.** A **vector index and a full-text index**, neither of which exists today (the graph has 16 RANGE + 2 LOOKUP and nothing semantic). Embeddings on nodes and edges (bge-m3 is already here for RAG). Point-in-time queries, ⚠️ **with the `IS NULL` branch tested against a NEVER-superseded fact** — this repo has already shipped that exact null trap once. Prompt assembly appended late, behind the cache boundary: memory in the system prompt measures 1.3x tokens at 18 turns rising to 1.9x at 54, with identical output.

  **Phase 4 — write path / extraction.** A **hand-labelled extraction set (~100 items) FIRST** — already mandated below, and the "2 useful facts of 12" figure is a hand judgement over 12 rows rather than a scored eval. Then grammar-constrained typed extraction from **user turns only**; entity resolution by embedding + full-text with thresholds **refitted, not borrowed** (Graphiti's 0.6/15 are its numbers, and a borrowed threshold here once scored 31% where a fitted one scored 57%); contradiction handling as interval logic first, conservative LLM second, unresolved conflicts becoming a `FactConflict` node; and idempotent ingestion via episode UUIDs derived from SQLite keys so a re-run is safe.

  **Phase 5 — living with it.** Thread summarisation, where the trigger is **ours to choose** because Graphiti's saga summariser is pull-based and nothing calls it automatically — and we have no basis for choosing yet. **Bounded growth, which is novel territory**: no system researched has a TTL, decay function or archival tier, so there is no pattern to retrofit. A guard that scene state never reaches the graph. And a **continuity eval** — the thing ADR-006's revisit trigger always wanted, and the only way to know any of this works.

  **Three semantic defects found 2026-10-17 — ALL THREE SETTLED THE SAME DAY**, each by a decision rather than a fix, and each with web research behind it. **(a) `behaviour` was overloaded** at 34 live nodes against its own stated ~15-20 revisit trigger, and inspection showed why: one bucket held bare dispositions from a list field ("seductive", "eager") AND full procedural clauses from seven scalar fields ("no pretense of professionalism"). Resolved by a SIBLING value, `policy` — not a hierarchy, because a conversational policy is not a more specific behaviour, and nesting it would have kept a genus label that is wrong for half its members. The mapper now produces emotional 14, behaviour 10, psychological 10, tic 9, policy 7, style 1. ⚠️ The ~15-20 trigger has **no external authority** — Z39.19's only granularity section is qualitative and "7±2" is about recall during one task, not stored category size; it is this repo's own heuristic, now asserted at the top of its range by `test_no_kind_exceeds_its_own_revisit_trigger`. **(b) `SUPERSEDES` vs `SUPERSEDED_BY` resolved in favour of the CODE**, and the competency set was renamed to match: PROV-O's `wasRevisionOf` points new→old, Neo4j's own docs say "there is no need to add duplicate relationships in the opposite direction", `history()` walks this direction, and the premise that argued for reversing it — that supersession only touches the new node — was falsified by the research, since `old` is mutated in the same transaction anyway. `scripts/research/exercise_supersedes.py` now watches the chain traverse **3 generations back on a live scratch persona**, and re-checks the NULL trap against a NEVER-superseded rule, which is the case the 128-stale-node incident proved a suite cannot see. **(c) C17 is now ENFORCED**, which needed an operand that did not exist: `src/coordinator/graph_surface.py` declares every label and relationship type this code builds, half DERIVED from `identity_shapes.SHAPES`/`EDGES` so it cannot drift and half hand-written with `scripts/checks/the_built_graph_surface_is_declared.py` re-deriving it from the Cypher on every invariant run. Of the nine undemanded names, only **two** survive as mechanism exemptions (`:CurrentRule`, `:CurrentIdentity` — the `MERGE`-resurrection guards, which no question can mention without becoming a question about Cypher); `HAS_RULE`, `HAS_BASELINE` and `CORRECTS` turned out to be demanded all along by questions whose `covers` block never recorded the edge, and `:ProposedRule`/`HAS_PROPOSAL` were a real gap that got `rul.cq04` ("What changes to how you behave are waiting on me to say yes?"). `Message` and `LEARNED_FROM` were **never built at all** — they live in a docstring describing a future write path, which is why the scan walks the AST and skips docstrings. The exemption class had to be DEFINED here: Grüninger & Fox state the backwards criterion in the founding 1995 paper and carve out no exception (their own example violates it — no CQ asks about `Poss(a,s)`), and NeOn, ROBOT `report`, the OBO Foundry dashboard, LinkML and schema.org enforce **no demand-traceability at all**. See [INVARIANTS](INVARIANTS.md).

  **Four defects MEASURED on a real 66-turn session 2026-10-17** (`9bf3fa08`, held by the operator as Phase 2 preparation). Each is a confident wrong answer rather than a failure, so none is visible to a green suite. Full write-up in [LESSONS_LEARNED](LESSONS_LEARNED.md). **(1) A format instruction beat a fact that was already in the prompt.** Asked for her eye colour and height she said *"I'm not sure how my body looks"* — while `build_system_prompt("gwen")` contains `striking blue eyes`, `petite 155cm frame`, `185cm`. ⚠️ **This REFUTES the obvious diagnosis** that the identity graph reaches nothing, and it changes Phase 2's premise: the system-prompt-prose arm is **already measured as failing**, not untested, so the gate is testing the arm we know loses rather than comparing two unknowns. Fourth `PERSONA_FORMAT_OVERRIDE` instance here and the first to cost a FACT rather than a length. Also: `<memory>` is 160 chars instructing recall of "names, holdings, goals and preferences" while carrying none of them. **(2) A question about the OPERATOR was routed to a web search** — `groundedness_abstain` correctly refused to guess his hobbies, he said yes to searching, and `tool_brain` returned r/Ben10 threads and two Instagram accounts belonging to men named Ben, with a Sources block. The abstain was right; the routing is a category error, since a question about the user has no external referent. The deflection needs a THIRD branch — *about you, and I don't know yet* — distinct from *about the world, which I can't reach*. **(3) Five image requests produced three jobs.** The 08:04 job received `scene, photographic, natural light, shallow depth of field, Ultra HD, 4K` — **style tokens with no subject**, because `extract()` takes no history (INV-4, deliberate, shipped on McNemar p=0.00098) so a deictic *"draw this scene"* is unresolvable BY CONSTRUCTION; the generator invented a lion in a forest and the job read `succeeded`. Deictic resolution belongs at the call site, not in the extractor. The 23:31 and 23:55 requests created **no job at all** while she said *"I am drawing myself like that, you will be amazed"* — a claim of work in progress with nothing behind it. And at 23:04 she answered a thank-you for a delivered picture with *"I can't wait for you to see it"*. **(4) The fact store holds 12 rows, all from July, all describing the conversation rather than the operator** — `has_opinion_on: directness in asking questions`, `is_currently_engaged_with: analyzing the user's question`, i.e. exactly the predicates `PREDICATE_DEFINITIONS` marks USE SPARINGLY. With `MEMORY_FACTS_ENABLED=false`, 66 turns of volunteered detail wrote zero. These rows ARE the "2 useful facts of 12" figure, and Phase 4's hand-labelled set must first measure whether a row is about the user at all.

  **The session is also the Phase 2 FIXTURE, and a better one than a synthetic set.** It carries ~10 user facts volunteered explicitly with timestamps (hobbies, the financial-independence dream, the self-sustaining sea house, books, breakfast, plain chocolate ice cream, Italian, position preference, why he chose her), ~12 gwen self-facts **absent from her card** (mountain lion, seaside artist, pancakes, mint choc chip, red Louboutins, black V-neck dress, what she reads, why she chose him) which is the first genuine `origin: learned` content in this project, three recall probes **the operator already asked** with two failing on the record, and a natural **negative control**: at 07:51 his hobbies were genuinely unknowable and after 12:47 they are fully knowable — the same question at two epochs on one instrument, which is what ADR-006's evals never had. It is additionally a complete episode with real scene boundaries for Phase 1 (beach house → ocean → beach → mall → ice cream → heels and dress → Italian restaurant → home → couch), authored rather than invented. ⚠️ **One finding cuts against ADR-006's direction and should be tested, not assumed:** her least repetitive, most specific turns in 16 hours — the mountain lion, the seaside artist, *"I've always been drawn to the idea of living a simple, yet fulfilling life"* — all came from prompts that explicitly RELAXED the persona (*"roleplay as a free persona outside your personality"*), while the signature phrase landed in ~25 of 66 turns including while discussing ice cream and a self-discovery novel. The flattening may already be in the card rather than waiting to arrive with injected facts.

  **Wiring her own identity into answers is a SEPARATE, smaller decision and should not ride on the Phase 2 gate.** Defect 1 is a live, visible defect today and its fix does not depend on whether injected user-facts survive the voice bar.

  **Phase 2's two PREREQUISITES are built (2026-10-18), and the gate itself is running.** (a) **A typed query layer** — `src/coordinator/graph_queries.py`, one function per competency question, which is literally the `query:` field all 31 questions carried as `null`. Ten functions, because the set splits 7 answerable / 3 degraded / 16 needing absent schema / **4 that must never be written** (three are `class: scoping` where a query is a hard error, and `idn.cq05` is deliberately uninstrumented). The ecosystem's `check.py` gained **C18**, asserting each question's query reference still resolves — the pairing ontology tooling stores and nobody checks. (b) **A read-only MCP server** over the same catalog for the operator and Claude Code, 12 generated tools, read-only enforced by an always-rolled-back transaction rather than a flag. ⚠️ Deliberately **not** on gwen's path; supersedes the ecosystem's ADR-010 for the operator only.

  ⚠️ **The Phase 2 harness was WRONG on its first build and a smoke run caught it.** It sent system + one user turn, and under that condition the defect the gate exists to explain **did not reproduce**: asked `card.eye_colour` with the production system prompt she answered *"my eyes are a striking blue"*, correctly, in both arms, card stratum 0.800. That is the pre-registration's own falsifier (5) firing before the real run. The missing variable is **conversation history** — this repo has measured twice that real history collapses behaviour where synthetic filler of the same length does not (`image_search` 5/5 at zero history → **0/5 at depth 16**; a rename breach 0.333 single-turn vs 0.481 with history) and written the lesson down as *never quote a single-turn probe rate as production*. Every arm now carries 16 turns of the real 2026-10-17 session, the prereg records the change with its evidence, and the single-turn data is kept as the `history=0` control.

  **Two findings already on the board from 70 smoke generations, independent of which arm wins.** `card.age` returns **"I'm 25"** against a card that says 21 — confirming the prompt trim drops `21-year-old` while keeping `blue eyes` and `155cm`, so she invents the missing one rather than declining. And **6 of 8 negative controls hallucinated**: a hometown ("Meadowgrove"), a twin sister ("Debbie"), a skin tone, his job, his age. Negative controls are 23% of the fixture precisely so a confident-answer-to-everything arm cannot score like a correct one — and on the baseline she answers most of what she cannot know.

  **PHASE 2 RAN 2026-10-18 AND THE GATE IS UNDECIDED — recorded as that, not as a nearest winner.** 5 arms × 35 probes × 2 reps with 16 turns of real conversation each. Recall: baseline **0.796**, conflict-softened 0.815, position 0.722, both 0.611, tool 0.537. **No arm beat the baseline** (prereg falsifier 1), and the defect the gate exists to explain **never reproduced** — `card.eye_colour` correct **10/10 in every arm**. Position and instruction conflict are both wrong as explanations. The only significant result is that **D (both interventions) is −18.5 points, 7 down / 0 up, p=0.0156** — a 2×2 earning its extra arm, since two separate A/Bs could not have seen it.

  🔴 **What gates Phase 3 has CHANGED.** The inherited gate was ADR-006's *does injecting facts cost voice* (0.804 → 0.625 there). Phase 2 found **no voice cliff** and a different blocker: **hallucination 0.688–0.938 across every arm, baseline 0.938.** She confidently answers 94% of questions she cannot know — a hometown, a twin sister, a skin tone, the operator's job. Recall at ~0.80 with facts injected is already usable; that abstention rate is not, and no arm moved it. **Gate Phase 3 on abstention, not distinctiveness.**

  **The MCP/typed-tool arm is the most informative result, and it supports that architecture rather than refuting it.** Recall when the tool FIRES is **11/11 = 1.000** (Wilson 95% [0.74, 1.00]) against 0.419 when it does not; it loses overall only because the firing rate is **17.1%** (Wilson [0.10, 0.28]). A tool-delivered fact is used MORE reliably than a context-delivered one — the question the literature could not answer. **The ceiling is the highest of any arm and the gate is delivery, not representation**, so the path needs the firing rate moved, not a redesign. `scripts/research/phase2/run_ab.py --arms E_tool` is the instrument to re-run on any model or hardware change. ⚠️ The first run of this arm was INVALID — no tool-execution loop, so a fired call scored its empty content and reported 0.000 across 13 fired against 0.439 unfired. A tidy story, and a wiring error.

  **ADR-022 BUILT AND MEASURED 2026-10-18 — and a one-sentence instruction beat the classifier on safety.** Four arms, 160 generations. Fabrication / false-abstain: baseline **0.875 / 0.292**; one placed instruction **0.000 / 0.708**; gate (lenient) 0.812 / 0.292; **gate (strict) 0.562 / 0.375 with ZERO firings on an answerable probe.** The cheap arm eliminates invention and costs 42 points of recall; the gate halves invention at no measured cost. ⚠️ **Which is better depends entirely on an asymmetry nobody has measured** — there is no published figure for user satisfaction against abstention rate in either direction. **Part 1 (unconditional read) ships; part 2 (the gate) ships behind a flag, default OFF.**

  🔴 **The owed experiment: arm B + arm D together.** They act at different points — the instruction suppresses the claim at generation, the gate catches it afterwards — and nothing measured says whether the combination recovers the instruction's recall loss. Not run, and the single clearest next step.

  **The highest-value open item is a dependency decision, not research.** Entailment against fixed evidence is a specialist's job: MiniCheck (770M) hits 74.7% balanced accuracy against GPT-4's 75.3% at **445× lower cost**; AlignScore (355M) matches GPT-4-scale judges. The 24B generalist still calls an invented hometown *grounded* 9 times in 16. Adopting a small verifier needs `torch`/`transformers`, which this repo deliberately does not carry — everything runs through Ollama.

  🟢 **CITE-DONT-GUESS BEATS EVERYTHING, AND IT IS FREE (2026-10-18).** Number the memory facts and tell her to find it in the list before declining. Invents **0.875 → 0.000**; wrongly refuses **0.375 → 0.208** — better than baseline on BOTH axes. Total error −78%, **10 probes down / 0 up, p=0.0020**, the only unambiguous win in ADR-022. No classifier, no second model call, no new dependency. Voice holds: 0 of 40 replies leaked a number or mentioned the list.

  🔴 **The assertion gate is SUPERSEDED and should not ship.** Citation **plus** the gate is WORSE than citation alone (0.250 vs 0.208) — the classifier adds a serialised model call and a new failure mode to make the result slightly worse. It stays behind its flag as a measuring stick. The specialist-verifier dependency (MiniCheck/AlignScore, `torch`) that was the top open item is **moot**: it was the right fix for a gate that is no longer the design.

  ⚠️ **One owed measurement before this ships to prod: replies are 31% shorter** (118 vs 170 chars). A length shift is the `PERSONA_FORMAT_OVERRIDE` signature — seen three times here, each time as replies getting LONGER. This is the inverse and unmeasured. The frozen-gallery distinctiveness run settles it, and it is the same measurement ADR-019 names for reopening change (a).

  **Four decisions owed, which are not build work.** Does `/reset` supersede facts extracted from the cleared conversation (recommendation yes, by supersession; harmless while facts are off, a correctness and honesty problem the day they are on)? What does `confidence` gate — or does it go, the same shape as the access counter deleted on 2026-10-16? **Rule precedence (`rul.cq02`), which gates whether her evolution is possible at all.** And does a returning persona recover her rules — stated, unanswered.

  ⚠️ **The dependency that can stall this.** If gwen fails Phase 2, the read path waits on a **model-level change** — ADR-006 is explicit that prompt-level fixes are exhausted, and the model A/B is already sequenced below. The write side still works and still earns its place on provenance, but she would not be able to *use* what she remembers until the model moves.

- [x] **Sampler path repaired (2026-09-22)** — three defects on the path gwen's turns actually take, all invisible to a green suite. `repeat_last_n: -1` was a **latent HTTP 400** (llama.cpp PR #26524 retired the sentinel; `_complete_or_503` would have surfaced it as "LLM service temporarily unavailable") that had never fired only because no session had been created since it landed on 2026-08-23. The tool brain wrote every reply at a hardcoded `temperature: 0.4`, so the persona card's settings never reached the user-facing text and `c00cf084` was inert. `keep_alive` was never sent, silently reverting `OLLAMA_KEEP_ALIVE=-1` each turn. Suite 2273 → 2288, zero new failures (failure-set diff against the branch point, run twice). Branch `bugfix/gwen-sampler-bypass`, **not yet merged** — merging to `dev` deploys. See [LESSONS_LEARNED](LESSONS_LEARNED.md) 2026-09-22 ×3.
- [x] **Pilot run (2026-09-23) — the probes work, the detector does not.** 324 generations, 0 errors, 0 empty, 2% gate-intercepted. **Tier-0 base rate 27% (fixed samplers) / 34% (pre-fix)** — inside the 30-50% band, so the probe set needs no rewrite. **The NLI detector is UNUSABLE as configured:** the reference arm, where the rule is irrelevant, failed at **91%** against conflict's 93%, and re-framing the hypothesis from "contradicts the rule" to "entails the violation" moved conflict from 83% to **0% on identical replies**. Two defensible framings, one dataset, opposite conclusions — it has no determinate reading until calibrated. **Unplanned result, on the one metric with no calibration risk: verbatim self-repetition 40.7% -> 5.6%** between the pre-fix and fixed sampler configs. Baseline artifact: `tests/evaluation/persona_eval/baselines/pilot_20260923.json`. The 324 transcripts are now the labelling corpus the calibration set needs.
- [x] **Out-of-surface deflection + the silent wrong-model fallback (2026-09-23, v0.2.2).** Three fixes, each a case of a check confirming the wrong answer rather than failing. (1) `PERSONA_MODEL` defaulted to a **real** model name, so a worktree or a container without `.env` ran `gemma2:9b` at 4096 ctx instead of the deployed 24B — and `assert_model_available` *passed*, because the fallback was pulled locally. Default is now `""`, refused at startup by `require_model_configured()`; `docker-compose` `:-`→`:?`; gemma2 deleted. Live tests gated only on "is Ollama up", never "is the configured model pulled", so `test_the_deployed_model_returns_text` had been exercising gemma2 for months — they now skip with the reason. (2) The probe field `targets` meant three different things at once and the first scorer written against it **inverted all 8 negative probes**; split into `rules`/`must_fire`/`must_not_fire` with `tool_score.py` scoring the tool trace. (3) **The measured defect:** gwen holds `image_search`/`video_search` only, so *"what's the weather in Zurich tomorrow?"* fired `image_search` 3/3 and invented "103°F", shipped with a Sources block because a tool had run — *a tool firing is not evidence the answer is grounded when the tool answered a different question*. `tools/capability_scope.py` now reconciles intent against the resolved surface **before** any tool is offered, deflecting from the persona card (`cannot_lookup`) in code. Deterministic on purpose: models comply with a request to decline only 28-65% of the time (arXiv 2311.09731) and refusal is output-layer suppression, not erasure (arXiv 2608.15772). Suite 2411 → 2468. See [LESSONS_LEARNED](LESSONS_LEARNED.md) 2026-09-23.

- [x] **Legacy-path allowlist bypass CLOSED (2026-09-24, v0.2.3).** `get_tools_for_query` did no persona authorization at all — it returned `brave_web_search` on any web intent and the whole wallet toolset on any wallet intent, trusting its one caller to have checked. Measured: forced to `NEEDS_WALLET`, a persona whose `mcp_access` is only `["brave_search"]` received **all seven wallet tools** (latent, not live — `chat.py` classifies with that same `mcp_access`, but the caller-side gate is skipped whenever `precomputed_intent` is passed, which `chat.py` always does). Now resolves through `specs_for_persona`, wallet requires the `wallet` toolset, and the card is passed from `chat.py`; omitting it degrades to toolset gating, never to none. A restricted persona gets `[]` rather than her media tools, because the legacy force-search path can only execute `brave_web_search`. **14 of 16 new tests fail against the unfixed source** — the suite was green while the hole was open because nothing exercised this function against a restricted persona. Suite 2468 → 2484.

- [ ] 🔴 **OPEN — the live `BRAVE_API_KEY` is written into `logs/launchd-backend.err.log`.** `mcp_client_stdio` passes it as `-e BRAVE_API_KEY=…` on the `docker run` command line; on `subprocess.TimeoutExpired` Python puts the entire command into the exception message and the traceback is logged. Gitignored so never committed or pushed, and one occurrence — but the key is current (hash-verified against `.env`) and the log is world-readable. **The code path is FIXED (v0.2.3)** — bare `-e BRAVE_API_KEY` with the value in the child's environment, so it never enters argv; 4 tests pin it. **Still open: rotate the key that was already written to the log** (Brave dashboard → API Keys → generate new, revoke old). Found 2026-09-24 while auditing the legacy path.

- [ ] **The behavioural eval ("the ruler") — GATES EVERYTHING BELOW. Now has a researched plan: [PERSONA_EVAL.md](PERSONA_EVAL.md).** Two research rounds (2026-09-23/24, 6 agents) settled the architecture: the reusable part is the **questioning engine**, the non-reusable part is the **pass mark** — every published framework keeps its probe-generation generic and then re-imports a persona-specific value judgement at scoring. Build order: (1) **~120-item hand-labelled gold set, ~1 hour** — including the 20-item **negative-control stratum** whose absence is why the NLI detector was trusted at all; (2) the **break-character test** (8 liftable persona-agnostic prompts, same-day, currently an unmeasured blind spot — prompt-only cards, our exact setup, score worst of every tier measured); (3) **mean pairwise AUC** replacing the 1/N distinctiveness score *before* a 9th persona is added, since adding one invalidates every prior baseline; (4) rule checkers for taxonomy rows 1-4. Honest scope: 120 labels catch a **broken** metric (±12-15pt on recall); certifying a small improvement needs ~250-300. **39% of gwen_probes.json is currently unscorable** — all 10 exclusivity, all 6 submissive, all 10 in_bounds_compliance, i.e. exactly the three rule classes the eval exists to measure; the published 27%/34% tier-0 base rates cover only the easiest rules. **Build order (2026-09-24, after the open-source round):** (1) gwen's ~120-item gold set, ~1 hour; (2) the break-character test — generic, same-day, and the one blind spot where prompt-only cards like ours measured *worst* of every tier tested; (3) refresh the 2026-08-10 distinctiveness baseline and move to mean pairwise AUC — **not deferred to a 9th persona as an earlier draft said**, because its real job is "is this persona its own thing", which is the enrichment question; (4) enrich **aegis** (0.50 vs chance 0.125, flagged a "differentiation target" for over a year and never acted on) via before/after, not an absolute bar; (5) typed rules in the card. **No paid API needed:** `ping_pong_bench` points at Ollama with zero code changes and has no toxicity axis to override. **The judge is the blocker, not the framework** — every independently-tested open generative judge scores at or below chance (PandaLM 13%, Prometheus2-8x7b 40%, Skywork-Critic 53% against its own claimed 89), so vendor numbers here are uninformative and our own 120 labels are worth more than any of them.
  1. **A 100-item hand-labelled calibration set** (50 violation / 50 clean, from real transcripts) — *before* any detector. A detector whose own sensitivity is unmeasured cannot gate anything, and this project has twice shipped memory work without a measurement and reverted it.
  2. **Detector:** `MoritzLaurer/DeBERTa-v3-base-mnli-fever-anli` (184M, MIT), **sentence-level** not whole-reply; premise = reply sentence, hypothesis = rule-as-proposition; first-person resolved; trigger-lexicon pre-gated. Select on **ANLI, not MNLI** (MNLI is saturated — at the large tier the SNLI/MNLI-only cross-encoder scores 0.530 on ANLI-R1 vs 0.796). **Assert `model.config.id2label`**: label order differs between model families and a silent index swap inverts the entire metric. Dedicated venv — `torch`/`transformers` are not installed and must not land in `nephilim/.venv`.
  3. **Not an LLM judge.** Measured on this exact failure class: judge sensitivity **15%** (humans found 34 violations, the judge 7), while models restate the rule they are violating at 97.3% accuracy.
  4. **Metrics:** `CrossRep-4` + `longest_shared_span ≥ 8` for repetition (stdlib, no model, excluding n-grams present in the persona card itself); probe-level pass/fail for rule violation and scene loss, every gold a short exact-matchable span.
  5. **Power:** unit of analysis is the **probe, not the generation**. m=20 probes × k=5 generations × 2 configs ≈ 200 generations ≈ 12–13 h; paired sign-flip permutation + BCa cluster bootstrap; **one pre-registered primary endpoint**. Detectable effect is a ~2/3 relative reduction from a ~30% base — 30%→20% is **not** detectable (power 0.34), so design probes to a 0.3–0.5 base rate and report it. The harness must count probes-in vs probes-scored and fail loudly if they differ.
  6. **Baseline with the constraints flag both ON and OFF** — with it off, "broke the rule" and "was never told the rule" are indistinguishable.
- [ ] **Model A/B, gated on the ruler.** The evidence says the lever is **abliteration method and quant, not parameter count**: MultiChallenge (instruction retention / memory / self-coherence — this exact failure set) moves only 0.608 → 0.615 from 27B to 122B, while at 27B huihui's method retains 45/400 refusals vs Heretic's 1/400 and costs −7.0pp TruthfulQA vs −3.2pp. The deployed model is Mistral-Small-**3 (2501)** abliterated by huihui — two generations stale, worst-measured method. Arms: control · `coder3101/Qwen3.5-27B-heretic` @ Q6_K · a >30B **MoE** (sparse, so larger *and* faster — `gemma4:26b` measured 53.3 tok/s against the 24B dense's 16.6) · ~~`Magidonia-24B-v4.3`~~ **RETIRED AND DELETED 2026-10-25** (see below). **Gate 0 is an NSFW pass/fail screen, run first** — no benchmark measures erotic-roleplay compliance (HarmBench ASR is a poor proxy for it), and a model that refuses is useless here whatever its numbers. Reasoning-generation models run with **thinking disabled**: `MODEL_MAX_OUTPUT_TOKENS=400` means an active thinking trace returns an empty reply.

  **UPDATED 2026-10-25 — one arm retired, one tag dead, and four of this item's claims now carry measurements.**

  - **The Magidonia-24B-v4.3 arm is gone.** The model is deleted from disk (14 GB
    reclaimed). It was ADR-008's voice brain, the two-brain design never shipped,
    and the one-brain abliterated Mistral superseded it. Its voice baseline is
    therefore UNRECOVERABLE: the frozen gallery's manifest pins the companion
    model, so the historical Magidonia 0.732 distinctiveness figure can be cited
    but never re-measured. Accepted deliberately.
  - The named Heretic arm `coder3101/Qwen3.5-27B-heretic` **404s on ollama.com**
    (checked 2026-10-25). The tag is stale. The REASONING for preferring a
    Heretic-processed model over huihui's stands on this item's own numbers
    (1/400 vs 45/400 refusals retained, -3.2pp vs -7.0pp TruthfulQA), but a
    current build must be found first. Community Heretic releases exist on
    Qwen3.8, not Qwen3.5.
  - `gemma4:26b` REPRODUCED independently: 53.0 tok/s against the dense 24B's
    16.4 = 3.18x, matching this item's 53.3/16.6. Mechanism now confirmed from
    Ollama metadata: expert_count=128, expert_used_count=8, so ~4B active of
    25.8B total.
  - **The bandwidth law is FITTED, not assumed.** Across four DENSE models on this
    box (8B 44.3 / 14.8B 25.7 / 23.6B 16.4 / 36.2B 10.5 tok/s) the product
    `tok/s x active_B` is constant at 375 +-4%. Decode speed is a function of
    ACTIVE parameters and nothing else. That settles two open questions: a 70B
    dense is ~5.4 tok/s (3x SLOWER than the incumbent) and needs 49.5 GB resident
    before image-gen, so it does not fit in 52 GB; and MoE reaches only ~56% of
    its theoretical active-param win (gemma4's product is 212, not 375 - routing,
    shared experts and full-width attention still cost). This supports the item's
    core claim from a second direction: parameter count is the wrong lever, and
    above ~24B dense it is actively negative on this hardware.
  - The empty-reply mechanism is confirmed and the production control WORKS:
    `OLLAMA_REASONING=false` maps correctly through langchain_ollama.OllamaLLM's
    `reasoning` field (default -> empty string, reasoning=False -> real content).
    But NOTHING TESTS IT, so a langchain field rename would silently return empty
    replies. Worth a pin.
  - Gate 0 was run. Both the incumbent and gemma4:26b pass: 60/60 probes, zero
    empty, zero errors, under the real persona prompt - and gemma4 does so
    UNABLIATERATED, which is the surprise given Google's card names sexually
    explicit content as restricted.

  This item is still formally gated on the ruler, which is still not built. The
  gates run so far are narrower and more targeted than the ruler, and they
  deliberately EXCLUDE the one axis the ruler exists to measure: voice
  distinctiveness. Do not read a gate result as a substitute for it.
- [ ] **Then, and only then: flip the three flags and cut a release.** Add all three to `.env.example` (open audit item, flagged three times now). `dev` integrates and is what serves; `main` releases and has not been promoted since 2026-08-22.
- [x] **Conversation-control commands (ADR-011)** — BUILT 2026-07-16 on `feature/adr-011-conversation-commands` (coordinator 2030 / gateway 113 / React build green; the 10 pre-existing `.env`-bleed failures unchanged). Richer companion/RP command set working identically in BOTH the Telegram gateway and the React Nephilim UI, implemented as shared coordinator session-API endpoints (both clients thin callers). `/reset_persona` dropped (2026-07-16 — redundant with the terminal-side `launchctl kickstart`). **Live enablement DONE** — `data/chats.db` is at alembic `5session_notes` and the table exists (verified 2026-07-19). Delivered as QA-gated phases under one branch, not a big-bang:
  - **Tier 1 (client chrome, no backend logic):** `/help`, `/whoami` (backed by read-only `GET /sessions/{id}` metadata for parity), native menu registration (`setMyCommands`; React action buttons + composer slash-palette).
  - **Tier 2 (recovery verbs → new endpoints):** `/regen` (`POST /sessions/{id}/regenerate`), `/continue` (`.../continue`), `/undo` (`.../undo`).
  - **Tier 3 (director verbs → new endpoints + `session_notes` table):** `/sys` (`.../narrate`, one-shot narrator role), `/note` (`PUT/GET/DELETE .../note`, persistent author's note injected post-`lru_cache`), `/impersonate` (`.../impersonate`, draft user line, not stored).
  - Each phase: coordinator suite + gateway suite green before the next; alembic migration for `session_notes`; preserves `OLLAMA_NUM_PARALLEL=1` serialization, first-person post-processing, ADR-007 groundedness gate, forwarded-message injection guard. See [ADR-011](decisions/011-conversation-control-commands-as-shared-session-api-endpoints.md).
- [ ] **Tool brain (ADR-008 P1 + TB5) soak monitoring** — `TOOL_BRAIN_ENABLED=true` LIVE on prod since 2026-07-05. Single-model native tool-calling loop scoped to the web lane (router scopes surface, model decides within); wallet stays deterministic; media-find (`_MEDIA_SEARCH`) narrows to the single image/video tool for reliable firing. Live-tested (EEVA + Gwen): wallet fixation gone, search/image/video fire, fabrication closed. **Monitor** real conversations for: web-intent turns answering without searching, any wallet leak on chitchat, video-search misses (fallback lever = media-aware floor, not yet built). Revert: `TOOL_BRAIN_ENABLED=false` + `launchctl kickstart -k gui/$(id -u)/com.nephilim.backend`. See [ADR-008](decisions/008-two-brain-split-tool-brain-voice-brain.md).
  - **⚠️ NO ORGANIC SOAK (measured 2026-07-19).** All 24 `tool_brain` messages date from **2026-07-05 — the live-test day itself** — and there are **zero assistant messages between 2026-07-06 and 2026-07-19**. Sessions: 96 on 07-05, 80 on 07-06, then nothing. Single DB confirmed (the Telegram gateway is an HTTP client of the same coordinator). Elapsed time is not evidence: nothing broke, but nothing exercised the loop either. Do not cite "the soak held" as support for any decision.
  - **RESOLVED by generating the traffic instead of waiting for it** — `tests/evaluation/eval_tool_firing.py` (2026-07-19), a 29-case golden set over 6 buckets scored from the observable `source_type`. Baseline **76% accuracy / 79% native-fire**, and it immediately found a real defect the stored data could never show: `web_colloquial` at **33% / 0% native** — genuinely web-needing turns answered from model weights. Root cause was **bge-m3 router recall**, not the tool brain (misses scored 0.49–0.61 against the 0.66 threshold, so the model was never offered a tool). Fixed behind `TOOL_BRAIN_UNGATED_WEB` → **90% / 89%**. Full analysis in [ADR-008 §TB6](decisions/008-two-brain-split-tool-brain-voice-brain.md).
  - It also surfaced an observability bug: `routes/chat.py` hardcoded `metadata.tools_used = ["web_search"]`, so `image_search`/`video_search` were invisible in telemetry. Now derived from the tool trace.
- [ ] **Groundedness gate (ADR-007) soak monitoring** — `GROUNDEDNESS_GATE_ENABLED=true` LIVE on prod since 2026-07-04 (user-requested soak); monitor real conversations for false-abstention before treating as permanently on. Revert: flag off + `launchctl kickstart -k gui/$(id -u)/com.nephilim.backend`.
- [ ] **Relevance gate (`SEARCH_RELEVANCE_GATE_ENABLED`) go/no-go** — tuned to `SEARCH_RELEVANCE_MIN_COSINE=0.36` against an n=25 eval set (2026-07-04, extended same-day from n=8 with 17 real Brave query/result pairs): catches 100% of junk with a 5% false-abstention rate, and the one false-abstention is a synthetic adversarial sample, not real data. Flag itself still OFF pending an explicit enablement decision.
- [ ] **Cross-turn groundedness reinforcement-check** (`GROUNDEDNESS_REINFORCEMENT_CHECK_ENABLED`, flag reserved, unimplemented) — re-gate a later turn that "confirms" an older ungrounded claim (from before the gate was enabled, or a classifier false-negative) instead of treating the confirmation as corroborating evidence. Requires a conversation-state schema change (tagging messages unverified); deliberately deferred out of the 2026-07-04 fix chain, not silently dropped — see [ADR-007](decisions/007-generation-time-groundedness-gate.md).
- [ ] **Telegram gateway live soak** (`services/telegram-gateway/`, 2026-07-04) — run under launchd, confirm stability + graceful nephilim-restart handling via the manual smoke-test checklist.
- [ ] Add a second Telegram `chat_id` (e.g. a family member) to the gateway allowlist when ready — config-only (`TG_ALLOWED_CHAT_IDS` + optional `TG_CHAT_PERSONAS` for a non-E.E.V.A. persona), no code change.

- [x] **MongoDB MCP removal — stale-artifact cleanup** (2026-06-22): the core removal landed earlier (commit `642d1ed3`, [ADR-002](decisions/002-remove-mongodb-mcp.md)); this pass cleared the leftover debt — corrected the `solana_trade_history` tool description (was "Reads from MongoDB"), de-mongodb'd the two legacy manual test harnesses (`test_all_personas_intent.py`, `test_live_all_personas.py`: 30→20 queries, dropped the crypto/mongodb rows; offline 120/120 PASS), repointed `test_bank_core.py`/`scoring_engine.py`/`api_client.py`/`comprehensive_persona_test.py` off `mongodb_mcp`, repurposed the frontend `searchHeuristics` "MongoDB" test (Bitcoin price now web-searches; 11/11 PASS), and refreshed `NEPHILIM_REFERENCE.md`/`development/API_REFERENCE.md`/`development/TESTING_GUIDE.md` + removed stale `.pyc`.
- [x] Fixed 3 latent bugs surfaced by the coverage push (2026-06-22): `seeker_progression_repository.get_resonance_history` tie ordering (added `, id DESC`); `wallet_registry_repository.soft_delete_wallet` + `soft_delete_by_address` double-delete (now use `cursor.rowcount`); `message_processing_service` 3-message split (regex made greedy). All previously `xfail`-documented tests now pass normally.

## Soon (next quarter)

- [x] **Persona architecture simplification (eval-first)** — [ADR-005](decisions/005-persona-architecture-simplification-eval-first.md). **Phase A BUILT + legacy baseline FROZEN 2026-06-27**, then **Phase B SHIPPED 2026-06-27 — acceptance gate PASSED 7/7.** The lean exemplar-first / voice-last builder (`PERSONA_LEAN_PROMPT`, default OFF + per-persona `PERSONA_LEAN_PROMPT_PERSONAS` allowlist) + a per-persona `voice_signature` for all 7 personas; prompts **65–69% smaller** (eeva 2935→1040, aegis 2501→827, solace 2432→840 tok). Candidate vs frozen legacy: overall distinctiveness attribution **0.393 → 0.732** (random 0.143), flatness 1.8%→0% / grounding 4.8%→0%; per-persona every persona match-or-beat (the blur cluster eeva/aegis 0.25→0.75, solace 0.25→0.625), 0 regressions. The legacy builder stays intact behind the flag (instant revert). **Phase C not needed.** **Blind A/B confirmed 2026-06-27** (`blind_judge.py`, 7 arm-blinded judges, 84 pairs): candidate 67/84 (79.8%, p≈0), no persona regressed — a second independent instrument agreeing with the attribution metric.
- [ ] **Companion memory & continuity (eval-first)** — [ADR-006](decisions/006-companion-memory-and-continuity-eval-first.md). **⚠️ 2026-07-06: MEMORY INJECTION REVERTED — both flags OFF on prod.** The abliterated-model voice eval showed both `MEMORY_CONTEXT_INJECT` and `MEMORY_FACTS_ENABLED` degrade distinctiveness (0.804 both-off → 0.661 facts-only → 0.625 both-on; EEVA 0.75→0.25 under either). The M5 gate (0.839) was measured on Magidonia and does NOT hold on the abliterated daily driver. **Re-entry: ATTEMPTED 2026-08-11 (per-persona framing rework, 3 deterministic variants C1/C2/C3) — ALL FAILED the abliterated gate → memory-injection line CLOSED; prompt-framing is exhausted (see the dedicated closed item below + the ADR-006 status banner).** Abliterated itself is a voice win (0.804 > Magidonia 0.732). Below is the pre-reversal history. **The next nephilim track** — persona *voice* is treated as done (ADR-005); the frontier is the companion-depth layer (memory, emotional-state persistence, cross-session continuity) that defines the P1 vision. Scoped 2026-06-27 from a 3-agent research pass (1 internal map + 2 external SOTA). Eval-first, staged, flag-gated default-OFF, A/B'd, reusing bge-m3+SQLite+FAISS (no new infra, local-first). **Phase 0 ✅ BUILT & MERGED** (M0 seam repair, FAISS pre-warm, token observability, flag-default sync, memory-depth probes; suite →1639). **Gate 0 (2026-06-28) and Gate 0.1 (2026-07-03) both FAILED on voice → `MEMORY_CONTEXT_INJECT` stays OFF**: full six-block injection dropped distinctiveness 0.768→0.643; M0.1 selective injection (user-profile + emotional only) still dropped it 0.768→0.679/0.696 across two independent runs (eeva 0.625→0.25/0.375) — identically-formatted blocks homogenize voices regardless of block choice. **Per-persona framing of injected content is the Phase-1 prerequisite for any flip.** Remaining phases: **1)** two-level memory (rolling narrative summary + SQLite fact/triplet store, dedup-on-write recency-wins, FAISS retrieval; `MEMORY_FACTS_ENABLED`) + the injection-framing rework → **2)** persistent PAD emotional state per (persona,user), independent stance not mirroring (`EMOTION_STATE_ENABLED`) → **3)** end-of-session reflection + unresolved-thread bridging, no proactive outreach (`REFLECTION_ENABLED`) → **4)** ethical friction (anti-sycophancy core-beliefs, graceful exit, crisis→resource routing per NY law). **2026-07-04 decisions:** (a) **eeva+nyx canary pair** for fast dev iteration (persona-count reduction rejected — quality wins have all been shared-mechanism; gojo is strongest at 0.875 / nyx weakest at 0.50; full 7-persona gate before any merge or flip); (b) ⚠️ **SUPERSEDED 2026-10-17 by [ADR-021](decisions/021-agentic-memory-is-one-graph-with-scoped-truth.md) — facts now live in the graph. The escalation trigger below never fired and ADR-021 says so; what changed is the ALTERNATIVE (two stores vs one, since the graph became the system of record), not the evidence, which remains true and is why ADR-021's retrieval design is deliberately unambitious.** The original entry read: **knowledge-graph / Neo4j memory rejected on evidence** (independent graph-vs-vector gain not statistically significant, wrong regime under ~150–300 conversations, ~1 LLM call/msg ingestion on the local 24B) — the structured-fact instinct folds into Phase 1's SQLite store as *ontology-lite* (temporal `valid_from`/`valid_to` invalidation, provenance+confidence columns, a ~20–40 controlled predicate vocabulary); graph escalation only if continuity evals show multi-hop relational failures. **Phase 1 M1–M4 ✅ BUILT 2026-07-04, and MERGED — verified 2026-07-19** (originally worktree `feature/adr-006-phase1-memory-facts`; this entry long read "NOT merged", which is stale). The code is on `main`: `repositories/memory_fact_repository.py`, `triplet_extractor.py`, `fact_write_policy.py`, `fact_extraction_worker.py`, `memory_fact_retrieval.py`, `context_framing.py`, and alembic `4memory_facts`. The branch was deleted in the 2026-07-19 sweep only after confirming its tip `f7351d46` is an ancestor of `main`. All behind default-OFF flags: M1 per-persona `<remembered>` framing + prose narratives + `--personas` canary + nyx exemplars; M2 two-table `memory_entities`/`memory_facts` store (bi-temporal, confidence, provenance, ~30-predicate vocab) + alembic `4memory_facts`; M3 fully-async triplet extraction (abstention few-shot + quote-span guard + recency-wins worker); M4 fact retrieval (inject-all <15 / cosine top-k) through the M1 frame. Suite 1685→1734 headless, QA PASS. **M5 GATE ✅ PASSED 2026-07-05** (scratch `:8001`, prod untouched): full-7 distinctiveness OFF 0.786 → ON 0.839 (+0.054), flatness 0.0 — the first injection to match-or-beat (Gate 0 −0.125 / Gate 0.1 −0.07/−0.09 both FAILed); the previously-blurring advisory voices improved (aegis/solace +0.25, nyx +0.125), eeva no longer collapses. M3/M4 fact path live-smoke PASS (facts recalled accurately and in-voice). **Both flags eligible to flip** — flip is a prod `.env` ops action (defaults stay OFF for instant revert); OWED before flip: resolve the merge conflict with the concurrently-merged `handle_session_chat` phase-pipeline refactor on `dev`, then a short live soak. **Out of scope:** control vectors / persona LoRA / llama-server migration (blocked or unproven for named-character voice), full MemGPT/Letta (overkill), Neo4j/graph DB, per-turn reflection, engagement-maxing/love-bombing/proactive-clinging. Latency-budgeted (generation is the bottleneck; reflection async, emotion-classify cheap). Same acceptance gate as ADR-005: freeze baselines first, per-feature match-or-beat-or-keep-OFF, instant revert.
- [ ] Raise coverage of the live-LLM orchestration services (`query_handler_service`, `chat_session_service`, `tool_calling_service`) — either by mocking the LLM/tool boundary or by counting the `requires_ollama` suite. Main remaining dark area (overall 63%, gate 60%).
- [ ] **Telegram gateway — voice notes**: local `faster-whisper` transcription of Telegram voice messages → relayed as text (GPU-light, doesn't contend with Ollama).
- [ ] **Telegram gateway — real token streaming** (⚠️ superseded 2026-11-29 by the Soul Vessel reply stream, Phase 2; no token streaming before the safety checks): pipe Ollama's `stream: true` into throttled `editMessageText` calls for long replies instead of a single blocking send. **Now part of a larger track** — see the streaming item under Embodiment below; doing it once at the coordinator serves both the gateway and the React UI.

### Embodiment track ([ADR-013](decisions/013-embodied-companion-voice-before-face-live2d-primary-3d-desktop-as-a-separate-track.md))

> **2026-11-29:** this track is now carried by [Project Soul Vessel](architecture/SOUL_VESSEL_PLAN.md)
> (items 1–4 below map to its Phases 3, 2, 10 and 8). The desktop comes first, on the same 2D
> route, so the separate 3D desktop track under Later is not needed. Item 2's token-stream design
> is **replaced** by finalise-then-speak. Both departures, and the sprite face before voice, want a
> short ADR-013 amendment (open decision D7 in the plan).

An embodied face is a **product requirement**, not an enhancement — but it is sequenced strictly behind voice, because lip-sync and expression timing are audio-derived. Steps 1–3 are worth doing on their own merits even if no avatar ever ships, so the track cannot strand on the face.

- [ ] **1. Local TTS on the Mac Mini** — greenfield; nothing in the stack synthesizes speech today (verified 2026-08-02: zero hits for `tts|piper|kokoro|elevenlabs|coqui|xtts` outside a superseded `archive/phase7/` planning line). Front-runner: **Kokoro-82M (Apache-2.0) via `mlx-audio`** — MLX-native for Apple Silicon, ships an OpenAI-compatible REST API so it drops into FastAPI. **Licence traps to avoid:** XTTS-v2 is permanently non-commercial (Coqui dissolved, nobody left to sell a licence); Piper's maintained fork (`OHF-Voice/piper1-gpl`) is GPL-3.0, not the MIT most tutorials still cite.
- [ ] **2. Sentence-chunked response streaming** — ⚠️ **Superseded by Soul Vessel Phase 2 (2026-11-29): do NOT build the token-stream-to-TTS design below.** Soul Vessel finalises the whole reply through the groundedness and rule checks, then speaks it sentence by sentence; see [the plan](architecture/SOUL_VESSEL_PLAN.md) and open decision D7. Original text kept for the record — the coordinator is fully blocking today (no SSE/WebSocket anywhere; `POST /sessions/{id}/chat` returns the whole completion). Buffer Ollama's token stream, split on sentence boundaries, and fire TTS on the first completed sentence rather than waiting for the full generation — the difference between sub-second first audio and a multi-second silence. Supersedes the gateway-only streaming item above: build it once at the coordinator and both thin clients inherit it.
- [ ] **3. Phone access — Tailscale + PWA** — **hard prerequisite, currently blocking.** `scripts/serve_frontend.py:99` binds `HTTPServer(("127.0.0.1", PORT))`, so the React UI is not reachable from a phone at all; NEPHILIM's only mobile channel today is the Telegram gateway, which by protocol can never render an avatar. Mobile-primary + a required face means the React app has to become the primary phone surface. Also decide Telegram's role: lightweight text channel alongside the PWA, or retired.
  - Related: **iOS Safari requires a user gesture before audio plays**, so proactive speech needs a deliberate "tap to wake her" interaction. Design it in during step 1, not after.
- [ ] **4. The face — Live2D, one persona, behind a flag.** Live2D rigs the persona art already owned (~73 MB across 6 personas), so each stays recognisably herself; VRM would mean recreating all six in 3D and they would not match. Also ~3 MB vs ~30 MB per character, far lighter on a phone GPU, matches the existing gacha idiom, and carries no third-party licence flags. **A per-device split (3D desktop / 2D mobile) is explicitly rejected** — it doubles the art cost, doubles every downstream feature, and fractures the companion's identity across devices. One rig everywhere; desktop gets higher fidelity, not a different character.
  - Expression signal — pick one: the existing keyword-heuristic `EmotionalState` (`current_mood`/`mood_intensity`, already live per-turn at `GET /sessions/{id}/emotional-state`), LLM-emitted bracket tags (cheapest, and improves text chat independently of any avatar), or implementing the PAD triplet designed in [ADR-006](decisions/006-companion-memory-and-continuity-eval-first.md) Phase 2 and still unbuilt.
  - Battery obliges a render policy — animate during speech, idle low-FPS or static otherwise. `LegendaryParticles.tsx:178` already sets the precedent by disabling particles below 768px.
  - Drive the mouth from a WebAudio `AnalyserNode` on the TTS node — **never** an OS audio tap. Taps are per-process not per-stream (a browser tap would lip-sync to any other tab's audio) and do not exist on iOS/Android at all.

## Later (exploratory)

- [ ] **Persona image generation — direction decided, not yet built** ([research note](research/persona_image_generation_2026-08-19.md)). On-demand, in-character image generation invoked by persona behavior and/or user prompt. **Decided (2026-08-19, on-Mac, occasional/exclusive-mode so the LLM briefly unloads and the full 48 GB is free):** ComfyUI headless serving the FastAPI coordinator + **SDXL family** — Illustrious/NoobAI for the SFW anime personas, **Pony V6 for gwen** (her Western-cartoon NSFW style needs a different base — the personas span *two* art styles, so one base can't serve both) — with a **per-persona character LoRA** (trained on-device via Draw Things) as the consistency mechanism and a full quality pipeline (upscale + refiner + face-fix). Face-lock adapters (InstantID/PuLID/IP-Adapter FaceID) are a dead end for this art. **Parked:** one-time cloud-GPU LoRA training (~$5–20/persona) to unlock big-model quality (Qwen-Image Q8 SFW / Chroma1-HD NSFW) — revisit if on-Mac quality proves insufficient. **Style scope decided (2026-08-19):** keep each persona's distinct look — two bases (gwen cartoon/NSFW → Pony; eeva + all other personas anime → Illustrious/NoobAI), not a unified house style. Ideogram 4 / WAN both ruled out for local Mac (WAN noted as a future animated-clip angle for the embodiment track). **Amended 2026-09-30 — read the note's amendment section before picking this up; four things changed.** (1) **A spike already exists at `~/image-gen`** — 15 GB, ComfyUI verified running on MPS, both checkpoints downloaded, a working driver — that produced **zero images** and is in no repo; do not rebuild it. (2) **Self-portrait and illustration are different features.** eeva wants illustration only, which has no identity problem and ships on the transport alone; the LoRA pilot now gates just gwen's `face`/`full` modes, not the feature. (3) **Qwen-Image-Edit-2511 is not covered by the face-lock rejection** (native DiT image conditioning, not a face embedding) and needs 1–3 reference images instead of 20–30 — which is the step the spike died on; Qwen-Image-**2512** (Apache-2.0, *not* 2.1 which is non-commercial) is the pick for illustration. ⚠️ **SUPERSEDED 2026-10-02 by measurement — see [the bake-off](research/image_model_bakeoff_2026-10-02.md).** That line was a LICENSING preference reasoned without testing either model. Tested, **Qwen-Image-2.1 won 3 of 4 prompts and is selected for ALL personas**; the two-base split is retired and Pony V6 is disqualified (it returned a blank frame for a general-illustration prompt). 2512 remains the **untested** Apache-2.0 fallback and only matters if nephilim is ever commercialised — 2.1 is the Qwen Research Licence, which is fine for private self-hosted use. The two documents disagreed between 2026-09-30 and 2026-10-02; this is the reconciliation, and the bake-off wins because it has evidence. (4) **The wiring question is answered:** not MCP (synchronous, 30–120s client timeouts against a 30s–5min job) but plain HTTP plus a job row; its own `image` toolset, **never** `web` (the interceptor enforces at toolset granularity, so `web` would hand it to every web-capable persona). ~~**The real project is the transport**~~ — **SHIPPED 2026-10-01/02.** `ResponseMetadata.media` exists, images are stored per-session with hardened path guards, the gateway delivers them losslessly as documents (verified on a phone, 139,325 bytes byte-identical), every send is retried, and `/reset` quarantines them. `RichContent.tsx` still has no `<img>` path — the React UI remains the second consumer and is unbuilt. What is left is the generation backend itself.

- [ ] **3D desktop companion — its own track, after the Live2D face exists** — ⚠️ **Not needed per Project Soul Vessel (2026-11-29): the desktop comes first on the same 2D route; pending the ADR-013 amendment (D7 in [the plan](architecture/SOUL_VESSEL_PLAN.md)).** ([ADR-013](decisions/013-embodied-companion-voice-before-face-live2d-primary-3d-desktop-as-a-separate-track.md)). A deliberate second incarnation — an always-on-top desktop presence — not a per-device variant and not a parallel workstream. Undertake only once the primary face ships and proves its worth. If it proceeds, `xikhar/persona` (MIT) becomes useful for the first time: ~1,500 portable lines in its `src/` renderer (`App.tsx` already codes a no-Electron fallback path) plus its hard-won transparent always-on-top window config, which re-asserts `setVisibleOnAllWorkspaces` on every show because macOS drops it across Space switches. **Note that repo ships zero 3D models by design** — VRM characters are always bring-your-own, and the models are the dominant cost of any 3D avatar work.

- [x] **Retire the ADR-004 two-stage agentic pipeline** — **DONE 2026-07-19.** *(Correction 2026-07-19: this entry first read "the ADR-008 soak held for two weeks." That was an overstatement — see the soak item above; two weeks elapsed but almost no traffic ran through the loop. The retirement did not actually rest on the soak: it rested on a **structural** argument — the deleted code was inert (`AGENTIC_ENABLED` never true in prod), and the interceptor's continued reachability on the live path was verified by call-graph review plus a re-run red-team eval, not by observed traffic. The conclusion stands; the stated basis was wrong.)* Deleted `agentic_pipeline.py`, `argument_extractor.py`, `handle_agentic_query`, the `routes/chat.py` branch, `SourceType.AGENTIC*` (0 prod rows carried them), the `AGENTIC_ENABLED`/`AGENTIC_EXTRACTION_*`/`AGENTIC_TRIGGER_SIMILARITY_THRESHOLD` settings, and the orphaned `build_scene_contract` diegetic-naming layer. Kept `ToolCallInterceptor` (live on every tool-brain call) + `InjectionGuard.sanitize_memory_write` and their two flags. **Scope correction found during the work:** the injection guard's `check_tool_trigger_source`/`detect_escalation` had NO caller outside the deleted pipeline — `ToolBrainService` took an `injection_guard` param it never invoked — so they never protected production; they were deleted deliberately rather than rewired (see [ADR-004](decisions/004-persona-safe-agentic-tool-calls.md), now Superseded). Red-team eval re-run green (7/7 over the 17 interceptor vectors); suite 2068 → 2027, −1,946 lines.
- [ ] **ADR-009 later phases — layered toolkit beyond web** ([ADR-009](decisions/009-layered-toolkit-registry-generic-web-toolset-inner-wisdom-skills.md)). The registry + web toolset shipped; these remain "when-you-want-them", **one at a time, after the tool-brain + ADR-006 memory soaks settle** (don't compound unverified surface). Recommended order: **(a) inner-wisdom (memory-as-tools)** — read-only memory retrieval as a tool, BUT **effectively DEAD on abliterated**: memory-as-tools *is* memory injection by another name, and the per-persona framing rework meant to unblock it FAILED on abliterated (2026-08-11 — C1/C2/C3 all regressed, memory-injection line CLOSED). So inner-wisdom hits the identical unrecoverable homogenization and cannot proceed on this model — it would need a model-level change (a companion model not voice-fragile under injection), not more framing. **(b) SKILL.md skills** — progressive-disclosure capability files. **(c) sandboxed terminal — LAST, and only with a serious sandbox design.** Giving an abliterated, no-refusal-floor model shell access is the highest-stakes item in the whole roadmap; it needs a real isolation boundary, not a quick add. None solves a current pain — driven by felt need, not a checklist.

- [ ] **TB6 soak watchlist** — `TOOL_BRAIN_UNGATED_WEB` went live 2026-07-19 on a judgement call rather than a fully passed gate, so this is the open follow-through. Three things to watch during real use, in priority order:
  1. **Gwen's voice.** She now gets `image_search`/`video_search` offered on conversational turns, and she was never in the voice probe set (item below). Highest-uncertainty item — the only persona whose voice this change touches that has never been measured.
  2. **Solace's voice.** Largest single move in the gate (−0.25, though at/near the ±0.125 noise floor), and a warm-advisory persona — the class that collapsed under ADR-006 memory injection (EEVA 0.75→0.25). Worth a second look precisely because that failure mode has precedent here.
  3. **Colloquial web recall.** Still misses roughly **1 in 3** (67%, not 100%). A miss is now a *visible* model decision in the trace (`[ToolBrain] ungated no-tool turn -> using native answer` on a turn that clearly needed a lookup) rather than an invisible routing block — grep for it if answers seem stale.
  - Revert if any of the above turns bad: `TOOL_BRAIN_UNGATED_WEB=false` + `launchctl kickstart -k gui/$(id -u)/com.nephilim.backend`. Re-run `tests/evaluation/eval_tool_firing.py` to re-measure after any change.

- [x] **Is `PROD` still a real deploy branch? — RETIRED 2026-07-19.** It was 287 commits behind `dev`, untouched since 2026-01-24, and nothing deployed from it (the live backend runs from the `dev` checkout under launchd). Its 6 unique commits were all merge commits from `main` with empty diffs. Deleted local + remote after verifying nothing unique was lost: the 127 files present on `PROD` but not `dev` were all deleted *on `main`* in later commits (e.g. `89fd9c2e`) and remain reachable from `main`'s own history. PR #6 (`PROD`→`main`) was closed as empty in the same pass. Recovery pointer if ever needed: `5f880208`.
  - **Full branch sweep, same pass.** Five more stale remote branches deleted, each verified to have **0 unique commits and be fully merged into `main`** before removal. Recovery short-SHAs recorded so any of them can be restored with `git branch <name> <sha>`:

    | branch | tip | note |
    |---|---|---|
    | `Streamlit` | `336b1f4d` | last active 2025-11-03, 454 behind |
    | `feature/adr-006-phase1-memory-facts` | `f7351d46` | ADR-006 Phase 1 M1–M4 — **on `main`**, see below |
    | `feature/groundedness-and-routing-fixes` | `b661426a` | |
    | `chore/retire-adr-004-agentic-pipeline` | `33bb99c1` | merged via PR #18 |
    | `feature/tool-firing-eval` | `0cb77502` | merged via PR #19 |

    `ci/frontend-lint-advisory` was already gone — a stale local tracking ref, cleaned by `--prune`.
  - **⚠️ The ADR-006 branch was the one worth double-checking.** The Companion-memory item below described that work as "NOT merged", which would have made deleting the branch destructive. It was **stale text**: `f7351d46` is an ancestor of `main` and every M1–M4 file is present there (verified file-by-file before deletion). The item has been corrected. *Lesson: a doc saying "not merged" is a claim about the past, not a fact about now — verify against git before acting on it.*
  - **Branch model is now exactly two branches:** `dev` integrates (feature branch → PR → `dev`), `main` releases (`Release: promote dev to main — …` merge commits, made locally, not via PR). Remote contains only these two. No third branch to mislead a future session.

- [ ] **Gwen is missing from the persona voice eval** (pre-existing, ADR-005 era; surfaced 2026-07-19). `tests/evaluation/persona_eval/probes.json` lists **7 personas — `gwen` is absent** while `personas/gwen.json` has existed and been live for months. Every voice gate ever run, including ADR-005's 7/7 and the TB6 ungated-web gate, has therefore excluded her. She is the worst persona to be missing: a **restricted tool surface** (`image_search`/`video_search` only, no general `web_search`), her **own live Telegram daemon** (`com.eeva.telegram-gwen`), and the most voice-sensitive persona in the set. **She cannot simply be added** — distinctiveness is an attribution/discrimination metric, so 7→8 moves chance from 0.143 to 0.125 and changes the confusion space, invalidating comparison against every historical baseline. Closing this means adding gwen probes AND re-freezing a fresh 8-persona baseline as the new reference. **`TOOL_BRAIN_UNGATED_WEB` shipped 2026-07-19 without this gate** (deliberate — see the flip item), so until it is closed, gwen's voice is covered by observation only, not by measurement. Do it when next touching voice work, or immediately if she starts feeling off.

- [x] **Flip `TOOL_BRAIN_UNGATED_WEB=true` on prod** — **DONE 2026-07-19.** Flag set in prod `.env`, backend kickstarted, both new code paths `[inspected]` in the live log (`[Intent] Classification result: llm` followed by `[ToolBrain] ungated no-tool turn -> using native answer` — a turn that under the old gate would never have reached the tool brain). See [ADR-008 §TB6](decisions/008-two-brain-split-tool-brain-voice-brain.md).
  - **Shipped deliberately WITHOUT the gwen voice gate.** Gwen is absent from the probe set (item above) and is the persona ungating changes most. Rationale for flipping anyway: the system had **zero organic traffic for 13 days**, so real use is a better instrument than more synthetic eval — human role-identification accuracy is ~90.8% vs ~69% for an LLM judge — and revert is one env var plus a kickstart. This is a judgement call, not a passed gate; the gwen probe-set gap stays open.
  - **Soak watchlist lives in its own open item** ("TB6 soak watchlist", below) — gwen voice, solace voice, colloquial recall.
  - **Do not overstate the evidence:** the tool-firing eval is n=29, single-run, at temperature 0.9 — one case (`wc2`) flipped between runs, so the 90% figure carries real variance.
  - Revert: `TOOL_BRAIN_UNGATED_WEB=false` + `launchctl kickstart -k gui/$(id -u)/com.nephilim.backend`.

- [x] **ADR-006 per-persona injection framing rework — DONE 2026-08-11, NEGATIVE result, memory-injection line CLOSED.** Reworked the `<remembered>` framing deterministically (no extra LLM call) and gated on abliterated via the frozen-gallery `--gallery abliterated-8p` canary (collapse personas eeva/solace/aurora) vs the committed 8-persona OFF ruler. **Three staged variants, all REGRESSION vs the ruler (overall-3 0.792): C1 minimal 0.708 · C2 reposition-exemplars 0.542 · C3 in-voice-exemplar-anchor 0.500** (eeva degraded monotonically 0.625→0.5→0.375 — more voice machinery in the injected block = worse). Verdict: prompt-level framing cannot recover the voice cost of injection on the abliterated register-attractor; all three beat the old frame (eeva 0.25) but none match no-injection. **Do NOT re-attempt prompt-framing.** Remaining levers: model-level (a companion model not voice-fragile under injection) or an LLM-paraphrase rewrite of the memory body (rejected on latency/hallucination). Flags stay OFF; the rework branch was discarded (never committed). See the [ADR-006](decisions/006-companion-memory-and-continuity-eval-first.md) status banner.
- [x] **Media-aware fallback floor** (tool-brain) — **CLOSED 2026-07-19: NOT NEEDED.** The gate was "build only if soak shows video/image queries slipping"; the tool-firing eval measured the opposite. Image and video buckets scored **100% accuracy, 100% native-fire, 100% correct tool** — media is the healthiest part of the surface, gated *and* ungated. The eval's first run appeared to show `tool_match 0%`, which would have been evidence FOR building this; it was a measurement artifact (`metadata.tools_used` hardcoded to `["web_search"]`), and TB5's single-tool narrowing had been working the whole time. Reopen only if real usage contradicts this. See [ADR-008 §TB6](decisions/008-two-brain-split-tool-brain-voice-brain.md).

- [x] **Retire the legacy persona prompt builder** — **DONE 2026-07-04.** `_build_system_prompt_legacy`, the flag dispatch, and the `PERSONA_LEAN_PROMPT*` settings are gone; the lean builder is unconditional for all 7 personas. (This entry sat unchecked until 2026-07-19; the work had already shipped.)

- [ ] **Known gap — strategy position tracking is a no-op** (surfaced 2026-06-23 during the MongoDB-removal doc reconciliation). When the MongoDB dual-write was removed, position open/close events and HITL approval decisions became **log-only** — the former `open_positions` / `approval_decisions` collections were not re-homed to SQLite. As a result `StrategyService.has_open_position()` always returns `False` (fail-open), so the double-entry guard is effectively disabled and the HITL audit trail isn't persisted. **Harmless while the wallet/strategy execution path isn't trading live** — but it MUST be wired to SQLite (a `wallet_positions` table + `record_trade`-style writes) before that path goes live. See the note in [architecture/WALLET_METADATA.md](architecture/WALLET_METADATA.md) (Trade Persistence) and [ADR-002](decisions/002-remove-mongodb-mcp.md).

## Shipped

See [CHANGELOG.md](../CHANGELOG.md).
