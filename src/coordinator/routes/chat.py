# src/coordinator/routes/chat.py
"""Chat API endpoints."""

from __future__ import annotations

import hashlib
import logging
import re
import time

from fastapi import APIRouter, HTTPException

from .. import research_trace
from .. import startup  # module ref for call-time getter resolution (tests patch
                        # src.coordinator.startup.get_* to neutralize deps); cycle-free.
from ..schemas import ChatBody, GreetBody, ImpersonateBody, NarrateBody, ResponseMetadata, SourceType
from ..config import get_settings, get_persona_sampling_overrides
from ..llm_client import create_llm_client, log_context_stats, estimate_tokens
from ..prompt_builder import build_constraint_reminder, build_graph_rules_block
from ..rule_compliance import check_reply, reinforcement_for
from ..wall_detectors import observe
from ..wallet_capability import may_enter_wallet_flow, redact_recovery_phrases_in
from ..persona_memory import (
    build_system_prompt,
    build_greeting_user_prompt,
    get_persona_card,
)
from ..tool_definitions import (
    classify_query_intent,
    classify_query_intent_ex,
    get_tools_for_query,
)
from ..tools.intent_classifier import QueryIntent
from ..services.first_person_service import post_process_first_person
from ..services.query_handler_service import QueryHandlerService
from ..services.message_processing_service import (
    apply_word_substitutions,
    force_multi_message_split,
    parse_multi_message_response,
    strip_role_prefix_leaks,
)
from ..services.chat_session_service import handle_session_chat
from ..services.resource_arbiter import ResourceBusyError

router = APIRouter(tags=["chat"])
logger = logging.getLogger(__name__)


#: Reply paths that do NOT run the post-generation rule check, named so the gap is a
#: recorded decision rather than an implied guarantee. Verified 2026-09-29 by reading
#: every reply path in this module and in QueryHandlerService.
#: Updated 2026-09-29. The tool-brain lanes WERE the largest gap and are now covered
#: (see _enforce_on_response at the call site). These remain uncovered, and the list is
#: deliberately longer than it was: the old version named only the paths that skip
#: _build_llm_response, not the ones that reach it and skip the RETRY.
_RULE_CHECK_UNCOVERED_PATHS = (
    "greet() — builds its response dict inline",
    "QueryHandlerService._finalize_response — the brave and wallet lanes",
)


def _regenerate_once_on_violation(
    card,
    system: str,
    user_compiled: str,
    user_message: str,
    answer: str,
    metadata,
    *,
    log_context: str,
) -> tuple[str, bool]:
    """At most ONE regeneration when a post-generation rule check fired.

    Returns `(answer, still_violating)`. `still_violating` is True when the reply being
    returned breaks a rule — either because enforcement is off, or because the retry also
    failed. The caller does not have to act on it, but it is not hidden.

    THE CAP IS THE ABSENCE OF A LOOP, copied deliberately from
    ToolBrainService._synthesize_with_refusal_retry: straight-line code with one extra
    `_complete_or_503`, so "at most once" is provable by reading rather than by trusting a
    counter. `config/graph.py` and ADR-014 have both promised exactly one retry since
    2026-09-26 while no loop existed at all, so the promise is written in code here before
    anything can widen it.

    THE REINFORCEMENT GOES ON THE USER TURN, not the system prompt. `build_system_prompt`
    is `lru_cache`d on the persona selector, so mutating `system` would either poison that
    cache or bypass it; and it would move llama.cpp's prefix-cache divergence point to the
    very start of a ~3.5K-token prefix, making the retry pay full prefill. Appending to
    `user_compiled` keeps the whole system prefix byte-identical. It also matches the
    convention already used for `build_constraint_reminder` and the `[Remember: ...]`
    self-reminder, which are bracketed lines on the user turn for the same recency reason.

    WHAT IS RETURNED ON FINAL FAILURE: attempt 2, not attempt 1. A reply that was
    regenerated under an explicit correction is the better of the two even when the
    checker still objects, and silently preferring attempt 1 would make the retry
    unobservable from the outside.
    """
    try:
        violations = check_reply(answer, user_message)
    except Exception as exc:  # noqa: BLE001 — a checker must never fail a turn
        logger.warning("%s rule check skipped (non-fatal): %s", log_context, exc)
        return answer, False
    if not violations:
        return answer, False

    if not get_settings().graph.enforce_rules:
        # Detected and reported, deliberately not corrected. This is the shipped default.
        logger.info("%s %d violation(s) detected, enforcement OFF (GRAPH_ENFORCE_RULES)",
                    log_context, len(violations))
        return answer, True

    line = reinforcement_for(violations[0])
    logger.info("%s regenerating once: %s", log_context, violations[0].rule)
    t0 = time.time()
    try:
        reinforced = user_compiled + "\n\n" + line
        retry = _complete_or_503(card, system, reinforced, log_context=log_context)
    except Exception as exc:  # noqa: BLE001 — a failed retry must not fail the turn
        logger.warning("%s regeneration failed (%s); keeping attempt 1", log_context, exc)
        return answer, True

    # GUARDED, like the first check at the top of this function. It was not, so a checker
    # that throws only on the retry text would 500 the turn -- and the retry text is by
    # construction the one input no test has seen.
    try:
        still = bool(check_reply(retry, user_message))
    except Exception as exc:  # noqa: BLE001 — a checker must never fail a turn
        logger.warning("%s post-retry check skipped (non-fatal): %s", log_context, exc)
        still = False
    logger.info("%s regeneration took %.1fs; still violating=%s",
                log_context, time.time() - t0, still)
    return retry, still


def _enforce_on_response(
    response: dict, *, card, system: str, user_compiled: str, user_message: str,
    persona_name: str, metadata, log_context: str,
) -> dict:
    """Run the one-shot enforcement retry over an ALREADY-BUILT response dict.

    The legacy branch enforces on a bare string before building its response. Every other
    lane builds the response first, so enforcing there means rebuilding it -- word
    substitutions and the multi-message split are applied inside `_build_llm_response`,
    so mutating `answer` in place would leave `message_flow` and `message_count`
    describing the PREVIOUS text. That is the bug this helper exists to not have.

    Lane-specific keys (`used_search`, and anything else a caller set) are carried over,
    because they are telemetry about what the lane did and the retry does not change it.
    """
    # `answer` IS A LIST WHEN THE REPLY SPLIT INTO BUBBLES -- `_build_llm_response` returns
    # `messages if flow_type == "multi" else messages[0]`, and the model emits <msg> tags
    # on most turns. The first version of this guard read `if not isinstance(answer, str):
    # return response`, which silently skipped enforcement on every multi-bubble reply:
    # 24 of 37 in the one real session measured. Detection still logged the violation, so
    # the telemetry said the wall broke while nothing acted on it.
    #
    # The A/B could not catch this. It posts to Ollama directly and never builds a
    # response dict, so the -96% was measured on a path that does not contain this
    # function. That is the same shape as the defect this whole change set exists to fix
    # -- a guard that is correct in isolation and never reached -- and I wrote it, with a
    # comment explaining why it was safe.
    raw = response.get("answer")
    if isinstance(raw, list):
        # Joined for the CHECK and as attempt 1's text. Lossy on the <msg> tags, which is
        # fine: the detector is sentence-based and the retry regenerates from scratch, so
        # the tags are noise rather than content. If the retry changes the text,
        # `_build_llm_response` re-parses whatever the model emitted, tags included.
        answer = "\n\n".join(a for a in raw if isinstance(a, str))
    elif isinstance(raw, str):
        answer = raw
    else:
        return response
    if not answer:
        return response
    new_answer, _still = _regenerate_once_on_violation(
        card, system, user_compiled, user_message, answer, metadata,
        log_context=log_context)
    if new_answer == answer:
        return response
    rebuilt = _build_llm_response(
        new_answer, user_message, persona_name, metadata,
        word_substitutions=card.get("word_substitutions"))
    for k, v in response.items():
        if k not in rebuilt:
            rebuilt[k] = v
    return rebuilt


def _build_llm_response(
    answer: str,
    user_message: str,
    persona_name: str,
    metadata: ResponseMetadata,
    word_substitutions: dict | None = None,
) -> dict:
    """Post-process LLM output into a standard response dict."""
    import re as _re
    answer, was_rewritten = post_process_first_person(answer, persona_name)

    # POST-GENERATION RULE CHECKS. Detection runs unconditionally; only REGENERATION is
    # gated on GRAPH_ENFORCE_RULES, and that happens at the generation sites rather than
    # here (this function has the verdict but not the inputs needed to call the model).
    #
    # WHY IT LIVES HERE. check_reply and reinforcement_for were imported at the top of
    # this module and NEVER CALLED -- the commit that claimed to "enforce address in
    # code" added exactly one line to this file, the import, and ruff runs
    # continue-on-error so nothing flagged it. Meanwhile _rule_tiers/gwen.yaml demoted
    # her address rule to LAST of five hard walls with the justification "enforced in
    # code, so it needs the prompt least of all", and the render budget then dropped it
    # from the prompt entirely. Three layers deferring to each other, none running.
    #
    # ⚠️ CORRECTION TO AN EARLIER VERSION OF THIS COMMENT, which claimed this was "the
    # one place every reply passes through". IT IS NOT, and the claim was checked and
    # found false: `greet()` builds its response dict inline, and
    # QueryHandlerService._finalize_response serves the brave and wallet lanes. Neither
    # calls this function, so neither is covered. What this function IS is the one place
    # every LLM-LANE reply passes through, which is where the address rule lives. The
    # gap is named in `_RULE_CHECK_UNCOVERED_PATHS` below rather than left implied.
    #
    # DETECTION IS NOT GATED because it cannot change a reply -- it only records. Making
    # it conditional would reproduce the original defect: a violation nobody can see.
    try:
        violations = check_reply(answer, user_message)
        # ALWAYS assigned, never only-on-violation. `metadata` is a single object shared
        # across a regeneration attempt, so an `if violations:` with no else would leave
        # attempt 1's verdict standing on a compliant attempt 2 -- reporting a violation
        # that the retry had already fixed.
        metadata.rule_violations = [v.rule for v in violations]
        for v in violations:
            logger.warning("[Rules] %s violated: %s", v.rule, v.detail)
        # Detection-only observations for the walls production does NOT enforce. Same
        # try/except, same unconditional assignment, and deliberately NOT merged into
        # `violations`: these feed telemetry, never _regenerate_once_on_violation. A
        # false positive there would replace a good reply with one generated under a
        # wrong correction, and their false-positive rate on the enforcement population
        # has never been measured.
        metadata.wall_observations = observe(answer)
        for o in metadata.wall_observations:
            logger.info("[Walls] %s appears broken (%s, detection only)",
                        o["rule"] or o["category"], o["category"])
    except Exception as exc:  # noqa: BLE001 — a checker must never fail a turn
        logger.warning("[Rules] post-generation check skipped (non-fatal): %s", exc)

    # ADR-012: persona-configurable whole-word substitutions (e.g. shaft→cock).
    # No-op unless the card declares `word_substitutions`.
    answer = apply_word_substitutions(answer, word_substitutions)

    # Convert <Assistant> separators to <msg> tags (LLM sometimes uses them as message delimiters)
    if _re.search(r'<[Aa]ssistant>', answer):
        answer = _re.sub(r'</?[Aa]ssistant>\s*', '</msg>\n<msg>', answer)
        answer = _re.sub(r'^</msg>\s*', '', answer)
        answer = _re.sub(r'\n<msg>\s*$', '', answer)
        if '<msg>' in answer and not answer.strip().startswith('<msg>'):
            answer = f'<msg>{answer}'
        if '</msg>' in answer and not answer.strip().endswith('</msg>'):
            answer = f'{answer}</msg>'

    # Strip leading role prefixes + any fabricated next turn ("\nUser: ..."). This
    # path previously had no role-leak handling at all (only _finalize_response did,
    # and only for a leading "Assistant:").
    answer = strip_role_prefix_leaks(answer)

    answer = force_multi_message_split(answer, user_message)
    messages, flow_type = parse_multi_message_response(answer)

    metadata_dict = metadata.model_dump()
    metadata_dict["is_multi_message"] = (flow_type == "multi")
    metadata_dict["message_count"] = len(messages)

    return {
        "answer": messages if flow_type == "multi" else messages[0],
        "message_flow": flow_type,
        "message_count": len(messages),
        "used_search": False,
        "metadata": metadata_dict,
        "rewritten": was_rewritten,
    }


def _get_dependencies():
    """Assemble the per-request dependency bundle from the startup singletons.

    Resolves each getter through the ``startup`` module at call time so tests
    patching ``src.coordinator.startup.get_*`` neutralize the whole bundle.
    """
    return {
        "brave_client": startup.get_brave_client(),
        "session_repo": startup.get_session_repo(),
        "message_repo": startup.get_message_repo(),
        "summary_repo": startup.get_summary_repo(),
        "emotional_state_repo": startup.get_emotional_state_repo(),
        "memory_manager": startup.get_memory_manager(),
        "conversation_summarizer": startup.get_conversation_summarizer(),
        "user_profile_repo": startup.get_user_profile_repo(),
        "episodic_memory_rag": startup.get_episodic_memory_rag(),
        "fact_extractor": startup.get_fact_extractor(),
        "fact_extraction_worker": startup.get_fact_extraction_worker(),
        "memory_fact_repo": startup.get_memory_fact_repo(),
        "seeker_progression_repo": startup.get_seeker_progression_repo(),
        "session_note_repo": startup.get_session_note_repo(),
    }


def _complete_or_503(card, system: str, user_prompt: str, *, log_context: str) -> str:
    """Run a plain LLM completion, translating any failure into a retryable 503.

    Ollama can be transiently unavailable; surface that as a 503 whose detail is
    the exception *type name only* (never the raw message — no internal leak).
    """
    try:
        client = create_llm_client(card)
        return client.complete(system=system, user_prompt=user_prompt)
    except ResourceBusyError:
        # NOT a 503 and NOT an outage. The machine is deliberately leased to a
        # generation and the companion model is unloaded for it. Re-raised
        # untouched so the app-level handler can answer in voice; masking it
        # here is what made a correct refusal read as "Something went wrong on
        # my end" twice in a row while an image rendered normally.
        raise
    except Exception as e:
        logger.error(f"{log_context} LLM completion failed: {e}", exc_info=True)
        raise HTTPException(
            status_code=503,
            detail=f"LLM service temporarily unavailable: {type(e).__name__}",
        )


def _apply_groundedness_gate(
    card, user_message: str, answer: str, metadata: ResponseMetadata,
    extra_system_context: str | None = None,
) -> str:
    """Run the groundedness gate (ADR-007) on a no-tool-call draft.

    Covers the routing-miss case: when the intent router decides no tool is
    needed at all, none of the SearchSettings guards (query_resolution,
    relevance_gate) are reachable — they live inside the tool-calling path.
    This is a second, independent check on the DRAFT itself.

    No-op (returns `answer` unchanged) when GROUNDEDNESS_GATE_ENABLED is off —
    byte-identical to legacy in that case. Fails open on any error (including
    LLM-client construction) so this can never make a response worse than the
    pre-gate path.
    """
    from ..services.groundedness_gate_service import GroundednessGateService

    try:
        # Pass the classifier temperature EXPLICITLY. create_llm_client prefers
        # the persona card's own model_preferences.temperature over the global,
        # so without this the fact-checker inherits the SPEAKING persona's
        # creative setting — cipher 0.65, eeva 0.7, nyx 0.95 — giving one safety
        # control six sensitivities and different verdicts for a byte-identical
        # draft. None restores the old inherit-from-persona behaviour.
        client = create_llm_client(
            card, temperature=get_settings().groundedness.classifier_temperature
        )
        gate = GroundednessGateService(llm_client=client)
        # Hand the gate the numbered recall block, so a RECITED fact is not
        # judged as an invented one. Without this the gate destroyed three
        # correct answers on its first live run beside the frame — see
        # `context_framing.recalled_facts_for_grounding`.
        from ..context_framing import recalled_facts_for_grounding

        verdict = gate.check(
            user_message, answer,
            grounding=recalled_facts_for_grounding(extra_system_context),
        )
        if verdict.should_abstain:
            metadata.source_type = SourceType.GROUNDEDNESS_ABSTAIN
            return gate.abstain_message()
        return answer
    except Exception as e:  # noqa: BLE001 - gate must never break chat
        logger.warning(f"[GroundednessGate] Integration error ({e}); returning original answer")
        return answer


# Appended to the persona system prompt ONLY in ungated mode. Deliberately
# short and behavioural (no persona/voice language) so it steers tool choice
# without competing with the ADR-005 voice_signature for the model's attention.
_SEARCH_TRIGGER_GUIDANCE = """

<tool_guidance>
Look it up with a search tool instead of answering from memory whenever the
answer depends on the outside world rather than on you or this conversation:
- current facts: who currently holds a role, prices, scores, statistics
- anything recent, latest, upcoming, or changing
- specific real organisations, people, products, places, or software versions
Do NOT search for how you feel, your own nature, this conversation, your
world's lore, opinions, creative writing, or anything the user tells you.
</tool_guidance>"""


#: Tools whose value is what they DO, not what they return. They answer
#: without searching, so they need their own success branch — see below.
_SIDE_EFFECT_TOOLS = frozenset({"generate_image"})


#: Tools that mean "go and look this up". Offering them still lets the model
#: propose research, which catches what the router misses, but neither trigger
#: runs a search itself.
_RESEARCH_TOOLS = frozenset({"web_search", "news_search", "brave_web_search"})
#: Set on a research response, which already enforced rules with its evidence.
_RULES_ENFORCED = "_rules_enforced"
_MSG_TAG = re.compile(r"</?msg>", re.IGNORECASE)
#: Below this, a consequential answer rests on snippets, so she declines to give one.
MIN_PAGES_CONSEQUENTIAL = 2


def _with_citations(answer: str, citations: str) -> str:
    """Put citations where the reply parser keeps them.

    Text after the last </msg> is dropped when a reply is split into bubbles, so
    citations appended to the end vanished from every reply in that format.
    """
    head, tag, tail = answer.rpartition("</msg>")
    if not citations or not tag:
        return answer + citations
    return f"{head}{citations}{tag}{tail}"


def _start_research(*, policy, trigger, card, system, body, history, metadata, persona_name):
    """Build the outbound query for a proposed research turn, then run it."""
    from ..services import persona_lines
    from ..services.query_resolution_service import QueryResolutionService
    from ..services.research_policy import (
        carries_private_term, private_terms, query_is_clean, recent_user_turns, research_cap,
    )

    key = card.get("key", "")
    private = private_terms(card, getattr(body, "extra_system_context", None))

    # A freshness turn sends the message itself, so one that names something private
    # is left to the conversation: "how much does Daddy love this" is not a lookup.
    if trigger == "freshness" and policy.query_turns and carries_private_term(body.message, private):
        return None

    def spoken(situation, status):
        research_trace.note_declined(key, status)
        metadata.source_type = SourceType.LLM
        metadata.tools_used = []
        response = _build_llm_response(
            persona_lines.line(key, situation), body.message, persona_name, metadata,
            word_substitutions=card.get("word_substitutions"),
        )
        response[_RULES_ENFORCED] = True
        return response

    session = getattr(body, "session_id", "") or ""
    if session and not research_cap.allow(session, get_settings().search.research_hourly_cap):
        return spoken("research_paused", "capped")

    # Freshness sends the checked message itself. Resolution folds in history, which
    # would carry private turns past that check.
    query, resolve_ms, origin = body.message, 0, "message"
    if trigger != "freshness":
        turns = recent_user_turns(history, policy.query_turns)
        compiled = "\n\n".join(f"User: {t}" for t in turns)
        started = time.monotonic()
        resolver = QueryResolutionService(create_llm_client(card)._llm_service)
        resolved = resolver.resolve(f"{compiled}\n\nUser: {body.message}")
        resolve_ms = int((time.monotonic() - started) * 1000)
        if resolver.needs_clarifying(resolved):
            return spoken("research_unclear", "clarify")
        if policy.query_turns and not query_is_clean(resolved, body.message, private):
            return spoken("research_unclear", "clarify")
        if resolved != body.message:
            query, origin = resolved, "rewrite"

    return _research_turn(
        card=card, system=system, body=body, query=query, trigger=trigger, metadata=metadata,
        persona_name=persona_name, resolve_ms=resolve_ms, policy=policy, origin=origin,
    )


def _research_turn(*, card, body, metadata, persona_name, **kwargs):
    """The one place a research turn runs. Never falls through to legacy, which
    would search a second time for the same turn."""
    from ..services import persona_lines

    try:
        return _run_research(card=card, body=body, metadata=metadata,
                             persona_name=persona_name, **kwargs)
    except Exception as e:  # noqa: BLE001 - legacy here would mean a second search
        logger.warning(f"[Research] failed after retrieval ({e})")
        metadata.source_type = SourceType.LLM
        metadata.tools_used = []
        response = _build_llm_response(
            persona_lines.line(card.get("key", ""), "research_empty"), body.message,
            persona_name, metadata, word_substitutions=card.get("word_substitutions"),
        )
        response[_RULES_ENFORCED] = True
        return response


def _run_research(
    *, card, system, body, query, trigger, metadata, persona_name, policy=None,
    resolve_ms=0, origin="model",
):
    from ..services import persona_lines
    from ..services.citation_service import CitationService
    from ..services.research_service import (
        ResearchService, dodged, drop_unsupported, sources_used, unsupported_figures,
    )
    from ..services.message_processing_service import apply_word_substitutions
    from ..services.research_policy import is_consequential
    from ..services.tool_brain_service import ToolBrainService
    from ..services.tool_interceptor import ToolCallInterceptor
    from ..services.web_fetch_service import fetch_url
    from ..tools.registry import registry
    from ..tools.synthesis_prompts import build_synthesis_prompt

    key = card.get("key", "")
    search_tool = registry.get("web_search").executor
    with research_trace.turn(key, "research") as trace:
        trace["trigger"] = trigger
        trace["stages"] = {"resolve": resolve_ms}
        # Never the text: origin and length are enough to audit what left.
        trace["query"] = {"origin": origin, "words": len(query.split())}
        answer, refused, package = "", False, None
        try:
            package = ResearchService(
                lambda arguments: search_tool(arguments, card), fetch_url,
                budget_chars=get_settings().search.research_budget_chars,
            ).run(query)
            weak = is_consequential(query) and package.pages_read < MIN_PAGES_CONSEQUENTIAL
            trace["consequential_weak"] = weak
            if package.usable and not weak:
                evidence = package.render()
                question = query
                # The question comes last, or she answers what came before it. Earlier
                # turns stay out: a resolved query stands alone, and given them she
                # answered the previous question instead, which only sessions showed.
                preamble = []
                if policy and policy.constraint_reminder:
                    reminder = build_constraint_reminder(card.get("key"))
                    if reminder:
                        preamble.append(reminder)
                if preamble:
                    question = "\n".join(preamble) + f"\n\nAnswer this directly: {query}"
                brain = ToolBrainService(interceptor=ToolCallInterceptor())
                prompt = build_synthesis_prompt(system, True, research=True)
                sampling = get_persona_sampling_overrides(card)
                with research_trace.timed("synthesis"):
                    answer, refused = brain.synthesize(
                        system_prompt=prompt, question=question, evidence=evidence,
                        sampling_overrides=sampling,
                    )
                if policy and policy.check_answered and not refused \
                        and dodged(answer, evidence, query):
                    trace["dodged"] = 1
                    with research_trace.timed("retry"):
                        answer, refused = brain.synthesize(
                            system_prompt=prompt, evidence=evidence, sampling_overrides=sampling,
                            question=(f"{question}\n\nYou did not answer. Your first sentence "
                                      "must state the answer from the evidence."),
                        )
                    if dodged(answer, evidence, query):
                        trace["dodged"] = 2

                # A rule retry must keep the evidence. The general retry regenerates
                # from the chat alone, which would answer unsourced under a research
                # label, so this turn enforces here and tells the caller it did.
                # Bubble tags are her normal format, parsed later. Unstripped they read
                # as prompt scaffolding and force a needless second generation.
                violations = check_reply(_MSG_TAG.sub(" ", answer), body.message)
                if violations and get_settings().graph.enforce_rules and not refused:
                    trace["rule_retry"] = violations[0].rule
                    with research_trace.timed("retry"):
                        answer, refused = brain.synthesize(
                            system_prompt=prompt, evidence=evidence,
                            question=f"{question}\n\n{reinforcement_for(violations[0])}",
                            sampling_overrides=sampling,
                        )

                # Enforced, not just logged: one regeneration naming the figures,
                # then those sentences go. A reply that loses everything falls to
                # the honest line below.
                figures = unsupported_figures(answer, evidence, query)
                trace["unsupported_figures"] = len(figures)
                if figures and not refused:
                    with research_trace.timed("retry"):
                        answer, refused = brain.synthesize(
                            system_prompt=prompt, evidence=evidence,
                            question=(f"{question}\n\nDo not state these figures, because the "
                                      f"evidence does not contain them: {', '.join(figures)}"),
                            sampling_overrides=sampling,
                        )
                    figures = unsupported_figures(answer, evidence, query)
                    answer = drop_unsupported(answer, figures)
                    trace["unsupported_dropped"] = len(figures)
                    # This text is new since the rule check, and the caller will not
                    # check it, so a wall it breaks has to be caught here.
                    if get_settings().graph.enforce_rules \
                            and check_reply(_MSG_TAG.sub(" ", answer), body.message):
                        trace["status"] = "rule_after_figures"
                        answer = ""
        except Exception as e:  # noqa: BLE001 - legacy here would mean a second search
            logger.warning(f"[Research] failed ({e}); answering without evidence")
            trace["status"] = "error"
            # A draft that has not passed the checks below must not go out.
            answer = ""

        metadata.tools_used = ["web_search"]
        metadata.tool_decided_by = trigger
        if not answer or refused:
            weak = trace.get("consequential_weak")
            trace["status"] = trace["status"] or (
                "refused" if refused else "unverified" if weak else "empty")
            metadata.source_type = SourceType.LLM
            metadata.tools_used = []
            response = _build_llm_response(
                persona_lines.line(key, "research_unverified" if weak else "research_empty"),
                body.message, persona_name, metadata,
                word_substitutions=card.get("word_substitutions"),
            )
            response[_RULES_ENFORCED] = True
            return response
        trace["status"] = "answered"
        metadata.source_type = SourceType.TOOL_BRAIN
        answer = CitationService.strip_hallucinated_citations(answer)
        answer = re.sub(r"\[/?REF[^\]]*\]", "", answer).strip()
        # Sources on a reply that did not answer would make it look researched.
        used = set() if trace.get("dodged") == 2 else sources_used(answer, package.sources)
        cited = [r for r in package.results if getattr(r, "url", "") in used]
        # Substituted here, not in the builder, so a URL in the citations stays intact.
        answer = apply_word_substitutions(answer, card.get("word_substitutions"))
        cite = (CitationService.compact_citations if policy and policy.compact_sources
                else CitationService.auto_generate_citations)
        answer = _with_citations(answer, cite(cited))
        resp = _build_llm_response(answer, body.message, persona_name, metadata)
        resp["used_search"] = True
        resp[_RULES_ENFORCED] = True
        return resp


def _try_tool_brain(
    *, card, system: str, body: ChatBody, history, intent,
    metadata: ResponseMetadata, persona_name: str, deps,
    classifier_available: bool = True,
):
    """ADR-008 TB4/TB5: run the single-model native tool-brain loop within the
    WEB lane only, orchestrating the deterministic fallback.

    TB5 hardening (after the live test showed EEVA's full 14-tool surface caused
    wallet fixation + mis-selection + fabrication): the deterministic bge-m3
    router scopes the surface; the model decides only WITHIN it. This function
    offers only the persona's WEB tools — **wallet specs never enter the native
    surface**, which is the half of TB5 that is not negotiable.

    ``TOOL_BRAIN_UNGATED_WEB`` (default OFF) relaxes the *other* half. With it ON
    the loop also engages on ``NEEDS_NEITHER``, because the tool-firing eval
    showed the router silently blocking genuine web queries below its 0.66
    threshold — the model never saw a tool, so the miss was invisible. Ungating
    turns that into a visible model decision. ``NEEDS_WALLET`` still returns None
    immediately in BOTH modes.

    Returns a response dict on a final answer; **None** to fall through to the
    legacy branches. Never raises — any failure returns None so legacy backs it.
    """
    from ..services.tool_brain_service import (
        ToolBrainService, ST_ANSWERED, ST_SILENT, ST_DELEGATE_WALLET, ST_HITL,
        ST_RESEARCH,
    )
    from ..services.research_policy import policy_for, proposal
    from ..services.tool_interceptor import ToolCallInterceptor
    from ..services.citation_service import CitationService
    from ..tools.registry import registry
    from ..tools import registrations  # noqa: F401 - ensure specs registered
    from ..tools.capability_scope import check_scope
    from ..tools.capability_deflection import build_deflection

    # Wallet is NEVER model-decided — TB5's live failure was wallet fixation, and
    # a false positive there costs more than a missed search. Unconditional.
    if intent == QueryIntent.NEEDS_WALLET:
        return None

    # UNGATING REQUIRES A WORKING CLASSIFIER.
    #
    # `ungated_web` is a deliberate relaxation, and its justification is specific:
    # the router was measured silently blocking genuine web queries below its 0.66
    # threshold, so the model never saw a tool. Ungating converts an invisible
    # routing miss into a visible model choice.
    #
    # That argument assumes the router RAN. When embeddings are unreachable every
    # turn defaults to NEEDS_NEITHER, and with ungating on, each one still reached
    # this loop and was offered the persona's tools. For gwen — image_search and
    # video_search only — a weather question was then answered by firing
    # image_search, with a 🔍 Sources block because a tool had run. That is the
    # exact defect the out-of-surface guard was built to stop, arriving through
    # the guard's blind spot: `check_scope` reads NEEDS_NEITHER as "no tool
    # required, nothing missing", which is true of a DECISION and false of an
    # OUTAGE.
    #
    # So when the classifier could not run, fall back to the gated rule — the
    # long-standing default. NEEDS_NEITHER then offers no tools at all
    # (`tool_utils`: "QueryIntent.NEEDS_NEITHER → empty tools list"), the persona
    # answers conversationally, and nothing fabricates a citation.
    #
    # Deliberately NOT a deflection. Measured 2026-09-23: the embedding-free media
    # regex matches NONE of the six in-surface probe turns, so deflecting on an
    # unavailable classifier would refuse every roleplay turn for the duration of
    # the outage — and a guard that makes the companion unusable is a guard that
    # gets switched off.
    ungated = get_settings().tool_brain.ungated_web and classifier_available
    if intent != QueryIntent.NEEDS_WEB_SEARCH and not ungated:
        return None

    try:
        # Web toolset, plus `image` ONLY when generation is switched on
        # (respects a persona's granted subset, e.g. Gwen's image/video).
        # Wallet specs are never placed in the native surface.
        #
        # Gated on the flag rather than simply added to the set, so that with
        # IMAGE_GEN_ENABLED off this list is byte-for-byte what it was before
        # generation existed. This is the hottest path in the repo — every
        # persona's every turn runs it — and
        # `test_the_offered_surface_is_unchanged_when_generation_is_off`
        # asserts that identity rather than trusting the reading.
        offered_toolsets = {"web"}
        if get_settings().image_gen.enabled:
            offered_toolsets.add("image")
        web_specs = [
            s for s in registry.specs_for_persona(card)
            if s.toolset in offered_toolsets
        ]

        # Media forcing: a colloquial "find me a video / find me images" query
        # deterministically NARROWS the surface to the single matching media
        # tool. Native calling is unreliable at picking video_search among four
        # web tools (choice paralysis) but reliably calls the one tool it's
        # given — the regex already knows the type, so don't leave it to chance.
        from ..tools.intent_classifier import generation_intent, media_search_type

        # GENERATION NARROWING, checked BEFORE the media-search narrowing
        # because "draw me a picture of X" contains an art noun and would
        # otherwise be read as a request to FIND one.
        #
        # Identical mechanism and identical reason to the media rule below:
        # native calling is unreliable at picking one tool among several but
        # reliably calls the one tool it is given. Measured here before this
        # existed — on five natural drawing requests gwen fired 0/5 and eeva
        # 3/5, and on the misses both told the user the image was coming.
        #
        # Keyed on the MESSAGE, never the persona: any persona holding
        # `generate_image` gets this, and nothing here knows a persona name.
        wants_generation = False
        if generation_intent(body.message):
            gen_specs = [s for s in web_specs if s.name == "generate_image"]
            if gen_specs:  # only for a persona actually granted the tool
                web_specs = gen_specs
                wants_generation = True

        # ARM B — bypass the tool call entirely. generation_intent has
        # already decided; the only thing left for the model is filling the
        # arguments, and a grammar does that where a tool call does not.
        # Measured: arm A fires 0/5 for gwen at history depth >= 2 because
        # Ollama's grammar engine is wired to `format` and NOT to `tools=`.
        if wants_generation and get_settings().image_gen.direct_enqueue:
            from ..services.image_gen import direct

            outcome, text, decided_by = direct.queue_generation(
                session_id=getattr(body, "session_id", "") or "",
                persona_key=card.get("key", ""),
                message=body.message,
                system_prompt=system,
            )
            metadata.source_type = SourceType.LLM
            metadata.tools_used = ["generate_image"] if outcome == direct.QUEUED else []
            metadata.tool_decided_by = decided_by
            logger.info("[ToolBrain] direct enqueue -> %s (%s)", outcome, decided_by)
            return _build_llm_response(
                text, body.message, persona_name, metadata,
                word_substitutions=card.get("word_substitutions"),
            )

        forced = None if wants_generation else media_search_type(body.message)
        if forced:
            want = f"{forced}_search"
            narrowed = [s for s in web_specs if s.name == want]
            if narrowed:  # only if the persona actually has that media tool
                web_specs = narrowed

        # OUT-OF-SURFACE GATE — reconcile the classified intent against what this
        # persona was actually GRANTED, before any tool is offered.
        #
        # Measured 2026-09-23: gwen holds image_search + video_search only, so a
        # weather question fired image_search 3/3 and answered "103F" — invented,
        # and shipped with a 🔍 Sources block because a tool had run. A tool firing
        # is not evidence the answer is grounded when the tool answered a DIFFERENT
        # question than the one asked.
        #
        # Deflecting here rather than `return None` is deliberate: the legacy path
        # ignores persona tool allowlists entirely (tool_utils.get_tools_for_persona
        # calls toolsets_for_persona, never specs_for_persona), so falling through
        # would hand her the very web_search the registry withholds.
        tools = [s.definition() for s in web_specs]
        if not tools:
            return None  # persona has no web tools at all -> legacy handles it

        # ONE RESEARCH DECISION PER TURN, ahead of the scope guard because a persona's
        # research policy is what makes a web question in scope for it. Relying on the
        # router alone brings back the silent misses TOOL_BRAIN_UNGATED_WEB exists for;
        # relying on the model is what left all three live Eeva traces on legacy.
        research_tools = frozenset()
        policy = None if forced or wants_generation else policy_for(
            card, [s.name for s in web_specs])
        if policy:
            if "model" in policy.proposers:
                research_tools = _RESEARCH_TOOLS
            trigger = proposal(
                policy, intent == QueryIntent.NEEDS_WEB_SEARCH, body.message, history)
            if trigger:
                started = _start_research(
                    policy=policy, trigger=trigger, card=card, system=system, body=body,
                    history=history, metadata=metadata, persona_name=persona_name,
                )
                if started is not None:
                    return started

        # Narrowed to personas that HOLD a web surface but had part of it withheld.
        # A persona granted no web toolset at all is a different, pre-existing case
        # that legacy owns; claiming it here would change behaviour for personas
        # this defect never touched.
        scope = check_scope(intent, {s.name for s in web_specs}, media_type=forced)
        if scope:
            logger.info(
                "[out-of-surface] persona=%s intent=%s missing=%s — deflecting (%s)",
                card.get("key"), intent.value, sorted(scope.missing), scope.reason,
            )
            research_trace.note_deflection(card.get("key", ""))
            metadata.source_type = SourceType.LLM
            metadata.tools_used = []
            answer = build_deflection(
                card, body.message, missing=sorted(scope.missing))
            return _build_llm_response(
                answer, body.message, persona_name, metadata,
                word_substitutions=card.get("word_substitutions"),
            )


        # In ungated mode the router no longer vouches that this turn needs the
        # web, so the model needs to be told what warrants a lookup. Enumerated
        # triggers rather than "use tools when helpful" — Hermes Agent applies
        # the same explicit list, and vague guidance is what left the 24B
        # answering "who is the current chancellor" from stale weights.
        tb_system = system
        if ungated:
            tb_system = system + _SEARCH_TRIGGER_GUIDANCE

        hist = [{"role": t.role, "content": t.content} for t in history]

        svc = ToolBrainService(interceptor=ToolCallInterceptor())
        # The persona's declared samplers are resolved HERE, not inside the
        # service: get_persona_sampling_overrides reads the module-level settings
        # singleton frozen at import, so resolving it deeper would be invisible
        # to any caller that set the environment and cleared the cache.
        #
        # `prose_expected` is true on the ungated path, where ADR-008 TB6 makes
        # the model's own answer user-facing on ordinary chitchat and the tool
        # schema is a fallback rather than the point. When the router actually
        # asked for a web search the first call is a tool DECISION and keeps the
        # deliberate low temperature — persona voice has no business in tool JSON.
        # The executor contract is (arguments, persona_card) and carries no
        # session. Widening it would break the four search executors bound
        # with two parameters, so the session travels in a ContextVar. Safe
        # here specifically because the tool brain runs SYNCHRONOUSLY in this
        # request's own thread: the value set here is the value it reads, and
        # a concurrent turn in another thread has its own.
        from ..tools.image_executor import current_session_id
        _session_token = current_session_id.set(getattr(body, "session_id", "") or "")
        try:
            with research_trace.turn(card.get("key", ""), "tool_brain") as trace:
                result = svc.run(persona_card=card, system_prompt=tb_system,
                                 user_message=body.message, history=hist, tools=tools,
                                 sampling_overrides=get_persona_sampling_overrides(card),
                                 # A narrowed generation turn decides at the
                                 # DECISION temperature, not the persona's prose
                                 # temperature. Measured 6 runs per arm with one
                                 # tool offered: eeva 3/6 -> 6/6. It is null for
                                 # gwen (3/6 both ways), so this is not the whole
                                 # answer — but it is free here. The usual
                                 # objection, that prose_expected=False costs a
                                 # second generation (~16 tok/s, TB6), does not
                                 # bind on a turn whose user is about to wait
                                 # five and a half minutes anyway.
                                 prose_expected=(
                                     False if wants_generation
                                     else intent != QueryIntent.NEEDS_WEB_SEARCH
                                 ), research_tools=research_tools)
                trace["status"] = result.status
                trace["tools"] = [t.get("tool", "?") for t in result.tool_trace]
        finally:
            # Reset rather than leave it set: this thread is returned to the
            # anyio pool and will serve a different session's turn next. A
            # leaked session id would make a later generate_image enqueue a job
            # against the WRONG conversation, and it would look correct.
            current_session_id.reset(_session_token)

        if result.status == ST_RESEARCH:
            return _research_turn(
                card=card, system=system, body=body, query=result.research_query,
                trigger="model", metadata=metadata, persona_name=persona_name,
                policy=policy,
            )

        if result.status in (ST_HITL, ST_DELEGATE_WALLET) and not may_enter_wallet_flow(card):
            # The model named a wallet tool on a persona that has no wallet. That
            # is the model's text, not a grant: this lane has nothing to say, and
            # the turn falls through to the ordinary one. This call site was the
            # one of three into the wallet handler that had no gate at all.
            logger.warning(
                "[ToolBrain] %s: wallet hand-off (%s) refused, persona has no wallet grant",
                card.get("key"), result.status)
            return None

        if result.status in (ST_HITL, ST_DELEGATE_WALLET) and may_enter_wallet_flow(card):
            # Wallet stays entirely on the existing propose->confirm / read flow.
            handler = QueryHandlerService(brave_client=deps.get("brave_client"))
            return handler.handle_wallet_query(
                message=body.message, system_prompt=system,
                user_compiled="\n\n".join(f"{t.role}: {t.content}" for t in history)
                + f"\n\nUser: {body.message}",
                wallet_tools=tools, metadata=metadata, persona_name=persona_name,
                persona_card=card, session_id=body.session_id, user_id="default_user",
            )

        # TB5.2: on web-intent, ONLY return an answer that was actually grounded
        # in a search. If the model answered WITHOUT searching (used_search=False)
        # — the live-test fabrication case ("switzerland today" from training
        # data) — fall through to the legacy force-search, which WILL search.
        # This closes the groundedness hole: every web-intent answer is either
        # tool-grounded here or force-searched by legacy; none comes from memory.
        # A synthesis that refused despite a successful search (survived the
        # ToolBrain prefill retry) must NEVER get citations stapled on — that
        # produces the incoherent "I cannot search for images 🔍 Sources: ..."
        # artifact. Fall through to the legacy honest floor instead.
        if getattr(result, "refused", False):
            logger.info(
                "[ToolBrain] status=answered but synthesis refused post-retry "
                "-> falling through to legacy (no citations stapled)"
            )
            return None

        # A SIDE-EFFECT tool answered. This branch exists because the search
        # gate below cannot serve one: `used_search` is set only for the web
        # toolset, so a turn that queued an image generation would satisfy
        # none of its conditions, `_try_tool_brain` would return None, and the
        # LEGACY path would regenerate the turn from scratch. The job would be
        # queued, the reply that mentioned it discarded, and the user would get
        # an unrelated answer plus a picture arriving five minutes later with
        # no explanation. Two generations for one turn, and the visible half
        # is the wrong one.
        #
        # No citations are appended: nothing was searched, and stapling a
        # Sources block onto "I've started drawing that" is the exact
        # tool-fired-therefore-grounded confusion measured on this path before.
        side_effect_tools = [
            t["tool"] for t in result.tool_trace
            if t.get("allowed") and t.get("tool") in _SIDE_EFFECT_TOOLS
        ]

        # THE FALSE PROMISE. She was asked for a picture, the surface was
        # narrowed to the one tool, and she still did not call it — but she
        # says "your image is on the way" anyway. Measured: on the misses she
        # promised 1 in 5 times, and a promise with no job behind it is worse
        # than a refusal, because nothing ever arrives and nothing ever errors.
        #
        # The condition is PREVENTED rather than the lie detected: no attempt
        # is made to read her prose for a promise. If a generation was asked
        # for and no job exists, her answer does not stand.
        if wants_generation and not side_effect_tools:
            logger.warning(
                "[ToolBrain] generation intent matched but generate_image did "
                "not fire — replacing the reply so it cannot claim otherwise"
            )
            metadata.source_type = SourceType.LLM
            metadata.tools_used = []
            from ..services import persona_lines

            return _build_llm_response(
                persona_lines.line(card.get("key", ""), "image_not_started"),
                body.message, persona_name, metadata,
                word_substitutions=card.get("word_substitutions"),
            )
        if result.status == ST_ANSWERED and result.answer and side_effect_tools \
                and not result.used_search:
            metadata.source_type = SourceType.TOOL_ACTION
            metadata.tools_used = side_effect_tools
            # The regex narrowed the surface to one tool; the model still
            # chose to call it. Record both so "a tool ran" is never read as
            # "the model decided this unaided".
            metadata.tool_decided_by = (
                "generation_intent+model" if wants_generation else "model"
            )
            logger.info("[ToolBrain] side-effect tools ran: %s", side_effect_tools)
            return _build_llm_response(
                result.answer, body.message, persona_name, metadata,
                word_substitutions=card.get("word_substitutions"),
            )

        if result.status == ST_ANSWERED and result.answer and result.used_search \
                and result.search_results:
            metadata.source_type = SourceType.TOOL_BRAIN
            # Report the tools that actually executed, from the trace — this was
            # hardcoded to ["web_search"], which made image_search/video_search
            # indistinguishable from a generic search in telemetry and in the
            # tool-firing eval. Falls back to the old constant if the trace is
            # somehow empty, so the field is never blank on an answered turn.
            executed = [
                t["tool"] for t in result.tool_trace
                if t.get("allowed") and t.get("tool")
            ]
            metadata.tools_used = executed or ["web_search"]
            metadata.tool_decided_by = "media_search_type+model" if forced else "model"
            answer = CitationService.strip_hallucinated_citations(result.answer)
            # Strip the model's own inline [REF]n[/REF] citation markers (it
            # sometimes invents that format; the verified 🔍 Sources block below
            # is the real citation) — TB5.3 live-test cleanup.
            import re as _re
            answer = _re.sub(r"\[/?REF[^\]]*\]", "", answer).strip()
            # Substituted here, not in the builder, so a URL in the citations stays intact.
            answer = apply_word_substitutions(answer, card.get("word_substitutions"))
            answer = _with_citations(
                answer, CitationService.auto_generate_citations(result.search_results))
            resp = _build_llm_response(answer, body.message, persona_name, metadata)
            resp["used_search"] = True  # telemetry: the tool brain did search
            return resp

        # Ungated NEEDS_NEITHER + the model chose not to search: it already wrote
        # a normal in-voice reply, so USE it. Returning None here would send the
        # turn to the legacy no-tools branch, which regenerates from scratch —
        # a second full generation on every chitchat turn, and generation is the
        # bottleneck (~16 tok/s, OLLAMA_NUM_PARALLEL=1). Exactly one generation
        # per turn either way. The ADR-007 groundedness gate still runs, so an
        # ungrounded factual claim is caught here just as on the legacy path.
        if ungated and intent != QueryIntent.NEEDS_WEB_SEARCH \
                and result.status == ST_SILENT and result.answer:
            logger.info("[ToolBrain] ungated no-tool turn -> using native answer")
            answer = _apply_groundedness_gate(card, body.message, result.answer, metadata,
                                               getattr(body, 'extra_system_context', None))
            return _build_llm_response(
                answer, body.message, persona_name, metadata,
                word_substitutions=card.get("word_substitutions"),
            )

        # Silent, answered-without-searching, or loop error -> deterministic
        # floor (legacy force-search on this web-intent turn).
        logger.info(
            f"[ToolBrain] status={result.status} used_search={result.used_search} "
            f"-> falling through to legacy force-search"
        )
        return None
    except Exception as e:  # noqa: BLE001 - never break chat; legacy backs it up
        logger.warning(f"[ToolBrain] integration error ({e}); falling through to legacy")
        return None


@router.post("/persona/chat")
def chat(body: ChatBody):
    """Chat with a persona, with autonomous tool support (web search, Solana wallet) for MCP-capable personas."""

    # The ResourceBusyError raised while a generation holds the machine is
    # handled APP-WIDE (see server.py), not here. It was caught here first,
    # which fixed /chat and left the endpoint the Telegram gateway actually
    # uses — POST /sessions/{id}/chat — still answering "Something went wrong
    # on my end". Fixing one call site of a condition that has six is this
    # repo's own recorded failure, and I repeated it.
    return _no_recovery_phrase_for_a_persona_without_a_wallet(body, _chat_inner(body))


def _no_recovery_phrase_for_a_persona_without_a_wallet(body: ChatBody, response):
    """Last line: a recovery phrase never leaves through a persona that has no wallet.

    Every entry into the wallet flow is gated, so this should never find
    anything. It exists because "every entry is gated" was believed once before
    and one entry was not; what was lost that time was a recovery phrase, in a
    reply. Runs on the one function every chat path returns through (stateless,
    session, regenerate, continue, narrate), and before the reply is stored.
    """
    try:
        card = get_persona_card(body.persona)
    except Exception:  # noqa: BLE001 - an unresolvable persona has no wallet
        card = None
    if may_enter_wallet_flow(card):
        return response
    cleaned, found = redact_recovery_phrases_in(response)
    if found:
        logger.error(
            "[Chat] REDACTED %d recovery phrase(s) from a reply by '%s', which has no wallet "
            "grant. A wallet path ran for the wrong persona.", found,
            (card or {}).get("key") if isinstance(card, dict) else body.persona)
    return cleaned


def busy_drawing_body(persona_key: str = "") -> dict:
    """What she says while a picture is rendering.

    Plain, in-character, and honest about the cause. No parse_mode, no error
    code, and deliberately no mention of a model being unloaded — that is an
    implementation detail the person on the other end did not ask about.
    """
    from ..services import persona_lines

    metadata = ResponseMetadata(source_type=SourceType.LLM, tools_used=[])
    # ⚠️ The companion model is UNLOADED right now, so this cannot be
    # generated here — `persona_lines.line` would fail and fall back. The
    # worker warms `image_busy` BEFORE it evicts, which is the only moment
    # this line can be in voice at all.
    return {
        "answer": persona_lines.line(persona_key, "image_busy"),
        "message_flow": "single",
        "message_count": 1,
        "used_search": False,
        "metadata": metadata.model_dump(),
        "rewritten": False,
    }


def _chat_inner(body: ChatBody):
    deps = _get_dependencies()

    card = get_persona_card(body.persona)
    if not card:
        raise HTTPException(status_code=400, detail="Unknown persona.")

    persona_key = card.get("key")
    persona_rarity = card.get("rarity", "common").lower()
    mcp_access = card.get("mcp_access", None)
    # Voice exemplars are a recency re-anchor for a persona with no history to
    # anchor on. Once real turns exist they are fixed text repeated forever in
    # the same format as live dialogue — which is what few-shot copying feeds
    # on. Flag-gated; when off this is unconditionally True, i.e. today.
    _agent_cfg = get_settings().agent
    _include_examples = not (
        _agent_cfg.unpin_on_depth and len(body.history or []) >= _agent_cfg.unpin_depth_turns
    )
    system = build_system_prompt(body.persona, include_examples=_include_examples)

    # ADR-014: the persona's standing rules, read from the graph.
    #
    # DELIBERATELY HERE AND NOT INSIDE build_system_prompt, which is lru_cached on
    # (selector, include_examples) — graph rules are not a pure function of that
    # key, so a supersession would leave up to 64 cached prompts serving withdrawn
    # rules. Rendered per-request, a rule change lands on the very next turn.
    #
    # The list is read ONCE and used TWICE: in full as an untrimmable <rules>
    # section, and the top two hard walls echoed in the per-turn reminder below,
    # which sits immediately before the user's message. Two placements of the SAME
    # instruction, never two conflicting ones — this repo already measured that
    # adding a second, CONFLICTING style instruction "moved the needle barely at
    # all", so consistency between the two positions is the point.
    #
    # Returns [] when GRAPH_ENABLED is false or the graph is unreachable, and both
    # renderers return "" for an empty list — so the graph being down costs rules,
    # never the turn.
    graph_rules: list = []
    try:
        _graph_cfg = get_settings().graph
        if _graph_cfg.enabled:
            _driver = startup.get_neo4j_driver()
            if _driver is not None:
                from ..repositories.neo4j_rule_repository import Neo4jRuleRepository
                graph_rules = Neo4jRuleRepository(
                    _driver, _graph_cfg.database, ensure_schema=False
                ).standing_rules(body.persona, limit=_graph_cfg.rule_read_limit)
    except Exception as e:
        # Never fatal. A persona turn must not fail because a projection is down.
        logger.warning("[Graph] rule read skipped for %s (non-fatal): %s", body.persona, e)

    _rules_block = build_graph_rules_block(body.persona, graph_rules)
    if _rules_block:
        system = f"{system}\n\n{_rules_block}"

    # Inject wallet ground-truth state for wallet-capable personas (anti-hallucination).
    # This must happen HERE (not in handle_session_chat) because this function
    # rebuilds the system prompt — any injection upstream gets discarded.
    if may_enter_wallet_flow(card):
        wallet_state = QueryHandlerService._build_wallet_state_context("default_user")
        if wallet_state:
            system = f"{system}\n{wallet_state}"
            logger.debug(f"[WalletState] Injected ground-truth wallet state ({len(wallet_state)} chars)")

    # ADR-006 M0: inject the assembled session context (user profile, emotional
    # state, lore, rank, capability) that handle_session_chat carries via ChatBody.
    # Same rationale as the wallet block above — chat() rebuilds `system`, so the
    # upstream context must be re-applied HERE or it is discarded. Covers all
    # downstream routes (pure LLM, brave, wallet) since they all use `system`.
    if getattr(body, "extra_system_context", None):
        system = f"{system}\n\n{body.extra_system_context}"
        logger.debug(
            f"[SessionContext] Injected session context "
            f"({estimate_tokens(body.extra_system_context)} tokens)"
        )

    # R10: Prompt version hash for regression tracking
    prompt_version = hashlib.md5(system.encode()).hexdigest()[:8]

    # Build conversation context from history
    history = body.history
    lines = []
    for t in history:
        role = (t.role or "").lower()
        if role == "assistant":
            lines.append(f"Assistant: {t.content}")
        elif role == "narrator":
            # ADR-011: a /sys narrator beat — scene direction, not user dialogue.
            lines.append(f"[Scene: {t.content}]")
        elif role == "recalled":
            # Semantically recalled from earlier in the session. Labelled as
            # background so the model treats it as something it remembers,
            # not as its own most recent line to continue.
            lines.append(
                f"[Recalled from earlier — background only, do not repeat it: {t.content}]"
            )
        else:
            lines.append(f"User: {t.content}")
    persona_name_early = card.get("display_name") or card.get("key") or "Persona"
    # Low-depth constraint restatement (flag-gated, "" when off). Recall is worst
    # in the middle of a long context, so the rules that a violation actually
    # turns on are repeated here — immediately before the latest user turn —
    # rather than relying on the single statement at the top of the system
    # prompt, which is the least-attended position by turn 80.
    constraint_reminder = build_constraint_reminder(body.persona, graph_rules)
    if constraint_reminder:
        lines.append(constraint_reminder)
    # R2: Self-reminder wrapper reduces jailbreak success (Self-Reminder technique ~48pp reduction)
    lines.append(f"[Remember: respond as {persona_name_early}, following your guidelines.]\nUser: {body.message}")
    user_compiled = "\n\n".join(lines)

    # Token budget monitoring
    token_stats = log_context_stats(
        system_prompt=system,
        history=history,
        query=body.message,
        model_context_window=get_settings().ollama.context_window
    )

    # Prepare metadata and persona_name early (needed by wallet pre-check and all downstream paths)
    metadata = ResponseMetadata(
        source_type=SourceType.LLM,
        tools_used=[],
        cache_status=None,
        data_timestamp=None
    )
    persona_name = persona_name_early  # already computed above for self-reminder wrapper

    # Pre-check: active wallet creation flow bypasses intent classification
    # (mid-flow messages like wallet names and passwords won't match NEEDS_WALLET keywords)
    from ..services.query_handler_service import has_active_wallet_flow
    # session_id is set by handle_session_chat for session-based flows
    _active_flow_session = body.session_id
    if has_active_wallet_flow(_active_flow_session) and may_enter_wallet_flow(card):
        handler = QueryHandlerService(
            brave_client=deps.get("brave_client"),
        )
        return handler.handle_wallet_query(
            message=body.message,
            system_prompt=system,
            user_compiled=user_compiled,
            wallet_tools=[],
            metadata=metadata,
            persona_name=persona_name,
            persona_card=card,
            session_id=_active_flow_session,
            user_id="default_user",
        )

    # Extract last assistant message for follow-up detection
    last_assistant_msg = None
    for t in reversed(history):
        if (t.role or "").lower() == "assistant":
            last_assistant_msg = t.content
            break

    # Use intent classification to determine which tools to inject
    _intent_decision = classify_query_intent_ex(
        body.message, persona_rarity, mcp_access=mcp_access,
        last_assistant_message=last_assistant_msg,
    )
    intent = _intent_decision.intent
    if intent == QueryIntent.NEEDS_WALLET and not may_enter_wallet_flow(card):
        # The classifier is gated on the same grant, so this cannot happen today.
        # It is here so that a classifier change cannot make it happen quietly.
        logger.error("[Intent] wallet intent for %s, which has no wallet grant; "
                     "treated as ordinary chat", persona_key)
        intent = QueryIntent.NEEDS_NEITHER
    # R10: Log prompt version hash for regression correlation
    logger.info(
        f"[Chat] Request received: persona={persona_key}, prompt_v={prompt_version}, "
        f"mcp_access={mcp_access}, query_preview='{body.message[:60]}...'"
    )
    logger.info(f"[Intent] Classification result: {intent.value}")

    # Get tools based on intent (reuse the intent already classified above —
    # avoids a redundant second embedding round-trip under semantic routing).
    # `persona_card=card` is what makes the card's `tools` allowlist reachable —
    # without it the callee rebuilds a card from scalars that has no `tools` key.
    tools = get_tools_for_query(body.message, persona_key, persona_rarity, mcp_access=mcp_access, precomputed_intent=intent, persona_card=card)
    tool_names = [t["function"]["name"] for t in tools] if tools else []
    logger.info(f"[Tools] Injecting {len(tools)} tool(s): {tool_names}")

    # ADR-008 (TB4): single-model native tool-brain loop. Flag-gated (default
    # OFF = byte-identical legacy). Runs the model-decided tool loop over the
    # persona's FULL registry toolset; returns None (falls through to the legacy
    # deterministic branches below) whenever native calling was silent on a
    # tool-needing query — so legacy is always the reliability floor.
    if get_settings().tool_brain.enabled:
        tb_response = _try_tool_brain(
            card=card, system=system, body=body, history=history, intent=intent,
            metadata=metadata, persona_name=persona_name, deps=deps,
            classifier_available=_intent_decision.classifier_available,
        )
        if tb_response is not None:
            # ENFORCEMENT ON THE PATH PRODUCTION ACTUALLY USES.
            #
            # Measured on a real 102-message Telegram session: all five breaching turns
            # returned from inside _try_tool_brain, which is the DEFAULT for every gwen
            # chitchat turn (TOOL_BRAIN_ENABLED + TOOL_BRAIN_UNGATED_WEB). The single
            # existing call to _regenerate_once_on_violation sits in the legacy no-tools
            # branch below, which ungated tool-brain exists precisely to avoid. The live
            # log is unambiguous: 68 "ungated no-tool turn", 5 wall detections, ZERO
            # "violated". So GRAPH_ENFORCE_RULES=true was a no-op on her real traffic --
            # the flag was never the blocker, the call-site coverage was.
            #
            # Wrapped at the CALL SITE rather than inside _try_tool_brain because
            # `user_compiled` and `system` are in scope here and the tool brain builds its
            # own prompt; reaching into it would duplicate the assembly.
            if tb_response.pop(_RULES_ENFORCED, False):
                return tb_response
            return _enforce_on_response(
                tb_response, card=card, system=system, user_compiled=user_compiled,
                user_message=body.message, persona_name=persona_name,
                metadata=metadata, log_context=f"[Rules] {persona_key} tool-brain:")

    # Route wallet intent before MongoDB/Brave checks
    if intent == QueryIntent.NEEDS_WALLET and may_enter_wallet_flow(card):
        handler = QueryHandlerService(
            brave_client=deps.get("brave_client"),
        )
        user_id = "default_user"
        return handler.handle_wallet_query(
            message=body.message,
            system_prompt=system,
            user_compiled=user_compiled,
            wallet_tools=tools,
            metadata=metadata,
            persona_name=persona_name,
            persona_card=card,
            session_id=body.session_id,
            user_id=user_id,
        )

    if not tools:
        # No tools needed - regular LLM completion
        logger.info(
            "No tools needed, using regular completion "
            f"(persona={persona_key} intent={intent.value})")
        answer = _complete_or_503(card, system, user_compiled, log_context=f"[Chat] {persona_key} no-tools:")
        answer = _apply_groundedness_gate(card, body.message, answer, metadata,
                                          getattr(body, 'extra_system_context', None))
        # Covers /sessions/{id}/chat, /regenerate, /continue and /narrate too: all four
        # funnel through handle_session_chat -> this function, and none generates its own.
        answer, _still = _regenerate_once_on_violation(
            card, system, user_compiled, body.message, answer, metadata,
            log_context=f"[Rules] {persona_key}:")
        return _build_llm_response(answer, body.message, persona_name, metadata, word_substitutions=card.get("word_substitutions"))

    brave_tools = [t for t in tools if t.get("function", {}).get("name", "") == "brave_web_search"]

    # Create query handler service
    query_handler = QueryHandlerService(
        brave_client=deps["brave_client"],
    )

    if brave_tools:
        # Brave search query (legacy path)
        with research_trace.turn(persona_key, "legacy"):
            return query_handler.handle_brave_query(
                system_prompt=system,
                user_compiled=user_compiled,
                tools=tools,
                metadata=metadata,
                persona_name=persona_name,
                persona_card=card
            )

    else:
        # Fallback to regular completion (tools were offered but none were
        # brave_web_search — still no tool actually executes this turn, so the
        # same groundedness gap applies as the no-tools branch above).
        # Unreachable as of 2026-09-24 and logged anyway: it was silent, so if a
        # future change to the offer starts routing turns here they would vanish
        # from the logs rather than show up as a regression.
        logger.info(
            f"[Chat] fallback completion — {len(tools)} tool(s) offered, none executable "
            f"(persona={persona_key} intent={intent.value} "
            f"tools={[t.get('function', {}).get('name') for t in tools]})")
        answer = _complete_or_503(card, system, user_compiled, log_context=f"[Chat] {persona_key} fallback:")
        answer = _apply_groundedness_gate(card, body.message, answer, metadata,
                                          getattr(body, 'extra_system_context', None))
        return _build_llm_response(answer, body.message, persona_name, metadata, word_substitutions=card.get("word_substitutions"))


@router.post("/sessions/{session_id}/chat")
def chat_with_session(session_id: str, body: ChatBody):
    """
    Chat with persona using database-backed conversation history.

    Delegates to handle_session_chat service for all session logic.
    """
    deps = _get_dependencies()

    # Import add_message from sessions route for dependency injection
    from .sessions import add_message

    return handle_session_chat(
        session_id=session_id,
        message=body.message,
        deps=deps,
        chat_function=chat,
        add_message_function=add_message
    )


@router.post("/sessions/{session_id}/regenerate")
def regenerate_with_session(session_id: str):
    """Reroll the last assistant reply (ADR-011 /regen).

    Deletes the previous reply and re-generates for the same user turn via the
    standard pipeline (same finalize path as ``/chat``).
    """
    deps = _get_dependencies()
    from .sessions import add_message
    from ..services.conversation_control_service import regenerate_last_reply

    return regenerate_last_reply(session_id, deps, chat, add_message)


@router.post("/sessions/{session_id}/continue")
def continue_with_session(session_id: str):
    """Extend the last assistant reply (ADR-011 /continue).

    Appends a continuation as a new assistant turn; the driving instruction is
    synthetic and never stored.
    """
    deps = _get_dependencies()
    from .sessions import add_message
    from ..services.conversation_control_service import continue_last_reply

    return continue_last_reply(session_id, deps, chat, add_message)


@router.post("/sessions/{session_id}/narrate")
def narrate_with_session(session_id: str, body: NarrateBody):
    """Inject a narrator/scene beat and return the persona's in-world reaction (ADR-011 /sys)."""
    deps = _get_dependencies()
    from .sessions import add_message
    from ..services.conversation_control_service import narrate

    return narrate(session_id, body.text, deps, chat, add_message)


@router.post("/sessions/{session_id}/impersonate")
def impersonate_with_session(session_id: str, body: ImpersonateBody):
    """Draft the user's next line (ADR-011 /impersonate). Returns {"draft": ...}; not stored."""
    deps = _get_dependencies()
    from ..services.conversation_control_service import impersonate

    return impersonate(session_id, deps, body.hint)


@router.post("/persona/greet")
def greet(body: GreetBody):
    """Generate a greeting from a persona."""
    card = get_persona_card(body.persona)
    if not card:
        raise HTTPException(status_code=400, detail="Unknown persona.")

    system = build_system_prompt(body.persona)
    user_prompt = build_greeting_user_prompt(body.persona)

    answer = _complete_or_503(card, system, user_prompt, log_context=f"[Greet] {body.persona}:")

    # Post-process to enforce first-person
    persona_name = card.get("display_name") or card.get("key") or "Persona"
    answer, was_rewritten = post_process_first_person(answer, persona_name)

    # PHASE 2: Force-split into multi-message if LLM didn't use <msg> tags (for greetings)
    answer = force_multi_message_split(answer, "greeting")

    # PHASE 2: Parse multi-message response (same as chat endpoint)
    # This removes <msg> tags and returns clean messages
    messages, flow_type = parse_multi_message_response(answer)

    return {
        "answer": messages if flow_type == 'multi' else messages[0],
        "message_flow": flow_type,
        "message_count": len(messages),
        "rewritten": was_rewritten
    }
