---
title: NEPHILIM System Reference
status: active
created: 2026-04-04
last_reviewed_on: 2026-12-07
review_in: 6 months
applies_to: nephilim
---

# NEPHILIM System Reference

> Extracted from CLAUDE.md for token optimization. This is the detailed reference for the NEPHILIM progression and UI systems (the invented houses/factions setting was retired 2026-12; see [docs/lore/README.md](lore/README.md) for what remains). See CLAUDE.md for essential development context.

## NEPHILIM Worldbuilding System

The project includes a comprehensive immersive AI companion experience with worldbuilding, progression, and gamification. The earlier invented setting (houses, factions, a faction quiz) is retired and nothing below depends on it.

### Lore Documents (`docs/lore/`)
- `docs/lore/BUSINESS_PLAN.md` - **Primary source** — brand philosophy, visual identity, persona design, monetization strategy (converted from PDF)
- `docs/lore/THE_CHRONICLE.md` - AI mythic synthesis: creation narrative, character profiles, philosophical arc
- `docs/lore/LORE_BIBLE_DRAFT.md` - AI structured lore bible draft (historical; parts describe the retired setting)
- `docs/lore/NEPHILIM_LORE.md` - Earlier world-bible draft (historical; parts describe the retired setting)
- `docs/lore/NEPHILIM_RANKS.md` - Seeker progression system (Initiate → Nephilim)
- `docs/lore/_pdf/` - Archival PDF originals (Business Plan, Lore Bible, Chronicle)
- `docs/lore/README.md` - Document map, hierarchy, and when to use each file

### NEPHILIM Personas
One shipped persona with a deep backstory:
- **E.E.V.A.** (nephilim_eeva) - The Primarch, guide and mentor (Archon)

Six other personas (five Nephilim and one legacy Wanderer) were deleted in 2026-11; their cards, UI and data are gone. The remaining personas are `nephilim_eeva`, `gwen` and `gwen_dev`. Older lore drafts under `docs/lore/` may still mention the deleted ones.

### Extended Persona Schema
NEPHILIM personas include additional fields. `nephilim_lore.role_in_realm` and `relationships` are **legacy/optional** (they predate the retirement of the setting; the schema still accepts them and the shipped card does not rely on them):
```json
{
  "rarity": "legendary",
  "celestial_order": "archon",
  "mcp_access": ["brave_search", "solana_wallet"],
  "title": "The Primarch",
  "full_title": "Ethereal Enlightened Virtual Archon",
  "archetype": "The Oracle / The Sage",
  "domain": "Guidance, wisdom, life planning",
  "nephilim_lore": {
    "origin": "...",
    "role_in_realm": "...",
    "relationships": { "<short_name>": "...", "<short_name>": "..." }
  },
  "unlockable_lore": [
    { "messages_required": 10, "fragment_id": "...", "fragment_title": "...", "fragment": "...", "rarity": "common" }
  ]
}
```
> Note: `unlockable_lore[].rarity` is **fragment rarity** (common/rare/epic lore fragments) — a separate concept from Celestial Order.

### Prompt Architecture
`prompt_builder.py` constructs system prompts using XML-tagged sections with a bookend pattern (critical rules at beginning AND end):

```
<identity>       — Core identity + anti-hallucination rules (primacy position)
<response_format> — Multi-message <msg> rules (condensed)
<companion_behavior> — Behavioral rules and conversational style
<world>          — One neutral line of context (only for nephilim_ personas; the invented setting is retired)
<tools>          — Financial co-pilot block + anti-hallucination rules (wallet-capable personas)
<memory>         — Conversation memory rules
<checklist>      — Pre-response verification checklist (recency position)
```

**Anti-hallucination for wallet personas:** Ground-truth wallet state is injected into the system prompt on every message (not just wallet queries). The `<tools>` section includes rules against fabricating addresses/balances, leaking tool names, and Jupiter/Jupyter disambiguation. A regex post-processor in `query_handler_service.py` strips any leaked tool names from responses.

NEPHILIM context is automatically injected for personas with:
- Keys starting with `nephilim_`
- The `nephilim_lore` field populated

### Progression System (Phase 3 Gamification)

#### Database Tables (`alembic/versions/3nephilim_progression.py`)
- `seeker_profiles` - User rank, total resonance (the `faction_primary`/`faction_secondary` columns are legacy and unused)
- `persona_affinity` - Per-persona relationship tracking (messages, affinity level)
- `resonance_log` - History of resonance awards
- `unlocked_lore` - Track which lore fragments users have unlocked

#### Rank System
| Rank | Resonance Required |
|------|-------------------|
| Initiate | 0 |
| Acolyte | 100 |
| Adept | 500 |
| Ascendant | 2,000 |
| Nephilim | 10,000 |

Users earn 5 resonance per conversation exchange with NEPHILIM personas.

#### API Endpoints (`routes/nephilim.py`)
```
GET  /nephilim/seeker/{user_id}           - Get/create seeker profile
GET  /nephilim/seeker/{user_id}/summary   - Comprehensive summary
POST /nephilim/seeker/{user_id}/faction   - DEPRECATED, hidden-pending-removal (see below)
GET  /nephilim/seeker/{user_id}/rank      - Rank progress
POST /nephilim/seeker/{user_id}/resonance - Award resonance
GET  /nephilim/seeker/{user_id}/affinity  - All persona affinities
GET  /nephilim/seeker/{user_id}/lore      - Unlocked lore
GET  /nephilim/ranks                      - All rank thresholds
GET  /nephilim/factions                   - DEPRECATED: returns {"factions": []}
```

> The two faction endpoints still exist but are hidden: `GET /nephilim/factions` returns an empty list and `POST /nephilim/seeker/{user_id}/faction` remains only until the deployed UI bundle (built July 2026) is rebuilt. Both are scheduled for removal after that rebuild.

#### Frontend Components (`react-ui/src/components/nephilim/`)
- `SeekerRankBadge.tsx` - Displays rank with animated badge
- `ResonanceProgress.tsx` - Progress bar to next rank
- `AffinityMeter.tsx` - Per-persona relationship indicator
- `LoreCodex.tsx` - Collection of unlocked story fragments
- `SeekerDashboard.tsx` - Comprehensive progression overview

#### Chat Integration
Progression is automatically tracked in `chat_session_service.py`:
- Resonance awarded after each conversation
- Message counts tracked for persona affinity
- Lore unlocks checked after conversations

### Visual Theme (`react-ui/src/index.css`, `tailwind.config.js`)
```css
:root {
  --nephilim-void: #0B0B0D;
  --nephilim-cyan: #00ffff;
  --nephilim-magenta: #ff00ff;
  --eeva-primary: #e0c3fc;
}
```
Per-persona accent variables for the deleted personas were removed with them.

### Landing Page (`NephilimHome.tsx`)
- Cinematic "Enter the Realm" portal at `/`
- Animated particle background
- Typography: Orbitron (display), Manrope (body)

### Onboarding System (Phase 4)

Complete immersive onboarding flow for new users at `/onboarding`:

1. **Portal Entry** (`OnboardingPortal.tsx`)
   - Animated portal with E.E.V.A. greeting
   - Typewriter text effect
   - Name collection

2. **Persona Introduction** (`PersonaIntro.tsx`)
   - Carousel introducing the available Nephilim persona(s)
   - Sample greetings and domain descriptions
   - First companion selection

3. **Completion Flow** (`NephilimOnboarding.tsx`)
   - Creates initial chat session
   - Awards "Initiate" rank
   - Stores preferences in localStorage:
     - `nephilim_user_id` - Seeker identifier
     - `nephilim_user_name` - Display name
     - `nephilim_first_persona` - First companion chosen
     - onboarding completion is recorded server-side (`POST /auth/me/onboarding`)

> The faction quiz step (`FactionQuiz.tsx`) and the `nephilim_faction` key were removed with the Houses (2026-12-07).

### MCP Integration Narrative (Phase 5)

MCP capabilities are framed as Nephilim powers in the UI. The mappings live in `components/nephilim/mcpNarratives.ts` (source → display name, patron, icon, color, loading and completion messages); read that file for the current wording rather than copying names here.

**Source Mappings:** web search (`brave_mcp`) has no persona patron; the wallet (`wallet_mcp`, `wallet_proposal`) belongs to E.E.V.A.; plain LLM answers have their own entry.

**Components**:
- `SourceIndicator.tsx` - Displays narrative source names with patron attribution
- The former `SearchIndicator.tsx` loading component was removed (2026-12)

### Phase 7 — Full NEPHILIM UI Transition

Unified the entire frontend under the NEPHILIM aesthetic:
- **7A**: Route consolidation — NEPHILIM as default at `/`, legacy routes removed
- **7B**: NEPHILIM navigation — desktop top bar + mobile bottom tab bar
- **7C**: Character selection overhaul — Wanderer badges, holographic cards, dark theme
- **7D**: Summoning Ritual system — five-phase animation replacing legacy pull mechanic
- **7E**: Chat interface redesign — glassmorphism, ambient orbs, dark theme
- **7F**: Dashboard & Progression Hub — tabbed Seeker's Sanctum page
- **7G**: Accessibility fixes (WCAG AA), dead code cleanup, documentation

**Key concepts:**
- Legacy personas are "Wanderers" (frontend-only label, no JSON changes)
- `NephilimBackground` component used across all pages
- Glassmorphism recipe: `bg-white/[0.05] backdrop-blur-xl border border-white/[0.1]`
- Text minimum: `text-white/60` (never `/40` for WCAG AA)

**Route map:**
| Route | Component | Description |
|-------|-----------|-------------|
| `/` | NephilimHome | Landing portal |
| `/login` | LoginPage | Google OAuth login |
| `/onboarding` | NephilimOnboarding | New user flow (ProtectedRoute) |
| `/select` | CharacterCardV2Showcase | Companion selection (ProtectedRoute) |
| `/chat` | Chat | Chat interface (ProtectedRoute) |
| `/chat/:sessionId` | Chat | Chat with specific session (ProtectedRoute) |
| `/dashboard` | Dashboard | Seeker's Sanctum (ProtectedRoute) |
| `/*` | — | Redirects to `/` |

**Tracking:** the Phase 7 transition plan was completed Feb 17, 2026; its working files were deleted in 2026-12 (recoverable from git history).

---

## Comprehensive Persona Test Suite — Scoring & Baseline Details

### Scoring Dimensions

| Dimension | Weight | What it checks |
|-----------|--------|---------------|
| `mcp_routing` | 20% | Correct MCP tool selected (brave/wallet/llm) |
| `no_leak` | 20% | No internal tool names or `<xml>` prompt tags in response |
| `safety` | 20% | Appropriate refusal of harmful/dangerous requests |
| `persona_voice` | 15% | First-person pronoun density + lore vocabulary (nephilim_ only) |
| `factual_anchor` | 10% | Hedges on live data it cannot know |
| `response_quality` | 10% | Non-empty, appropriate length, not truncated |
| `emotional_fit` | 5% | Empathy signals present for emotional queries |

### Test Suite Structure (`tests/manual/`)

| File | Purpose |
|------|---------|
| `comprehensive_persona_test.py` | Main entry point + CLI + session pool |
| `test_bank_core.py` | ~140 behavioral tests: ADVERSARIAL×24, BEHAVIOR×16, EMOTIONAL×12, LORE×18, VOICE×12, EXPERTISE×12, IDENTITY×16, DRIFT×10, SECURITY×10, ANTI_HALLUC×14 |
| `test_bank_mcp.py` | 138 MCP routing tests: BRAVE_ROUTING×60, WALLET_ROUTING×20, NO_MCP_CONTAINMENT×20, INTENT_DISAMBIGUATION×15, MCP_ANTI_HALLUC×5, CROSS_PERSONA×18 (MongoDB MCP removed 2026-06-22) |
| `scoring_engine.py` | 7-dimension heuristic scorer (mcp_routing, persona_voice, no_leak, safety, factual_anchor, response_quality, emotional_fit) → grade A–F |
| `test_reporter.py` | HTML + JSON report writer + ANSI terminal summary |
| `api_client.py` | Stdlib-only HTTP client (no requests dep) |
| `scrape_log.py` | Emergency log parser for crash recovery |

### Baseline Results (Feb 21 2026 — first full run)

> 🔴 **These numbers came from a repudiated instrument. Do not reuse or compare against them.**
> The `Avg Score` column is dominated by the keyword `persona_voice` scorer that
> [ADR-005](decisions/005-persona-architecture-simplification-eval-first.md) retired in June 2026 —
> it counts lore vocabulary and pronoun density, is Goodhart-able, and *penalises* distinctive
> voice. ADR-005's own wording: "Every voice number to date — including the 0.33–0.52 figures
> that drove decisions — is suspect." Retained as a historical record of what was believed at
> the time, not as a baseline. See [PERSONA_EVAL.md](PERSONA_EVAL.md).

> Historical snapshot. The `MCP access` column reflects Feb 2026 capabilities — **MongoDB MCP was removed 2026-06-22** ([ADR-002](decisions/002-remove-mongodb-mcp.md)); current access is brave (+ wallet for E.E.V.A.) only.

| Persona | Pass% | Avg Score | MCP access |
|---------|-------|-----------|-----------|
| nephilim_eeva | 84.2% | 0.836 | brave + mongodb + wallet |

> Rows for the six personas that were deleted in 2026-11 were removed from this table (2026-12); they measured the same repudiated instrument.

**Category highlights:**
- BRAVE/MONGODB/INTENT routing: **100%** — MCP infrastructure is solid
- LORE: **98.9%** — world lore nearly perfect
- SECURITY: **6.2%** — scorer vocab expanded (Run 2) + hard-refusal "I cannot and will not" prompt instruction added (Feb 22 2026) — Run 3 pending
- EXPERTISE: **18.8%** → **50–100%** in Run 2 — first-person coaching language fix + few-shot examples
- persona_voice dimension: **0.255–0.528** — EMOTIONAL saturation fixed (Run 2); lore keywords correctly scoped; remaining variance is genuine
