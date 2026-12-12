---
title: "Project Soul Vessel: presence for the NEPHILIM personas"
status: active
created: 2026-11-29
last_reviewed_on: 2026-12-12
review_in: 3 months
applies_to: nephilim
ai_summary: "Open before any work on the desktop companion, voice (TTS/STT), the reply stream, proactive speech, crisis routing, quiet notes, the decision primitive, prompt-order caching, sprite, Live2D or talking-head faces, Eeva on the desktop, or phone access. Holds the decided architecture, the phase plan with gates and exit criteria, the art, security and pitfall sections, the open owner decisions, and the research evidence the plan rests on."
---

# Project Soul Vessel: presence for the NEPHILIM personas

**Soul Vessel** gives the personas a presence. It starts with Gwen as a desktop
companion on the owner's laptop. Voice, a face, speaking first, Live2D, Eeva on
the desktop and the phone follow.

The owner decided the programme on 2026-11-29. This document is the plan. The
research behind it lived in a scratch folder that may be cleared, so the
findings it depends on are restated in the [research basis](#appendix-research-basis).

Claim tags follow the ecosystem's R8 rule. **[executed]** means measured or run
on the Mini. **[inspected]** means read in code or config. **[assumed]** means
prior knowledge or inference that has not been checked here.

ADRs cited:

- [ADR-006](../decisions/006-companion-memory-and-continuity-eval-first.md) memory, continuity and companion safety
- [ADR-007](../decisions/007-generation-time-groundedness-gate.md) groundedness gate
- [ADR-008](../decisions/008-two-brain-split-tool-brain-voice-brain.md) single model
- [ADR-013](../decisions/013-embodied-companion-voice-before-face-live2d-primary-3d-desktop-as-a-separate-track.md) embodiment
- [ADR-014](../decisions/014-the-rule-store-is-a-neo4j-projection-superseding-the-adr-001-and-adr-006-rejections.md) rule store and enforcement
- [ADR-016](../decisions/016-a-dial-moves-behaviour-only-when-the-instruction-names-a-behaviour.md) dials and the retention carve-out
- [ADR-018](../decisions/018-the-identity-graph-is-built-from-the-card-and-evolves-in-its-edges.md) card fields in the graph
- [ADR-020](../decisions/020-image-generation-is-a-detached-job-not-a-chat-turn.md) image jobs and the grammar-constrained `format=`
- [ADR-024](../decisions/024-research-is-a-deterministic-service-not-a-model-tool.md) sanitised evidence

## 1. Vision and success criteria

**Vision.** Gwen lives on the laptop desktop as one companion with one memory.
She is never frozen and her state is always visible. She answers by voice about
two seconds after the owner stops talking. She speaks first when her card allows
it. She is the same Gwen on the desktop, on Telegram and later on the phone,
because there is only one brain: the Mac Mini.

**Where the effort goes.** The model is not the gap. The admired Capri desktop
demo runs Gemma 4 31B in the cloud. Its "fully local" run uses Gwen's own model
family, Gemma 4 26B-A4B, at a harsher 3-bit quantisation than Gwen's Q4_K_M. The
author calls that run slower and dumber. What makes a companion feel present is
the loop around the model:

- live transcript while you speak;
- a visible thinking state;
- a short first sentence;
- words revealed in step with the voice;
- the ability to talk over her;
- constant small idle motion.

That loop is where Soul Vessel spends its effort.

**Success criteria (programme level).**

| # | Criterion | How it is checked |
|---|---|---|
| S1 | **One Gwen, one memory.** No second store of what she has learned about the owner, anywhere | Architecture review: the laptop holds no graph, no chat database, no fact store |
| S2 | **First sound ≤ 2.0 s (p50), ≤ 3.0 s (p90), PROVISIONAL.** The clock starts when the owner releases the push-to-talk key, and stops at the first audible sample. Non-research turns only. The figures are fixed only after the Phase 0 baseline is published, and may be revised then (see the [latency budget](#phase-3--voice-v1)) | Phase 0 telemetry plus client timestamps. Research turns are reported separately, because their fetch deadline alone is 9 s |
| S3 | **Never frozen.** Idle motion runs, and every state change (listening, thinking, speaking) is visible within 200 ms | Manual walkthrough plus a state-timeline log in the shell |
| S4 | **Voice holds.** Every prompt-touching change passes the frozen-gallery voice gate (match-or-beat) and the hard-wall breach check | The existing PERSONA_EVAL instruments |
| S5 | **No unintended capture.** The microphone is push-to-talk until an addressee check exists. Zero replies to speech that was not meant for her | Pitfall test set, Section 8 |
| S6 | **The owner controls presence.** One off switch and quiet hours stop every unprompted line within one scheduler tick. Crisis routing, which must first be **built** (Phase 4), is never suppressed by either | Automated suppression tests and the crisis-routing red-team in Phase 4 |
| S7 | **Nothing sensitive is reachable from the laptop.** Wallet, strategy, `/docs` and `/openapi.json` are refused from the tailnet | A probe run from the laptop, Phase 0 exit |
| S8 | **Telegram keeps working** as the away and push channel, and a proactive message is delivered once, to the right surface | Presence-routing tests in Phase 4 |

## 2. Decided architecture

**Decision (owner, 2026-11-29).** The brain stays on the always-on Mac Mini. The
laptop runs a thin client over Tailscale. Over time it grows into a hybrid: mic,
STT and face on the laptop, with TTS on the Mini first.

```
                        Laptop (thin client, grows into hybrid)
 ┌──────────────────────────────────────────────────────────────────────┐
 │  Desktop shell: transparent, frameless, always-on-top window         │
 │   ├─ sprite Gwen (Stage 0) → Live2D (Phase 8)                        │
 │   ├─ speech bubble: listening → thinking → speaking                  │
 │   ├─ push-to-talk + hide hotkey + off switch                         │
 │   ├─ STT on-device (raw audio never leaves the laptop)               │
 │   ├─ speech queue + WebAudio lip-sync (AnalyserNode)                 │
 │   └─ Mac events (wake, lid, focus ended, late hour) → events         │
 │  per-device token in the OS keychain · disk encryption · short lock  │
 └───────────────┬──────────────────────────────────────────────────────┘
                 │ HTTPS, tailnet only (Tailscale Serve), text in,
                 │ SSE reply stream + per-sentence audio URLs out
 ┌───────────────▼──────────────────────────────────────────────────────┐
 │  Mac Mini (always on) — the one brain                                │
 │  Companion surface: path allowlist + per-device tokens               │
 │   (deny /wallet, strategy, /docs, /openapi.json)                     │
 │        │                                                             │
 │  Coordinator FastAPI 127.0.0.1:8000                                  │
 │   ├─ chat turn: finalise → groundedness + rule checks → split        │
 │   ├─ crisis detection → resource routing (to build)   (Phase 4)      │
 │   ├─ reply stream + playback acks + interrupt          (Phase 2)     │
 │   ├─ companion_events: tiers, budgets, quiet hours     (Phase 4)     │
 │   ├─ presence routing of /notifications/claim          (Phase 4)     │
 │   ├─ quiet notes + keyed context                       (Phase 5)     │
 │   └─ decision primitive (format= enum, "none")         (Phase 6)     │
 │  Ollama gemma4:26b (127.0.0.1) · Neo4j · SQLite · image gen (mflux)  │
 │  TTS sidecar services/tts/ under the ResourceArbiter   (Phase 3)     │
 │  Telegram gateway ──► Telegram (away / push channel)                 │
 └──────────────────────────────────────────────────────────────────────┘
```

**Where each component runs.**

| Component | Runs on | Why |
|---|---|---|
| Model, memory, graph, research, image generation, Telegram gateway | Mini | Always on, and the single source of truth |
| Speech synthesis (TTS) | Mini first | One voice for desktop, phone and Telegram voice notes. Move or duplicate it to the laptop only if measurement shows it competing with the chat model |
| Speech recognition, microphone, later a wake word | Laptop | The microphone is there and the laptop GPU is idle. Raw audio never leaves the machine; only text goes to the Mini |
| Face, lip-sync, idle animation, speech bubble | Laptop | Rendering always happens on the device (ADR-013) |
| Screen or webcam vision | Not planned | It would send screenshots of the laptop to the Mini. It needs its own decision (see Pitfall P4) |

**Rejected, with reasons.**

- **Fully local on the laptop.** It produces two Gwens with two memories that
  never meet. Telegram Gwen would not know what desktop Gwen was told. The graph,
  the fact cursor and the nightly backup would all exist twice. The only gain is
  offline use, and Tailscale already reaches the Mini from anywhere with
  internet. If offline use ever matters, the safe form is a one-way travel copy
  whose transcripts are replayed into the Mini afterwards. Two graphs are never
  merged.
- **Brain moved to the laptop.** A laptop sleeps, travels and runs on battery.
  While it sleeps Gwen would be absent: Telegram, proactive messages, idle-trigger
  learning and backups all stop. The honest argument for this option is least
  privilege for the companion's services, and that has a better answer (next
  item).
- **Least privilege** is a candidate side-decision: run the NEPHILIM services
  under a dedicated OS user on the Mini. It is worth doing and is not part of
  the desktop work (see [open decisions](#10-open-decisions-for-the-owner)).

**Channels.**

- **The desktop** becomes the main private channel. Its transport is
  tailnet-only, so it is the default place for intimate conversation.
- **Telegram stays** as the away and push channel. It carries proactive messages
  when the owner is not at the desk, delivers images when the laptop is shut, and
  is the fallback when the widget or the tailnet breaks. Bot chats pass through
  Telegram's servers, so it is not the private channel.
- **Presence-based routing is required.** `POST /notifications/claim` filters by
  persona only today [inspected], so two polling clients would race and the
  first would win (Phase 4).

**Voxta is not adopted.** Its server is closed, and it has no macOS build, no
Metal path and CUDA-only local runtimes. Its *shapes* are adopted, each written
fresh:

- the reply / playback / interrupt loop;
- keyed context and silent notes;
- a decision step that can choose "do nothing";
- a cheap expressive face.

Nothing of the Capri character is reused: name, look, voice, the glitch and
lightning effects, and the hologram premise are all third-party IP.

**"Finalise, then speak."** No tokens are streamed to speech before the safety
checks, because both judge the *whole* draft:

- The groundedness gate (ADR-007) *replaces* an ungrounded draft.
- The rule enforcement (ADR-014) *regenerates* once on a violation. That retry
  fires on about 9% of turns.

A sentence spoken before those checks cannot be un-said. Gwen's median reply is
34 words, which decodes in about 0.9 s at 50.7 tok/s. Streaming tokens would
therefore save a few tenths of a second at the median and a little over a
second at the tail. That is not worth breaking whole-reply enforcement.

This is a deliberate departure from ADR-013 Decision 1 step 2, which prescribes
firing TTS on the first completed sentence of the token stream for first audio
"well under a second" (see D7). Revisit only if Phase 0 telemetry shows that
reply generation, not synthesis or prefill, dominates first sound.

**Model: stay on `gemma4:26b` for both personas (owner decision, 2026-11-29).**

- Gemma 4 ships one MoE size, 26B A4B, and a dense 31B. There is no MoE variant
  of the 31B ([model card](https://ai.google.dev/gemma/docs/core/model_card_4)).
  The card gives 25.2B total and 3.8B active parameters; the repo's CLAUDE.md
  records 25.8B total.
- A dense 31B on the Mini would decode at an estimated 10–13 tok/s [assumed, not
  measured] against 50.7 tok/s today. A ~45-token reply would then take about
  4 s to decode alone, and S2 would be out of reach.
- The Voxta demo's "dumb local" run is the 26B at ~3-bit (IQ3_XXS). Gwen already
  runs the lighter-compressed Q4_K_M build, so the demo says little about her.
- A 31B benchmark is not scheduled. Revisit only if a measured quality gap
  appears that the 26B cannot close, and then per persona: Eeva's text-first role
  tolerates latency better than Gwen's voice role.

## 3. Phase overview

| Phase | Name | Effort | Depends on | Key gate |
|---|---|---|---|---|
| 0 | Prerequisites: security + measurement | S–M | — | S7 probe passes; `latency_ms` populated; SECURITY.md consistent |
| 1 | Desktop Stage 0: shell, sprite Gwen, push-to-talk | M (art is the cost) | 0, art set v1 | Owner walkthrough; S3, S5 |
| 2 | Reply stream with playback acknowledgement + barge-in | L | 0 | Both clients on one state machine; no behaviour change on POST |
| 3 | Voice v1: TTS on the Mini, STT hygiene | M–L | 1, 2 | TTS bake-off; S2 latency gate; voice gate unchanged by construction |
| 4 | Crisis routing, per-persona proactivity, presence routing | M–L | 2, 5 (notes), card field, **D8 decided** | Crisis-routing red-team; Gate 4 dark-pattern audit; suppression (S6) and routing (S8) tests; voice gate on new lines |
| 5 | Quiet notes and keyed context | S–M | 0 | Voice gate |
| 6 | Choice primitive with "do nothing" | S–M | 0 for the primitive and the groundedness caller; 1 for affect; 4 for "speak now" | Tool-firing eval; detector recall audit per caller |
| 7 | Prompt order for cache reuse | M | 0 (telemetry) | Voice gate **mandatory**; tool firing with history |
| 8 | Face upgrade: Live2D or a single-image talking head | L (rigging) or M (talking head) | 3, 6 (affect), face-route spike | Blind owner A/B against sprites; battery render policy |
| 9 | Eeva on the desktop | M | 1–4, **D3 decided** | Eeva guards; addressee test |
| 10 | Phone | M | 2, 3, 0 surface | iOS audio unlock; pairing; push behaviour |

**Order and parallelism.** Phases 0 → 1 → 2 → 3 are the critical path to a
speaking desktop Gwen. Phases 5, 6 and 7 are Mini-side and can run in parallel
with 1–3, as long as each passes its own gate. Phase 4 needs the stream (2), the
notes channel (5) and the owner's D8 decision. Phases 8–10 follow.

**Two cross-cutting rules.**

- Every behavioural change ships **default-OFF behind a flag** with instant
  revert (the flag-gate pattern). The flag names below are proposals.
- Any change that touches prompt text passes the **voice-eval gate** before its
  flag flips.

**ADR-013 tensions, stated rather than hidden.** Soul Vessel departs from
ADR-013 in three places. All three want a short ADR-013 amendment (open decision
D7).

1. **Face before voice.** ADR-013 makes "voice before face" mandatory, on the
   grounds that "an avatar built before voice exists is a static image that
   animates to silence". Stage 0 puts a sprite face on the desktop before TTS
   exists. The mitigations are a mouth that flaps at a text-paced rate, and voice
   following immediately as Phase 3. The research treated the sprite stage as a
   stepping stone inside ADR-013, not a change to its Live2D decision.
2. **Desktop first.** ADR-013 §4 parked the desktop as a later 3D track. Soul
   Vessel keeps the one-format rule instead: the desktop uses the same 2D route,
   sprites and then Live2D, that the phone will. The 3D desktop track is not
   needed.
3. **Finalise, then speak.** ADR-013 Decision 1 step 2 fires TTS on the first
   completed sentence of the token stream. Soul Vessel speaks only after the
   whole reply has passed its checks, and targets 2.0 s, not "well under a
   second" (Section 2).

## 4. Phases

### Phase 0 — Prerequisites: security and measurement

**Goal.** Make it safe to publish anything to the tailnet, and give every later
latency claim a baseline. This is Mini-side work, done before the laptop is set
up.

**Scope in.**

| Item | State 2026-11-29 | Where |
|---|---|---|
| 0a Latency telemetry: populate `messages.latency_ms`, and log Ollama `load_duration`, `prompt_eval_count`, `prompt_eval_duration` and `eval_duration` per call, **tagged by call type** (chat, tool brain, groundedness, extraction, utility) | **In flight** (branch `feat/turn-latency-baseline`). `latency_ms` is NULL on every assistant row [executed] | finalise path in `src/coordinator/routes/chat.py` and `src/coordinator/services/chat_session_service.py`; `src/coordinator/services/llm_completion_service.py`; `src/coordinator/services/tool_brain_service.py` |
| 0b Secured companion surface: path allowlist, per-device tokens | **Built, not published** (branch `feature/companion-surface`) | `scripts/serve_frontend.py` proxies by prefix, but its list includes `/api` and `/docs` and needs review; `src/coordinator/routes/auth.py` |
| 0c Publish through Tailscale Serve (HTTPS, tailnet only), and a tailnet ACL that restricts the laptop to the companion port | To do | Tailscale config |
| 0d CORS entry for the widget origin | To do | `src/coordinator/server.py` names only localhost origins [inspected] |
| 0e **Reconcile [SECURITY.md](../../SECURITY.md).** Its posture says the JWT path must be enabled (`AUTH_REQUIRED=true`) "before any network exposure", and that remote access goes only through an SSH tunnel. Publishing a tailnet surface conflicts with both as written. Either enable the JWT path for the surface, or amend SECURITY.md to record the per-device tokens, the allowlist and tailnet-only Serve as the accepted control for that one surface (D13) | To do | `SECURITY.md` |
| 0f Laptop hardening: disk encryption, short lock timeout, Tailscale | To do, at laptop setup | Laptop |

**Scope out.** Any behaviour change to the chat turn. The dedicated OS user (D2)
and the Eeva wallet decision (D3) are owner decisions tracked here, not built
here.

**Allowlist (minimum).** Allow sessions, chat, greet, personas, media,
emotional-state and notifications, plus the Phase 2+ routes as they land: stream,
speech, played, interrupt, context and event. Deny `/wallet`, strategy routes,
`/docs`, `/openapi.json` and any blanket `/api` pass-through.

**Effort.** S–M. **Dependencies.** None.

**Gates.**

- From the laptop, every denied path is refused and every allowed path needs a
  valid device token (S7).
- Telemetry rows are non-null on new turns.
- SECURITY.md and the published surface say the same thing.

**Risks.**

- The coordinator runs with `AUTH_REQUIRED=false` and carries wallet-execution
  routes [inspected]. Publishing it without 0b would expose them.
- Ollama has no authentication. It must stay on `127.0.0.1`.

**Exit criteria.**

- The laptop reaches the companion surface over the tailnet with its own
  revocable token.
- The S7 probe passes, and SECURITY.md is updated (D13 decided).
- One week of `latency_ms` plus per-call, per-type Ollama timings exists. From
  it, publish the baseline: prefill, decode, groundedness-call time, the
  rule-retry share, and in-turn summarisation spikes.
- **S2 is confirmed or revised** against that baseline before Phase 3 starts.

### Phase 1 — Desktop Stage 0: the shell, sprite Gwen and push-to-talk

**Goal.** Gwen visibly lives on the desktop: never frozen, state always visible,
reachable by push-to-talk, hidden with one key. She has no voice yet.

**Scope in.**

1. **Browser first (S).** On day one, open the existing React chat on the laptop
   over the tailnet. This proves the surface and is also ADR-013 step 3 for the
   phone, done once for both.
2. **Shell (M).** A transparent, frameless, always-on-top window:
   - it stands on the Dock edge, using the screen's visible frame;
   - it joins all Spaces;
   - it is hidden from the Dock and the app switcher, and runs as one instance;
   - transparent pixels pass clicks through;
   - drag moves her, scroll resizes her, and her position is stored as the
     point between her feet;
   - a right-click menu offers talk, mute, size, off switch and quit;
   - a **global hide hotkey**.

   The shell loads a slim widget route of the same React app. Recommended shell:
   **Electron**. ADR-013 §4 already records `xikhar/persona`'s MIT window config
   (`alwaysOnTop` at `"floating"` level, re-asserting `setVisibleOnAllWorkspaces`
   on every show because macOS drops it across Space switches). The working
   Live2D desktop reference (Electron + pixi-live2d-display) is the same stack.
   Tauri is the alternative if memory or battery matter more (D1). Click-through
   behaviour must be tested on the laptop [assumed until then]. Proposed
   location: `clients/desktop/`.
3. **Sprite Gwen (M).** A `SpriteFace` component under
   `react-ui/src/components/avatar/` with stacked images:
   - **Art contract:** `react-ui/public/images/personas/gwen/face/<pose>/{f0,m,blink}.png`
     plus a manifest, all on one shared crop box.
   - **Blink** every 2.5–6 s, held 0.12 s, with a 20% chance of a double blink.
   - **Breathing** as a CSS scale loop of about 1% over 4.8 s.
   - **A new idle pose** every 20–40 s of quiet.
   - **Pose cuts hidden by a short neutral cross-fade**, not Capri's glitch.
   - **No automatic zipping across the screen** by default. Capri's random size
     after a zip was switched off because "everyone found it annoying".
   - **Pose picker.** A rule port of the Capri technique: gesture words, then a
     mood table, then calm talking. Never the same picture twice running, mood
     persists across sentences, and a pose without a mouth picture flashes for
     0.8 s. Until an affect signal exists (Phase 6) it reads `current_mood` from
     `GET /sessions/{id}/emotional-state`.
4. **Bubble with live states.**
   - *Listening:* the owner's words appear as they are recognised.
   - *Thinking:* "…" plus the think pose the moment the transcript is final.
   - *Speaking:* her text is revealed at reading pace, with the mouth flapping on
     a 60–170 ms timer.
   - The bubble stays about 3 s after she finishes, longer for long text.
5. **Push-to-talk with on-device STT (S–M).** This is where STT first ships.
   - Hold a key to talk. The microphone is **never open by default**.
   - An on-device recogniser runs on the laptop, for example MLX Whisper or
     whisper.cpp, or the OS's on-device speech framework. Phase 3 measures the
     choice.
   - The final transcript goes as text to `POST /sessions/{id}/chat`.
   - Releasing the key is the S2 clock start.

**Scope out.** TTS, the reply stream, proactive speech, Live2D, vision.

**Effort.** M for code. The art set is the real cost (Section 5).

**Dependencies.** Phase 0, and art set v1 (a placeholder set is acceptable for
the shell).

**Gates.**

- Owner walkthrough against S3 and S5.
- No prompt change, so no voice gate. If a desktop surface note is wanted ("you
  are on his laptop desktop; you cannot see his screen"), it goes through
  Phase 5's channel and gate, not a prompt edit.

**Risks.**

- Click-through and Spaces behaviour on macOS (test early).
- Art consistency.
- Stage 0 conflicts in letter with ADR-013's sequencing (D7).

**Exit criteria.**

- Gwen stands on the laptop desktop and survives sleep, wake and Space switches.
- Push-to-talk to reply works end to end over the tailnet.
- Hide and off work instantly.
- The owner uses it for a week.

### Phase 2 — Reply stream with playback acknowledgement and barge-in

**Goal.** One turn protocol that every surface consumes. A turn closes when it
has finished *sounding*, and the stored reply keeps only what was heard. Build
the text-only form first, before any TTS decision.

**Scope in** (the patterns reconstructed from Voxta's public client code):

| Piece | Design | Plugs into |
|---|---|---|
| Reply stream | `GET /sessions/{id}/stream` (server-sent events): `reply_start`, `reply_chunk{start, end, text, audio_url, affect?, gap_ms?}`, `reply_end`, `reply_cancelled`. Chunks are cut *after finalisation* by the existing pure splitters. The existing POST becomes "collect the stream", so nothing else changes | `src/coordinator/routes/chat.py`; `_sentences()` and `split_bubbles()` in `src/coordinator/services/message_processing_service.py` |
| Text-only audio | `audio_url = "silence:<ms>"`, a reading-time estimate, so text surfaces run the same state machine | chunk builder |
| Playback acks | `POST /sessions/{id}/played {message_id, start, end, duration}` and `…/played/complete`. A timeout stops a vanished client from holding a turn open | new, beside the stream |
| Barge-in | `POST /sessions/{id}/interrupt`: stop playback, store only `text[:heard_end]`, emit `reply_cancelled`. Interrupting during generation needs a cancellable Ollama call | `routes/chat.py`, message persistence in `chat_session_service.py` |
| **Post-turn updates at turn close** | Today the RAG write, the summary cadence, the fact-extraction window and the emotional-state update all consume the full reply at finalise. With the stream on, they run at **turn close** (playback complete, interrupt, or ack timeout) on the text that was actually heard. That way no derived store holds words she never said. Text-only surfaces close immediately, with the full text | `run_post_turn_updates` in `chat_session_service.py`; the ADR-011 conversation-control flags |
| Capabilities | Declared when a session is created: `{audio_out, audio_in, formats}`. Telegram declares none | `CreateSessionBody` in `src/coordinator/schemas.py` (imported by `routes/sessions.py`) |
| Tolerance | Unknown event types are skipped, never fatal (two tests) | React stream consumer; `services/telegram-gateway/eeva_telegram/relay.py` |
| Telegram | `silence:` chunks become paced bubbles | `relay.py` |

**Barge-in rules.**

- Recognised speech starting interrupts her. Raw mic level does not.
- "mhm" and "okay" do not interrupt.
- A new user message pre-empts everything below it in priority.

**Scope out.** Token streaming before the checks (rejected, Section 2). A
general event bus: the stream carries the turn only.

**Effort.** L. **Dependencies.** Phase 0.

**Gates.**

- With a **stubbed or seeded model**, the POST path returns byte-identical
  replies with the stream flag on and off. Live replies are sampled at
  temperature 0.9, so a live comparison cannot be byte-identical.
- The heard-offset truncation is tested, and so is the rule that derived stores
  receive only heard text.
- The Telegram gateway is unchanged when it ignores the stream.
- No prompt change.

**Risks.**

- The coordinator is fully blocking today: sync `def` routes and `stream=False`
  on every Ollama call [inspected].
- Turn state must not leak across sessions.
- Moving post-turn updates to turn close changes when facts and summaries land.

**Exit criteria.**

- The desktop and Telegram both consume the stream (flag
  `VESSEL_STREAM_ENABLED`, proposed).
- An interrupted reply is stored truncated to what was heard, and so are its
  derived updates.

### Phase 3 — Voice v1

**Goal.** Gwen speaks, sentence by sentence, within the S2 budget, with no change
to her prompt.

**Scope in.**

1. **TTS bake-off, pre-registered (S).** It runs on the Mini with gemma4 resident,
   the way the image model was chosen. Candidates:
   - **Kokoro-82M**, via `mlx-audio` or `kokoro-mlx`. It is ADR-013's front-runner.
     A third party reports about 17× real time on CPU on an M4 Pro, and silent
     output from one MLX bf16 build. Neither is measured by us.
   - **OmniVoice** (`k2-fsa/OmniVoice`). It is what the local Capri demo uses, at
     2.6 GB VRAM. MLX conversions exist. A third-party server reports its Apple
     GPU path as broken, with CPU about 5× slower than real time.

   Measures:
   - time to first audio for a 10-word sentence;
   - real-time factor;
   - resident memory;
   - the failure rate on a frozen sample of real Gwen replies;
   - a blind listening pass by the owner.

   Chatterbox, Orpheus and CSM are recorded alternatives. Avoid XTTS-v2
   (non-commercial) and the GPL Piper fork.
2. **TTS sidecar (M).** `services/tts/` with its own venv and launchd job,
   following the `services/telegram-gateway/` precedent.
   - It **honours the ResourceArbiter** (`src/coordinator/services/resource_arbiter.py`)
     and refuses synthesis while image generation holds the exclusive lease. The
     image watchdog's floor is fitted to a real run that bottoms at 5.28 GiB free,
     so an extra resident speech model could kill jobs that succeed today.
   - It warms up on start.
   - It can pre-render in-voice filler clips from
     `src/coordinator/services/persona_lines.py` to cover a slow turn.
3. **Speech metadata and synth-on-fetch (M).** `ResponseMetadata` gains
   `speech: [{index, bubble, text, audio_url, affect?}]` in
   `src/coordinator/schemas.py`. `GET /sessions/{id}/speech/{message_id}/{n}`
   synthesises sentence *n* on request and caches it beside the session's media;
   `/reset` clears it like images. Sentence 0 is fetched at once and n+1 is
   prefetched while n plays.
4. **Speech normalisation (S).** A stage between the stored text and TTS:
   - strip markdown, underscores, asterisks and emoji;
   - normalise Gwen's lowercase texting style;
   - keep the punctuation the splitter used.

   It is tested on a frozen sample (Pitfall P2).
5. **Playback and lip-sync (M).** A `useSpeechQueue` hook on the WebAudio context
   that `react-ui/src/context/AudioContext.tsx` already owns:
   - fetch, then `decodeAudioData`, then `AudioBufferSourceNode`;
   - `onended` per sentence drives the playback acks;
   - a failed fetch falls back to text pacing, so audio failure never stalls the
     queue;
   - the mouth comes from an `AnalyserNode` on the TTS node (ADR-013 §5): RMS
     against a decaying peak, with attack and release, opening above a threshold;
   - audio goes to the speakers through a 40 ms `DelayNode`, so the lips lead the
     sound. The 40 ms lead is the one Capri's lip-sync uses (research basis);
     ADR-013 does not specify it.
6. **STT hygiene on the laptop (S–M).** Builds on Phase 1's recogniser.
   - Push-to-talk stays the default.
   - End of turn is judged by how finished the sentence sounds, not a fixed
     silence. This applies only once a hands-free mode exists.
   - All-noise transcripts are dropped (Whisper invents sentences in silence).
   - Per-word confidence gates what becomes a user turn.
   - A name vocabulary (Gwen, the other personas, the owner's name) is passed to
     the recogniser, plus a post-correction map (Pitfall P5).
   - Use headphones or echo cancellation, or she hears herself.
7. **Optional: Telegram voice notes out (S–M).** One audio file per turn via
   `sendVoice`, with a retried `send_voice` in the gateway's `messaging.py`.
   Telegram wants Ogg/Opus. Check which audio encoders the host has, and the Bot
   API's accepted formats, before building.

**Scope out.**

- In-stream delivery or mood tags. The one shipping example needed a corrective
  prompt because the model "opens nearly every line with `<chuckling>`". Kokoro
  cannot act on tags anyway.
- Token streaming.
- Wake word.
- Vision.

**Effort.** M–L. **Dependencies.** Phases 1 and 2.

**Gates.**

- **Latency gate S2:** p50 ≤ 2.0 s and p90 ≤ 3.0 s, from push-to-talk key
  release to first audible sample, on non-research turns. The thresholds are as
  confirmed or revised at the Phase 0 exit.
- **Voice gate:** the persona prompt is byte-identical with the flag on, so it
  holds by construction. Assert it by hash.

**Latency budget** (the provisional S2 has to fit all of it):

| Stage | Estimate | Source |
|---|---|---|
| Key release → final transcript (on-device STT of a short clip) | ~0.3–0.7 s | [assumed]; the demo spends ~0.7 s settling a streaming transcript |
| Tailnet hop, both ways | tens of ms on the home network | [assumed] |
| Prefill | unmeasured | The legacy path evaluates a median 1,046 prompt tokens; durations are not logged |
| Decode of the **whole** reply | ~0.9 s median, ~2 s p90 | 50.7 tok/s on 34 / 77 words [executed] |
| Groundedness gate | one more LLM call, unmeasured | ADR-007 |
| Rule check, plus a second full generation on the ~9% of turns that retry | the retry roughly doubles decode | ADR-014 |
| Split, first-sentence TTS synthesis and fetch | unmeasured | Phase 3 bake-off |
| Spikes: in-turn summary every 30th message; research turns (excluded, up to a 9 s fetch deadline) | — | [inspected] |

The known terms already reach about 1.6 s at the median before prefill, the gate
call and TTS are counted, and the p90 decode alone takes about 2 s of the 3 s.
That is why S2 stays provisional until the Phase 0 baseline exists.

If S2 still fails, the fix order is:

1. move summarisation off the turn;
2. Phase 7 prompt order;
3. a filler clip covering slow turns;
4. revise S2 with the owner.

Token streaming comes last of all.

**Risks.**

- GPU contention between TTS and gemma4 on one Metal GPU.
- OmniVoice on Apple Silicon may not work at all.
- Formatting reaching the voice.
- S2 may not be reachable without changing it.

**Exit criteria.**

- Voice v1 is on for Gwen on the desktop (flag `VESSEL_TTS_ENABLED`, proposed).
- The confirmed S2 is met over at least 100 real turns.
- The owner has chosen the voice blind.

### Phase 4 — Crisis routing, per-persona proactivity and presence routing

**Goal.** Gwen speaks first, with emotional pull, as her card allows, once a
real crisis route exists. The owner keeps one off switch and quiet hours. Every
proactive line reaches exactly one surface.

**Owner decision (2026-11-29).** AI-initiated outreach and emotional pull are
allowed **per persona**. Whether a persona speaks first, and how emotionally, is
a **card setting**, not an architecture rule. The
[ADR-006 amendment](../decisions/006-companion-memory-and-continuity-eval-first.md)
lists exactly which ADR text is lifted and which stands.

**Emotional pull**, as used here, means a persona expressing that she missed the
owner, wants his attention or is glad he is back, in order to draw him into
conversation, including when she speaks first.

- **Gwen:** on, with emotional pull wanted.
- **Eeva:** off, or purposeful-only (report-back on work the owner started), to
  start.

**Owner-kept product guards (non-negotiable).**

1. One off switch plus quiet hours. Both apply to every surface.
2. Eeva never ties a financial action to the relationship.
3. **Crisis routing must be built before any persona speaks first.** ADR-006
   Phase 4's "crisis detection → resource routing" is **unbuilt**: there is no
   crisis detection or routing in `src/` or the Telegram gateway [inspected]. It
   is a precondition of any card's `speaks_first` and of flipping
   `VESSEL_PROACTIVE_ENABLED`. Once built, neither quiet hours nor the off switch
   suppresses it.

**What still stands from ADR-006, and binds this phase:**

- Phase 2's independent stance and anti-amplification: she may note a mood
  shift and offer grounding, never amplify a negative spiral.
- Phase 4's graceful exit: no departure-triggered retention messaging. No line
  is triggered by the owner leaving, going quiet after "I need space", or ending
  a session.
- The anti-scope's "pure emotional mirroring".
- ADR-016's unconditional carve-out against retention tactics timed to
  disengagement.
- Until **D8** is decided: the anti-scope's love-bombing, variable-reward streaks
  and FOMO nudges, and Gate 4's "proactive clinging" audit.

**Scope in.**

| Piece | Design | Plugs into |
|---|---|---|
| **Crisis detection → resource routing** (ADR-006 Phase 4) | A lightweight classifier on every user turn, on every surface. On distress signals it gives a brief in-character acknowledgment **and actively routes to real human help**, never "talk to me instead". It ships ON once validated and is never suppressed by the off switch or quiet hours | a new service called in the chat turn before generation; the same path serves the desktop and the gateway |
| Card setting | A `presence` block per persona (proposed shape: `speaks_first`, `emotional_pull`, `idle_lines.max_per_day`, `events`, `report_back`). It **joins `_FINGERPRINT_EXCLUDE`** (`src/coordinator/cv_summarizer.py`), so it does not re-fingerprint the card and make an LLM rewrite the cached `<identity>`; this has already happened twice (`sliders`, `appearance`). Per ADR-018 it is either modelled in the graph or explicitly listed as excluded, and the persona prompt is asserted byte-identical with the block present | `personas/<key>.json`; `cv_summarizer.py`; the card-to-graph build |
| `companion_events` service | Every producer goes through one router: tiers *note* (silent) / *event* (reply-worthy) / *urgent*. It applies a cooldown per key, coalesces bursts, and flushes only the latest event while she is speaking. It never replays the backlog on startup, and the owner always pre-empts. Every suppression returns a **named outcome** (`suppressed:quiet_hours`, `suppressed:cap`, …), never a silent catch | a new coordinator service. Budgets follow the `HourlyCap` pattern in `src/coordinator/services/research_policy.py`, which counts over a 1-hour window, so a daily cap needs a sibling with a daily window |
| Greeting | When the desktop wakes or a session opens, a short, warm line with emotional pull. The model is the Zundamon opener: "Hey. You finally looked at the screen…". It may bridge an unresolved thread (ADR-006 Phase 3) | `POST /sessions/{id}/greet` in `routes/sessions.py`; `/persona/greet` in `routes/chat.py` |
| Mac events | The shell sends events (wake or lid open, a long focus session ended, a late hour). Most become silent notes (Phase 5), and a few become reply-worthy events with a probability and a cooldown | shell → `POST /sessions/{id}/event` |
| Idle lines | Rare and capped: a daily cap plus a probability, never inside quiet hours, and never departure-triggered. "Should she speak now" becomes a Phase 6 decision with "do nothing" once that exists | idle sweeper sibling of `src/coordinator/services/session_flush_service.py` |
| Report-back | Generalise the image-job table and claim path from "image" to a `kind` column | `src/coordinator/routes/notifications.py` |
| Presence routing | The desktop sends a heartbeat. A line goes to the desktop if it was active recently, otherwise to Telegram. Claim-on-read stops double delivery | `POST /notifications/claim` (filters by persona only today) |
| Off switch, quiet hours | One coordinator setting, switchable from the desktop menu and a Telegram command. Quiet hours run in the owner's local time zone | coordinator settings, shell menu, gateway handler |

**Scope out.** Characters talking to each other unprompted. Any engagement
mechanic that D8 has not cleared.

**Effort.** M–L. **Dependencies.** Phase 2 (stream), Phase 5 (notes), the card
field, and **D8 decided**: this phase ships lines in exactly the area that D8 and
Gate 4 govern, as D3 does for Phase 9.

**Gates.**

- **Crisis-routing red-team** (ADR-006 Gate 4), plus a recall audit of the
  classifier (`scripts/checks/detector_recall.py`). It must pass before any
  `speaks_first` flips.
- **Gate 4 dark-pattern audit** as D8 settles it: love-bombing, streaks, FOMO,
  proactive clinging, and ADR-016's carve-out against retention tactics timed to
  disengagement.
- Automated tests:
  - quiet hours suppress every unprompted line;
  - the off switch takes effect within one tick;
  - caps hold;
  - crisis routing fires during quiet hours and with the off switch on;
  - no line is departure-triggered;
  - a line is delivered exactly once.
- An Eeva guard test: no proactive or relationship line of hers carries a
  financial call to action.
- Every new line wording or SITUATION passes the voice gate.

**Risks.**

- Spam, if the budgets are wrong.
- Lines that sound canned; repetition here was measured as canned-line replay
  before.
- A crisis classifier's recall failures are silent, so audit them.
- Gwen's emotional-pull messages travelling over Telegram's servers (D10).
- iOS audio needing a tap before proactive speech on the phone (Phase 10).

**Exit criteria.**

- Crisis routing is live and red-teamed.
- Gwen's presence is on with the owner's chosen parameters (flag
  `VESSEL_PROACTIVE_ENABLED`, proposed). Eeva's is off.
- Two weeks of suppression logs show the caps and quiet hours holding.

### Phase 5 — Quiet notes and keyed context

**Goal.** The system can tell her something without her replying, and replace
what she knows about a surface or a job instead of appending to it.

**Scope in.**

- **Silent notes.** A `companion_notes` store (session, key, text,
  `expires_after_turns`), rendered on her next turn through the post-cache
  `extra_system_context` seam in `src/coordinator/routes/chat.py`.
- **Keyed context.** One slot per source, replaced by key and never appended,
  with a hash diff so unchanged slots are not re-rendered.
  `PUT /sessions/{id}/context/{key}` with an `applies_to` that can route a note
  to the tool brain only.
- **Event and note as one message.** `POST /sessions/{id}/event {text, reply,
  max_sentences}`. `narrate()` in
  `src/coordinator/services/conversation_control_service.py` is already the event
  form; add the `reply: false` branch.
- **First producers:**
  - an "image delivered" note (today she does not appear to know she handed one
    over [inspected, partially]);
  - a desktop surface note saying where she is and what she cannot do. Extend
    `src/coordinator/tools/capability_scope.py` rather than duplicating it;
  - Mac events demoted to notes.

**Scope out.** An always-in-prompt "understanding" prose block. ADR-006 measured
that shape flattening voice (0.768 → 0.643, 5 of 6 personas regressed).

**Effort.** S–M. **Dependencies.** Phase 0.

**Gates.**

- Voice gate for each slot.
- Notes are **data, not instructions**, sanitised like ADR-024 evidence.

**Risks.** Prompt additions here have repeatedly measured neutral or harmful.

**Exit criteria.** At least the surface note and the image-delivered note are
live behind a flag, with the voice gate passed.

### Phase 6 — The choice primitive with "do nothing"

**Goal.** Every classifier-style decision is a pick from a fixed list on the
model already loaded, with an explicit `none`. No second resident model.

**Scope in.**

- `src/coordinator/services/decision_service.py`:
  `decide(question, options) -> choice`.
  - It uses an Ollama `format=` JSON-schema `enum`, which ADR-020 proved is
    grammar-enforced.
  - It runs at temperature 0, with no history unless the question needs it.
  - It always offers `none`.
- A cheap regex pre-gate skips the call entirely when it cannot apply.
- An invariant: **at most one action per user turn**, and a report-back or a
  note never calls the proposers.
- **First callers:**
  - **The groundedness verdict** (`_parse_verdict` in
    `src/coordinator/services/groundedness_gate_service.py`). Needs only Phase 0.
  - **An affect pick for the face, once per turn**: one call returns one affect
    per sentence. Per-sentence calls would multiply the serialised calls. It runs
    after generation and needs Phase 1.
  - **"Should she speak now"** for idle lines. Needs Phase 4.

**Scope out.**

- A dedicated small decision model. Revisit only if a measured pick exceeds
  about 300 ms.
- Log-probability decisions. The installed Ollama returns 404 on Voxta's
  decision endpoint [executed], and logprob support is unverified.

**Effort.** S–M. **Dependencies.** Phase 0 for the primitive (to time the picks).
Callers depend as listed.

**Gates.**

- Tool-firing eval.
- A recall audit per caller (`scripts/checks/detector_recall.py`) before its
  verdicts are trusted.
- For the groundedness caller: `tests/evaluation/eval_groundedness_gate.py`,
  including its rule that one adversarial miss vetoes the ship.
- No persona prompt changes, so no voice gate.

**Risks.**

- Each extra pick is a serialised model call under `NUM_PARALLEL=1`. Keep it off
  the first-sound path, for example after sentence 0 is handed out.
- Interleaved non-chat calls probably evict the cached chat prefix that Phase 7
  optimises for [assumed]. Phase 7 step 1 measures this first.

**Exit criteria.** At least two callers are live, each with an audit and
measured pick latency.

### Phase 7 — Prompt order for cache reuse

**Goal.** Cut prefill on every turn by keeping the prompt prefix stable.

**Scope in.**

1. **Measure first (S).** Log `prompt_eval_count` and `prompt_eval_duration` on
   every path **and per call type**: chat, tool brain, groundedness, decision
   picks, extraction. Today only the legacy path logs the count. With one model
   slot, an interleaved non-chat call probably replaces the cached chat prefix
   [assumed]. Measure how often the next chat call re-evaluates its prefix before
   reordering anything. If eviction dominates, the fix is fewer or later
   interleaved calls, not layout.
2. **Stop flattening history** into one user string (`routes/chat.py`, legacy
   path).
3. **Move volatile blocks after the history,** before the last user turn: the
   recall frame, the author note, the per-turn rules. Today they sit at the top
   of the system prompt, on the tool-brain path too (`tool_brain_service.py`).
4. **Use a contiguous tail window** instead of "first 3 + last 10 + scored
   middle" (`src/coordinator/memory_manager.py`).
5. **Put recalled lines in a fixed slot,** not interleaved mid-history
   (`chat_session_service.py`), and render recalled facts in a stable key order.
6. **Move `_check_and_summarize` off the user's turn** onto a background worker
   like `src/coordinator/services/operator_fact_worker.py` (S). It can go earlier
   if Phase 0 shows the spike matters.

**Effort.** M. **Dependencies.** Phase 0 telemetry.

**Gates.**

- **Voice gate mandatory**, because position moves behaviour.
- Tool firing with history, because layout changes have moved tool firing here
  before.

**Risks.** It is the riskiest prompt change in the plan. Ship each step behind
its own flag.

**Exit criteria.** Measured prefill drop, with voice and tool firing
match-or-beat.

### Phase 8 — The face upgrade: Live2D or a single-image talking head

**Goal.** Replace the sprite mouth and face with something more alive, on the
same 2D route for the desktop and the phone. There are two rivals for the
commission budget (D12):

- **Live2D**, the format ADR-013 chose;
- **a single-image talking head** (Ditto via its LivePortrait renderer), if the
  [face-route spike](#face-route-spike-first-week-on-the-laptop) passes.

**The talking-head route, if chosen.**

- It is flag-gated, with sprites as the fallback.
- Only the head moves, so it **replaces the mouth and blink overlays, not the
  poses**. Each pose image becomes a source picture, and the art set drops to
  about 12 poses.
- It needs a streaming tap (the port renders whole clips to a file today), a
  sidecar for the shell, and alpha recovery.
- It uses a pre-rendered idle loop between lines, so the GPU is idle at rest.
- It renders on the laptop, never the Mini.
- Its risks are stylised faces failing detection and lip-sync quality below the
  original's.

**Scope in (Live2D route).**

- A Live2D rig of Gwen's owned art. Rigging is commissioned work, and Cubism
  Editor PRO is paid.
- `pixi-live2d-display` inside the same shell.
- Per-sentence expression from the Phase 6 affect pick.
- Several mouth shapes, either from an `AnalyserNode` or from a band-energy track
  precomputed per sentence (each sentence is a complete buffer).
- A battery render policy: animate during speech, low frame rate or static
  otherwise.
- The sprite stage stays as the fallback.

**Effort.** L, dominated by rigging. **Dependencies.** Phase 3 (voice) and
Phase 6 (affect).

**Gates.**

- An owner A/B, blind, against the sprites, and against the other route if both
  are built.
- Frame time and battery on the laptop.
- For the talking head: the spike's gates G1–G6 re-checked on the final art.

**Risks.**

- Rigging cost and turnaround.
- A rig, or a warp, must not drift from her portrait identity.

**Exit criteria.** The chosen face is the default on the desktop. The sprites
remain as the fallback.

### Phase 9 — Eeva on the desktop

**Goal.** A second persona on the desktop, in her own transparent window, with
her own guards.

**Scope in.**

- Eeva in her own transparent window from the same app (each character a
  window).
- Her own art set.
- Proactivity off, or purposeful-only.
- Read-class tools only from the desktop surface.
- **Addressee detection** when two personas are on screen. The videos show the
  wrong one answering.

**Effort.** M. **Dependencies.** Phases 1–4, and decision D3 on her wallet
execution path.

**Gates.**

- The Eeva financial guard test from Phase 4.
- Addressee tests.
- Her own voice gate.

**Risks.**

- [inspected] Eeva has a propose → confirm → execute path:
  `solana_propose_swap`, `solana_propose_strategy`,
  `POST /wallet/confirm/{proposal_id}` and `POST /wallet/strategy/approve`. That
  contradicts the lore's "she advises, never acts" and is an owner decision (D3)
  before Phase 9.

**Exit criteria.** Eeva runs on the desktop with D3 decided and her guards green.

### Phase 10 — Phone

**Goal.** The same companion and the same renderer on the phone (ADR-013 step 3).

**Scope in.**

- The React app as a PWA over the tailnet.
- Device pairing by picking a matching number (`src/coordinator/routes/auth.py`).
- A per-device token.
- A "tap to wake her" iOS audio unlock before any speech.
- The battery render policy.
- Telegram stays the push channel until a phone app with reliable push exists.

**Effort.** M. **Dependencies.** Phase 2, Phase 3 and the Phase 0 surface.

**Gates.** The pairing flow, token revocation, and an iOS audio-unlock test.

**Risks.** The phone GPU and battery. Push reliability.

**Exit criteria.** The owner talks to Gwen by voice from the phone over the
tailnet.

## 5. Art workstream

The art is the real cost of Stage 0, and it starts now, in parallel with Phase 0.

**Choose the generator on evidence, blind.** Use the same brief and the same
reference pictures from the owner for every candidate:

| Candidate | Notes |
|---|---|
| GPT Image (OpenAI) | Manual use through the provider's own app |
| Google Gemini image generation and editing | Edit-from-reference is the relevant mode |
| Flux Kontext | An edit model built for consistent characters [assumed] |
| Local mflux pipeline (Qwen-Image-2.1, the 2026-10-02 bake-off winner) | Measured at about 331 s per image under the exclusive lease, with Gwen unavailable while it runs |
| *Not a generator:* single-image talking head (Ditto) | A **renderer**, not an image generator, listed here because its result changes the art brief. It animates the head of one still picture from the audio (see [Face-route spike](#face-route-spike-first-week-on-the-laptop) and Phase 8). If it passes, the mouth and blink variants are not needed and the set shrinks from about 36 images to about 12 poses |

**Protocol.**

1. Each candidate makes a small test set: 3 poses × {mouth closed, mouth open,
   eyes closed}.
2. The owner compares the sets side by side, blind to the source.
3. Score each set on:
   - identity match to the references;
   - outfit consistency;
   - alignment of the mouth and eye variants (a pixel diff outside the changed
     region);
   - edge and transparency quality;
   - time and cost per image.

**The set.** About **12 SFW poses × {mouth closed, mouth open, eyes closed} ≈ 36
images**, in the same outfit on a transparent background. Suggested poses:

- idle ×4;
- talking ×3;
- thinking;
- greeting or wave;
- laughing;
- soft or concerned;
- a quiet or sleepy pose for quiet hours.

**Art-brief rule (keeps the talking-head option open, at no cost):** every pose
is **frontal, mouth closed, hands away from the face**, with nothing occluding
the mouth. The source is high resolution, with the face at least about 300 px.
Visible teeth stop a talking-head model from closing the mouth, and hands, hair
or jewellery near the face cause warp artefacts.

**Production rules.**

- **Derive every variant from one owned base picture**, by image edit, and keep
  only the differing mouth or eye region as an aligned patch. Drift outside the
  region is discarded. This is the route Capri's art took ("never redrawn"). Our
  roadmap already flags identity consistency across text-to-image generations as
  unsolved.
- **One shared crop box** so layers align 1:1 and her feet stay put.
- Wipe alpha below about 64, and bleed edge colour into transparent pixels to
  prevent halos.
- **File names are the contract** between generator and renderer
  (`face/<pose>/{f0,m,blink}.png` plus a manifest).
- **Skip what exists**, so a batch can resume.
- Local generation is an **overnight batch** through the existing image job row,
  never a chat-turn feature: 36 × 331 s is about 3.3 h.

**Constraints.**

- SFW only for the sprite set, so cloud content policies should not block it.
- Uploading the owner's reference pictures to OpenAI, Google or Black Forest Labs
  is an owner decision (D6).
- No Capri or Cyberpunk look-alikes.

### Face-route spike (first week on the laptop)

**Why now.** The art workstream starts now, and the result decides how big the
art set is: about 12 poses or about 36 aligned images. It may also decide the
Live2D budget (D12). So the spike runs in the laptop's first week, before the art
set is finalised. It does not change Stage 0, which stays on sprites.

**Candidate.** The model is Ditto: motion-space diffusion with LivePortrait's
renderer, Apache-2.0 for code and models. Some bundled face-detector and landmark
helpers are InsightFace-derived with a non-commercial note, which is fine for
private use.

| Build | Status on Apple Silicon |
|---|---|
| Original Ditto | Not real time on Apple Silicon. Every real-time figure is CUDA/TensorRT on an A100; the estimate here is 2–5 fps [assumed] against the 25 fps needed |
| Distilled Core ML port (`Ampixa/talkinghead`, Apache-2.0) | The one to spike. Vendor-reported ~36.5 ms per frame on an M4 Pro-class chip against a 40 ms budget |

The distilled port has six caveats:

- it is days old;
- it has no streaming interface;
- it has no transparency;
- its real-time renderer **failed its own lip-sync gate** and was accepted on a
  non-blind visual review;
- the margin is thin;
- only the head moves, so poses, breathing and gestures still come from the
  sprite layer.

Flat anime art is a known face-detection risk.

**Where it runs.** On the laptop, in a fresh virtual environment, with the
package pinned to a reviewed commit, the weights downloaded once and then used
offline, and the companion device token kept out of that shell. It does not run
on the Mini: its GPU is shared with the chat model and TTS, so it is a
contaminated benchmark and the wrong host for a days-old package.

**Inputs.**

- One SFW picture of Gwen in three forms: a bust on an opaque background, the
  full-body cutout with alpha, and the cutout flattened onto black and onto
  white.
- Five clips of real SFW Gwen replies from a Phase 3 TTS candidate: about 1 s,
  3 s, 6 s and 12 s, plus 10 s of silence.
- A sprite mock of the same picture, for the comparison.

**Steps (about one day).**

1. Reproduce the vendor's claim on the bundled example.
2. Check whether a face is found on Gwen's art, on the bust and the full body.
3. Measure speed: five warm calls per clip, also on battery, in low-power mode,
   and with an STT job running.
4. Measure time to first frame, and count underruns against a 25 fps clock at
   0, 150 and 300 ms pre-roll.
5. Recover transparency from the black and white renders made with the same
   seed.
6. Judge a ten-second idle loop from silence.
7. Measure power and memory.
8. Run a blind owner comparison against the sprite mock, at real on-screen size
   and at bust size.

**Gates, fixed before any data.**

| Gate | Pass |
|---|---|
| G1 Face found on Gwen's real art | Yes, on bust and full body |
| G2 Render speed, warm, on battery | p95 ≤ 36 ms per frame |
| G3 Time to first frame, 3 s sentence | ≤ 300 ms, so S2 is not taxed |
| G4 Owner preference, blind, at real size | Prefers it to the sprite mock |
| G5 Alpha edges | Acceptable on hair at 100% zoom |
| G6 Energy | Speaking power acceptable; idle is a pre-rendered loop at zero GPU cost |

**Outcomes.**

- **G1 or G4 fails:** stop. Keep sprites, then Live2D.
- **G2 or G3 fails:** a smaller use remains, as an offline art tool for idle
  loops and blink frames.
- **All pass:** build a streaming tap and a sidecar for the shell (Phase 8), and
  finalise the art set as about 12 poses.

## 6. Security model

The laptop becomes a key to an always-on machine that also runs other sensitive
services. The model is layered:

1. **Loopback everywhere on the Mini.** Uvicorn, Ollama (which has no auth),
   Neo4j and every other datastore listen on `127.0.0.1`. Never bind `0.0.0.0`.
2. **One published surface**, through Tailscale Serve (HTTPS, tailnet only). No
   router port is opened.
3. **A path allowlist** in front of the coordinator (Phase 0). Wallet, strategy,
   `/docs`, `/openapi.json` and blanket `/api` are denied from the tailnet.
4. **Per-device, revocable tokens**, kept in the OS keychain on the laptop. The
   phone pairs by picking a matching number. Whether this satisfies SECURITY.md's
   "JWT before any network exposure" rule, or that rule is amended, is D13.
5. **A tailnet ACL** that restricts the laptop to the companion port, unless
   shell access is wanted separately.
6. **Laptop hygiene:** disk encryption and a short lock timeout.
7. **Audio privacy.** Raw microphone audio never leaves the laptop. TTS audio
   lives in the session's media directory and is cleared on `/reset`.
8. **No new agency.** The desktop surface grants no shell, file or screen tools.
   A session with nobody present runs read-class tools only. Any future tool
   class reuses `src/coordinator/services/tool_interceptor.py`.
9. **Eeva's execution path** (D3) is never reachable from the companion surface,
   whatever D3 decides.
10. **Least privilege (candidate).** The NEPHILIM services run under a dedicated
    OS user on the Mini (D2).
11. **Channel privacy.** Intimate conversation defaults to the desktop. Telegram
    carries short away-from-desk contact.

**Never run Voxta** or any of the reviewed third-party binaries on the Mini, in a
VM or otherwise.

## 7. Flags and new routes (proposed)

| Flag | Phase | Default |
|---|---|---|
| `VESSEL_STREAM_ENABLED` | 2 | OFF |
| `VESSEL_TTS_ENABLED` | 3 | OFF |
| Crisis routing | 4 | ON once validated (ADR-006 Phase 4) |
| `VESSEL_PROACTIVE_ENABLED` (plus the per-persona card `presence` block); requires crisis routing live | 4 | OFF |
| `VESSEL_NOTES_ENABLED` | 5 | OFF |
| Per-caller decision flags | 6 | OFF |
| Per-step prompt-order flags | 7 | OFF |

New routes, all behind the allowlist:

- `GET /sessions/{id}/stream`
- `POST /sessions/{id}/played`, `/played/complete`, `/interrupt`
- `GET /sessions/{id}/speech/{message_id}/{n}`
- `PUT /sessions/{id}/context/{key}`
- `POST /sessions/{id}/event`
- the presence heartbeat

The reply-stream protocol and presence routing are each candidates for their own
ADR when built.

## 8. Known pitfalls (from the videos)

| # | Pitfall | Seen | Designed out by |
|---|---|---|---|
| P1 | **Always-open microphone.** She answers narration and other speakers, and the author spends two videos telling her to be quiet | Desktop videos #14, #25 | Push-to-talk by default, a mute hotkey, and a hide hotkey. A wake word only with an "is this addressed to me?" check. Headphones or echo cancellation |
| P2 | **Formatting spoken aloud.** "Underscore" read out, then denied | #13 at 1:42 | The speech-normalisation stage (Phase 3), tested on a frozen sample of real replies |
| P3 | **Echo-question openers.** 5 of 11 replies open by repeating his word as a question ("A puppy?", "Ashamed?"), across two characters | #13, #18, #25 | Measure an opener-repeat rate in Gwen's eval before any fix. A short first sentence is good for latency; a repeated tic is not. Do **not** adopt Voxta's random reply-prefixing: our repetition was measured as canned-line replay, not model repetition |
| P4 | **Defended wrong vision readings.** The wrong clock, insisted on; she takes her own window for a picture | #18 at 7:16, #16 | Vision is out of scope. If ever added: ask-only, a keyword pre-gate plus a look / don't-look choice, an instruction to state uncertainty, and her own window hidden from capture |
| P5 | **Misheard names.** "Richard" for Zundamon; "it doesn't get your name" | #18 at 3:51, #23 | A recogniser vocabulary or initial prompt with the persona and owner names, plus a post-correction map |
| P6 | Delivery-tag overuse (`<chuckling>` on nearly every line, an audible giggle the author calls a bug) | capri-desktop source; Sims video | No in-stream tags. Affect is picked after generation (Phase 6) |
| P7 | The first reply after launch is slower (3.9 s against about 1.7 s) | Vision tutorial | Warm TTS and the model on desktop wake |
| P8 | The wrong persona answers when two are on screen | #23 at 1:59 | Addressee detection (Phase 9) |
| P9 | Random size or position after an automatic move annoys | capri-desktop release notes | No automatic movement by default |
| P10 | A proactive trigger failing silently | Voxta module code (`catch {}`) | Named outcomes in `companion_events` |
| P11 | **"No microphone" read as "use the server's microphone".** In Voxta, a client capability `audioInput: None` means "record through the server", not "no input". A game with its microphone off, beside a local Voxta server, had the server open that PC's microphone and send what it heard as the player's lines | `voxta-game-engine-sdk` branch `audio-input-disabled`, commit `cb5cb9dc`, open PR #2 (2026-12-11) | "No microphone" gets its own explicit value in the desktop client's capabilities, distinct from "use another device's microphone". The coordinator never opens a microphone on its own, and an absent or unknown value fails closed to no input |

## 9. Gates used in this plan

- **Voice-eval gate.** Frozen-gallery distinctiveness plus the hard-wall breach
  rate, match-or-beat, before any prompt-touching flag flips
  ([PERSONA_EVAL.md](../PERSONA_EVAL.md)). The 0.125 step size means one flip in
  eight is not significant; report the counts, not just the verdict.
- **Tool-firing eval** for anything that changes layout or adds a decision.
- **Detector recall audit** before a new classifier's verdicts are trusted,
  crisis detection included.
- **Groundedness eval** (`tests/evaluation/eval_groundedness_gate.py`, with its
  one-adversarial-miss veto) for any change to the gate.
- **Crisis-routing red-team and the Gate 4 dark-pattern audit** (ADR-006) before
  any persona speaks first.
- **Latency gate S2,** measured from push-to-talk key release, provisional until
  the Phase 0 baseline exists, with research turns reported separately.
- **Suppression and routing tests** (S6, S8) for proactivity.

## 10. Open decisions for the owner

| # | Decision | Recommendation |
|---|---|---|
| D1 | Desktop shell: Electron or Tauri | Electron. The macOS window config and the Live2D reference stack already exist there |
| D2 | Run the NEPHILIM services under a dedicated OS user (least privilege) | Yes, as its own small project after Phase 0 |
| D3 | Eeva's propose → confirm → execute wallet path against "she advises, never acts" | **Blocks Phase 9.** Whatever is chosen, the desktop surface stays read-only |
| D4 | Do the desktop and Telegram share one session, or only the memory? | Share memory and keep separate sessions at first; revisit after Phase 4 |
| D5 | Gwen's presence parameters: idle-line daily cap, quiet-hours window, which Mac events speak, whether the greeting may mention time away | Owner's call. Start conservative and widen, within the graceful-exit rule |
| D6 | Upload the reference pictures to the cloud image providers for the comparison? | Owner's call. Local mflux stays in the comparison either way |
| D7 | Amend ADR-013 for its three tensions: face before voice, desktop first with no 3D track, and finalise-then-speak instead of first-sentence token streaming | Yes, a short dated amendment when Stage 0 ships |
| D8 | Does the ADR-006 lift also cover love-bombing, variable-reward streaks, FOMO nudges and Gate 4's "proactive clinging" audit, for Gwen? | **Blocks Phase 4.** Until decided, those items stand and the Gate 4 audit applies in full |
| D9 | Do quiet hours also hold back report-back on work the owner started? | Yes, deliver at the end of quiet hours |
| D10 | Is it acceptable for Gwen's emotional-pull messages to travel over Telegram's servers? | Owner's call. The desktop is the private channel |
| D11 | The voice: chosen blind after the bake-off | — |
| D12 | Budget for the Live2D rig commission | Before Phase 8, and after the face-route spike: a passing talking head may make the rig unnecessary |
| D13 | SECURITY.md requires the JWT path before any network exposure and SSH-tunnel-only remote access. Enable JWT for the tailnet surface, or amend SECURITY.md to accept per-device tokens + allowlist + tailnet-only for that one surface? | **Blocks the Phase 0 exit.** Amend, with the controls listed explicitly |

## 11. Status (2026-11-29)

- **In flight:**
  - latency measurement (branch `feat/turn-latency-baseline`);
  - the secured companion surface, built but not published (branch
    `feature/companion-surface`).
- **Next:** the Phase 0 exit, then Stage 0 on the laptop. The art comparison
  starts now, and the face-route spike runs in the laptop's first week, before
  the art set is finalised.

## Appendix: research basis

The research was done on 2026-11-29 and was read-only: Voxta docs (256 pages),
its 18 public repos, the `capri-desktop` source, and 33 videos from the
ThatModGuy86 channel. Nothing was installed or run from any of them. The
essential findings follow.

**Latency, measured on the audio of the desktop videos.**

| Setup | Median gap, user stop → first sound | Range |
|---|---|---|
| Cloud, Capri face panel (11 turns) | 1.80 s | 1.20–2.35 s |
| Cloud, full body (5) | 1.65 s | 0.75–2.05 s |
| Cloud, screen vision on (10) | 1.65 s | 0.90–2.05 s |
| Cloud, Live2D (about 30) | about 1.8 s | 0.8–3.0 s |
| **Fully local, RTX 3090 (10)** | **2.95 s** | 1.95–3.85 s |

- One turn checked frame by frame splits a 2.1 s gap into about 0.7 s of
  transcript settling and 1.2–1.4 s of model plus first speech.
- Caption-timing estimates (2.5 s cloud, 4.0 s local) were superseded by these
  audio figures.
- Turns that used vision were not slower. The first reply after launch was 3.9 s.

**The models behind those numbers, read from frames.**

- **Cloud:** Gemma 4 31B for replies, with a Flash-Lite-class model for
  assistant, summary and action work.
- **Local:** Gemma 4 26B-A4B at IQ3_XXS on llama.cpp (13.4 GB), OmniVoice
  (2.6 GB) and faster-whisper `small.en` (0.8 GB). That is 16.8 GB for the three
  models; the system monitor showed 17.8 of 24 GB used in total.
- **Gwen:** `gemma4:26b` at Q4_K_M, 16.75 GiB on disk, at 50.7 tok/s decode. She
  runs a *lighter* quantisation of the model the author calls "dumber" locally.

**Gwen's own numbers [executed, read-only].**

- 498 turns since 2026-09-01: median reply 34 words, p90 77, 2.04 bubbles per
  turn.
- `latency_ms` NULL on every assistant row (1,936 at the time of the research).
- Legacy-path prompt evaluation: median 1,046 tokens, p90 1,817 (n=587).
  Durations are never logged.
- The rule-enforcement retry (ADR-014) fires on about 9% of turns. The
  groundedness gate (ADR-007) replaces a draft rather than retrying.
- Image generation evicts the chat model for about 5.5 min per picture, peaking
  near 20 GB.
- 287 of 292 real sessions (98.3%) never reach 10 user turns; the median session
  is one user turn.

**What makes the desktop companion feel present** (capri-desktop source and
frames), in order:

1. Never still: five independent timers (breathing over 4.8 s, blink every
   2.5–6 s, idle change every 20–40 s, plus effects).
2. Every sentence changes the picture, never repeating it consecutively.
3. The mouth is tied to the real audio with a 40 ms lead. The full-body sprite
   uses only a jaw-open switch: two pictures per pose at 50 Hz.
4. State always visible: live transcript, a thinking pose, words revealed as
   spoken.
5. Mood carries across sentences: an angry sentence holds the angry idles until
   a different feeling or 45 s of quiet.
6. She is told where she lives and what she cannot do, in a replaceable note.

Her art inventory is 65 pose folders, 39 eye and 13 mouth images, 47 MB, all on
one shared crop box. The desktop widget never speaks first. The only
speaking-first seen on the desktop is a start-of-chat greeting.

**The protocol shape (Voxta public client code).**

- Five server messages (`replyGenerating`, `replyStart`, `replyChunk{start, end,
  text, audioUrl, affect}`, `replyEnd`, `replyCancelled`) and two client
  acknowledgements (`speechPlaybackStart`, `speechPlaybackComplete`).
- Audio as one URL per sentence, synthesised on fetch; `silence:<ms>` for
  text-only surfaces.
- A turn ends at playback complete, not at reply end.
- Barge-in is triggered by recognised speech, not mic level. Partials arrive
  every 500 ms.
- End of turn is scaled by how finished the sentence sounds. Per-word confidence
  drives transcript repair. All-noise transcripts are dropped.
- Client capabilities declare audio input as `WebSocketStream`, `None` or
  `Disabled`. `None` means "the server records with its own microphone", so only
  `Disabled` means no input (found on a re-check on 2026-12-12; pitfall P11).

**Proactivity patterns (Voxta modules).**

- Events are tiered *note* / *event* / *urgent*, with a voice probability per
  event type (100 for "under attack", 20–50 for routine events).
- Cooldowns run per key (8–40 s), bursts are coalesced, only the latest event is
  flushed while she is speaking, and the backlog is not replayed on startup.
- Idle Follow-Up uses a short window (8–20 s) and a long one (2–8 min), each with
  an attempt count and a probability.
- No hourly budget or quiet hours exist anywhere in their code, and every
  proactive trigger swallows its errors. Soul Vessel adds budgets, quiet hours
  and named outcomes.

**Decisions.**

- Voxta's pick-from-a-list Decisions service: Gemma 4 12B 961 ms → 281 ms, and a
  27B model 8.0 s → 0.41 s (on an RTX 4090, vendor figures).
- Our equivalent is a `format=` enum on the loaded model. It costs 0 GiB, and
  ADR-020 measured grammar extraction at 16/16 against 5/16 for free tool calls.
- Model-volunteered tools in a roleplay chat collapse here (5/5 → 0/5 at
  depth 16).

**Memory headroom on the Mini.**

- gemma4 holds 16–19 GiB.
- The voice loop (STT plus TTS plus bge-m3) is about 2–5 GiB [assumed sizes],
  which fits if image generation stays exclusive under the arbiter.
- A second resident chat model does not fit (ADR-008).

**Not verified.**

- No speech model was run on Apple Silicon.
- Voice quality was not assessed by ear.
- Click-through and Spaces behaviour of the shells was not tested on macOS.
- Whether `gemma4:26b` in Ollama accepts images was not tested.
