# agent/llm_bridge.py
#
# Unified LLM transport layer for SIDERIUS.
#
# This module provides two layers of functionality:
#
# 1. GENERIC TRANSPORT (provider-agnostic, used by all nodes):
#    - generate(system_prompt, user_prompt) -> dict   (JSON mode)
#    - generate_text(system_prompt, user_prompt) -> str (plain text)
#    - tool_call(system_prompt, user_prompt, tools) -> ToolCallResult
#    - list_models() -> list of model IDs
#    Legacy providers (OpenAI, Gemini, any OpenAI-compatible endpoint) are
#    accessed through a single openai.OpenAI client routed via base_url.
#    Nodes call these methods directly with their own prompts.
#
# 2. DOMAIN-SPECIFIC WRAPPERS (only used by the tuning agent):
#    - plan()    -> assembles a prompt from memory_history + expert_advice +
#                   config_manual using generators from agent.prompts, then
#                   calls generate().
#    - reflect() -> assembles a prompt from experiment results using generators
#                   from agent.prompts, then calls generate().
#    These are specific to ml_hyperparameter_tune_agent. The other 4 nodes
#    (interpretation, proposal, implementor, validator) bypass plan()/reflect()
#    entirely and call generate()/generate_text() with their own prompts.
#
# NOTE: plan() and reflect() are candidates for moving into the tuning agent
# itself, which would make LLMBridge a pure transport layer. See Open Question
# 1 in docs/refactor_llm_bridge.md.

import json
import os
import sys
import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import Any, ClassVar, cast

from openai import APIError, OpenAI
from pydantic import ValidationError

# Bound to the historical name: callers and tests patch ``llm_bridge.load_dotenv``.
from agent.credential_environment import load_compatibility_dotenv as load_dotenv
from agent.credential_environment import warn_if_blank_credential
from agent.llm_settings import (
    DEFAULT_LLM_PROVIDER,
    provider_configuration,
    resolve_main_transport,
    resolve_reflect_transport,
)
from agent.llm_settings import (
    DEFAULT_REQUEST_TIMEOUT_SECONDS as DEFAULT_REQUEST_TIMEOUT_SECONDS,
)
from agent.llm_settings import (
    DEFAULT_TIMEOUT_RETRIES as DEFAULT_TIMEOUT_RETRIES,
)
from agent.llm_settings import (
    KNOWN_PROVIDERS as _KNOWN_PROVIDERS,
)
from agent.llm_settings import (
    ProviderConfig as _ProviderConfig,
)
from agent.llm_transport.background import BackgroundTicket, admit_window, finish_background
from agent.llm_transport.client import PydanticClient
from agent.llm_transport.contracts import (
    Completion,
    PydanticTransportConfig,
    take_measured_failure,
    validate_completion,
)
from agent.llm_transport.selection import optional_client, validate_output_limit
from agent.llm_transport.tool_admission import admit_tool_response
from agent.planner_strategy import resolve_planner_strategy
from agent.prompt_templates.constraints import append_constraint_disclosure
from agent.prompt_templates.tuner.rendering import (
    EFFICIENCY_BAND_PCT,
    LEGACY_PER_FILE_COMPARISON_BLOCK,
    TunerTaskRender,
    render_full_scope_segments_token,
    render_metric_direction_words,
    render_metric_identity_line,
)
from agent.prompts import (
    REFLECTOR_PROMPT,
    get_reflector_user_prompt,
    render_collapse_advice,
)
from agent.schemas.constraint_disclosure import ConstraintContext
from agent.schemas.llm_retry import RetryPolicy
from agent.schemas.planner_timing import (
    PlannerTimingContext,
    RoleTimingContext,
    ValidationPortionClamp,
)
from agent.schemas.telemetry import (
    LLMBridgeContextError,
    TokenCounts,
    TokenUsageChars,
    TokenUsageRow,
)
from agent.stub_model import (
    StubProposalSemantics,
    bound_stub_contract,
    stub_model_code,
    stub_proposal_semantics,
)
from agent.token_unit import token_unit_fields
from core.execution_deadline import (
    ExecutionDeadlineExceeded,
    deadline_sleep,
    remaining_seconds,
)
from core.planner_strategy_identity import PlannerStrategyIdentity
from execute_tools.evaluation_metric import MetricSpec

# Fallback markdown injected at the {SCORE_COMPARISON_TABLE} token when no
# per-file table is available. Italicised Markdown so the LLM reads them as
# meta-notes, not table rows. See docs/aggregated_score_table_awareness.md §9.
_PLANNER_SCORE_TABLE_FALLBACK = (
    "_(No prior round yet — this is round 1. A comparison table will appear "
    "once your first experiment completes.)_"
)
_REFLECTOR_SCORE_TABLE_FALLBACK = (
    "_(This experiment produced no score_table — either the scorer failed or "
    "file_vector/denoising_score was missing.)_"
)


# ---------------------------------------------------------------------------
# Tool-call result — flattens the OpenAI SDK's nested response structure
# so callers remain SDK-agnostic.
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class ToolCallResult:
    """
    Structured result from an LLM tool-call request.

    Attributes:
        name:      The tool (skill) name the LLM chose to invoke.
        arguments: Parsed dict of the arguments the LLM provided.
                   Ready to pass to ``input_schema.model_validate(arguments)``.
        call_id:   The tool_call ID from the API (needed if you want to send
                   a tool-result message back in a multi-turn conversation).
    """

    name: str
    arguments: dict[str, Any]
    call_id: str


# ---------------------------------------------------------------------------
# Known providers — convenience defaults, not a restriction.
# Any OpenAI-compatible endpoint can be used via base_url/api_key overrides.
# ---------------------------------------------------------------------------


#: The variable the OpenAI SDK falls back to when ``api_key=None`` reaches it
#: (``openai/_client.py``). Named here because F-SCANI-1's refusal is keyed on
#: it: a provider whose own key env IS this one cannot be handed a foreign
#: credential by that fallback.
_SDK_FALLBACK_KEY_ENV = "OPENAI_API_KEY"

#: The LLM PROVIDER TRANSPORT failure surface, declared ONCE, here, by the
#: module that owns the transport (F-SCANF-2).
#:
#: Every provider this bridge speaks to is reached through the same
#: OpenAI-compatible client — ``_KNOWN_PROVIDERS`` below maps each to a
#: ``base_url``, and ``_call_with_retry`` is the single boundary all of them
#: cross. ``openai.APIError`` is the single root of everything that boundary
#: can raise: connection failures, timeouts and HTTP-status failures alike.
#: ``_call_with_retry`` re-raises the SDK exception UNWRAPPED once its bounded
#: budget is exhausted (and immediately for a non-retryable status), and
#: neither ``plan`` nor ``reflect`` catches it, so this is exactly what a
#: consumer sees.
#:
#: Exported as TYPES rather than as a list of names so an ``isinstance`` check
#: covers every present and future subclass, and so no consumer has to
#: re-derive the provider surface from a string match on a class name.
LLM_PROVIDER_TRANSPORT_ERRORS: tuple[type[BaseException], ...] = (APIError,)


def _provider_credential_or_refuse(provider: str, known: _ProviderConfig) -> str | None:
    """This provider's credential from its declared env var, or a REFUSAL.

    **F-SCANI-1 — a SECURITY refusal, not a convenience check, and the ONE
    place the rule is written.** Every client this module builds resolves its
    key here: the main client and the cross-provider reflect client are the
    same hazard, so they must not be able to disagree about it.

    Leaving ``api_key=None`` does not fail; it hands the SDK a ``None``, and
    the SDK falls back to ``OPENAI_API_KEY`` (``openai/_client.py``).
    Combined with this provider's ``base_url``, the OPENAI key is then
    transmitted as a Bearer header TO THE OTHER PROVIDER'S ENDPOINT, and the
    only symptom is an opaque 401 — raised AFTER the credential has left the
    machine.

    Reachable by OMISSION rather than by misconfiguration: the provider
    defaults to gemini in several launch paths, so a user with only
    ``OPENAI_API_KEY`` set and no explicit provider reaches this with nothing
    wrong in their command. ``--reflect_provider gemini`` with ``GEMINI_API_KEY``
    unset is the same command, one argument over.

    NARROWED to the providers that can actually leak. The SDK's fallback is to
    ``OPENAI_API_KEY``, so the cross-provider hazard exists exactly when this
    provider's key env is NOT that variable: then an unset key silently
    substitutes a DIFFERENT provider's credential and sends it to this
    provider's endpoint. For ``provider="openai"`` the fallback variable IS
    this provider's own key env, so nothing foreign can be transmitted, and
    the SDK already raises its own ``OpenAIError``. Refusing here too would
    duplicate that with a message this code cannot honestly make — "this
    provider's endpoint would receive that credential" is FALSE when the
    credential is the endpoint's own.

    Refusing by NAME, before any client exists, is the smallest repair that
    makes the credential unable to leave. Deliberately NOT accompanied by
    provenance-vs-endpoint validation — see the scope pin in
    ``tests/unit/agent/llm_bridge/test_fscani1_key_env_refusal.py``.

    Args:
        provider: the normalized provider name, for the refusal message.
        known: that provider's ``_KNOWN_PROVIDERS`` entry.

    Returns:
        The credential, or ``None`` only for the provider whose own key env
        IS the SDK fallback variable (left to the SDK's own error).

    Raises:
        LLMBridgeContextError: the provider's key env is unset and an unset
            key here would send a foreign credential to its endpoint.
    """
    api_key = os.getenv(known["api_key_env"])
    warn_if_blank_credential(known["api_key_env"], api_key, provider=provider)
    if api_key is not None or known["api_key_env"] == _SDK_FALLBACK_KEY_ENV:
        return api_key
    raise LLMBridgeContextError(
        f"provider {provider!r} requires {known['api_key_env']}, "
        f"which is unset.\n"
        f"  Refusing to construct the client: with no key for this "
        f"provider the OpenAI SDK falls back to OPENAI_API_KEY, and "
        f"this provider's endpoint would receive that credential.\n"
        f"  Set {known['api_key_env']}, or pass api_key= explicitly, "
        f"or select a provider whose key you have."
    )


# ---------------------------------------------------------------------------
# Stub-mode model name synthesiser (Commit 4.4 Stage 2).
#
# Single source of truth for the cross-stub `model_name` slug. The
# StubLLMBridge derives proposer.proposing / implementor.code / tuner.planner
# model_name fields from this helper so all three label outputs agree on
# the slug — which becomes the plugin filename
# (`agent_generated/models/{model_name}.py`) and the training target.
#
# Format: ``stub_arch_{iter:03d}_{slot}``. Deterministic, collision-free
# across iters and slots, and lands within Python's identifier rules so
# `importlib` accepts it as a module name without escaping.
# ---------------------------------------------------------------------------
def _synth_stub_model_name(iter_idx: int, slot: str) -> str:
    """Return the canonical stub-mode plugin slug for ``(iter_idx, slot)``.

    Args:
        iter_idx: Iteration index (≥ 0). Zero-padded to 3 digits.
        slot:     Per-iter sub-id distinguishing models proposed within
                  the same iter (e.g. ``"a"``, ``"b"``).

    Returns:
        Slug of shape ``stub_arch_{iter:03d}_{slot}``.
    """
    return f"stub_arch_{iter_idx:03d}_{slot}"


# ---------------------------------------------------------------------------
# B2b — shared stub payload constants and helpers.
#
# Both `proposer.legacy_commit` and `proposer.proposing` produce a
# ProposalOutput-validatable dict with the same architecture description,
# expert advice, and baseline config; the proposing path additionally
# carries `memo_consistency_notes`. Centralising the shared fields keeps
# the two synthesisers in lockstep and makes drift visible. The narrative,
# output type and loss come from `agent.stub_model.stub_proposal_semantics`,
# derived from the run's bound Model-I/O contract.
#
# `baseline_config["model_config"]["segmentation_size"]` is 40 000 — it
# divides `psd_segment_length=10 000 000` cleanly (250 chunks) so the
# `ProposalOutput._validate_baseline_segmentation_size` model-validator
# accepts the dict.
# ---------------------------------------------------------------------------


def _stub_expert_advice_dict(semantics: StubProposalSemantics) -> dict:
    """Default ``ExpertAdvice``-validatable dict for stub proposals."""
    return {
        "focus_areas": ["Stub mode — exploration is a no-op."],
        "constraints": [semantics.forward_constraint],
        "known_failures": [],
        "suggested_directions": ["Continue with default trial settings."],
        "rationale": "Stub bridge in effect; no real guidance.",
        "freeform_notes": None,
    }


def _stub_baseline_config_dict(semantics: StubProposalSemantics) -> dict:
    """Minimal ``baseline_config`` with ``model_config`` / ``train_config`` / ``loss_config``.

    The only constraint enforced by ``ProposalOutput._validate_baseline_segmentation_size``
    is that ``segmentation_size`` (when present) must divide
    ``psd_segment_length=10_000_000``. ``40000`` does (250 chunks).
    """
    return {
        "model_config": {
            "model_type": "stub_arch",
            "segmentation_size": 40000,
            "batch_size": 1,
            "hidden_dim": 8,
        },
        "train_config": {
            "epochs": 1,
            "batch_size": 1,
            "lr": 1e-3,
        },
        "loss_config": {
            "loss_type": semantics.loss_type,
        },
    }


def _bound_stub_semantics() -> StubProposalSemantics:
    """Pseudo narrative, output type and loss for the run's bound contract."""
    return stub_proposal_semantics(bound_stub_contract())


def _reflector_score_noun(task_render: "TunerTaskRender | None") -> str:
    """What the reflector calls the score in prose.

    Step 12 / PR-12a C7 (D-12a-5). `None` — every un-composed run and every
    caller predating this kwarg — renders the legacy words, so the reflector's
    bytes do not move. The gating decision itself belongs to the render
    authority; this only unwraps the optional bundle.
    """
    if task_render is None:
        return "Denoising Score"
    return task_render.score_display_noun


def _reflector_per_file_block(task_render: "TunerTaskRender | None") -> str:
    """The reflector's per-file reference-science block, or nothing.

    Step 12 / PR-12a C7. `None` renders the legacy bytes for every caller
    predating the kwarg, so an un-composed run does not move.
    """
    if task_render is None:
        return LEGACY_PER_FILE_COMPARISON_BLOCK
    return task_render.per_file_comparison_block


class LLMBridge:
    """
    Universal API gateway for all LLM calls in SIDERIUS.

    **Architectural invariant**: agents route model calls through this gateway.
    Provider clients are constructed here or in its owned ``llm_transport``
    adapter package. ``tests/unit/agent/test_llm_bridge_singleton.py`` enforces
    those owners across agent, node, and workflow source.

    Why this matters: the retry policy, timeouts, provider routing,
    planner/reflector model split, and any future cross-cutting
    concerns (rate limiting, observability, fallbacks) all live in
    one place. Bypassing the bridge silently opts an agent out of
    every one of those guarantees — and the bug usually only surfaces
    in production under load.

    If you genuinely need a one-off client (e.g. a test or a
    diagnostic script), put it under ``tests/`` or ``scripts/``,
    where the singleton check does not run.
    """

    @staticmethod
    def _create_completion(
        client: OpenAI | PydanticClient, *, reasoning_effort: str | None, **kwargs: Any
    ) -> Any:
        """Apply reasoning and deadline settings at the shared transport edge.

        The SDK overloads are not compatible with a dynamic ``**`` spread;
        only this call edge is cast, while request-shape tests inspect all
        three public request paths.
        """
        if reasoning_effort is not None:
            kwargs["reasoning_effort"] = reasoning_effort
        remaining = remaining_seconds("llm.request")
        if remaining is not None:
            from httpx import Timeout
            from httpx2 import Timeout as SDKTimeout

            configured = getattr(client, "timeout", None)
            if isinstance(configured, (Timeout, SDKTimeout)):
                kwargs["timeout"] = type(configured)(
                    **{
                        part: (
                            remaining
                            if getattr(configured, part) is None
                            else min(remaining, getattr(configured, part))
                        )
                        for part in ("connect", "read", "write", "pool")
                    }
                )
            elif isinstance(configured, (int, float)):
                kwargs["timeout"] = min(remaining, configured)
            else:
                kwargs["timeout"] = remaining
        if isinstance(client, PydanticClient):
            if client.config.background is not None:
                # Admission precedes submission; polling happens after the retry owner.
                admit_window(client.config.background, model_id=kwargs["model"])
                return client.submit_background(**kwargs)
            return client.create(**kwargs)
        return cast(Any, client.chat.completions.create)(**kwargs)

    def _legacy_client(self, base_url: str | None) -> OpenAI:
        """The default OpenAI SDK client; omitting ``base_url`` keeps the SDK endpoint."""
        if base_url:
            return OpenAI(
                api_key=self.api_key,
                max_retries=0,
                timeout=self.request_timeout,
                base_url=base_url,
            )
        return OpenAI(api_key=self.api_key, max_retries=0, timeout=self.request_timeout)

    def __init__(
        self,
        provider: str = DEFAULT_LLM_PROVIDER,
        model_id: str | None = None,
        base_url: str | None = None,
        api_key: str | None = None,
        reflect_provider: str | None = None,
        reflect_model_id: str | None = None,
        reasoning_effort: str | None = None,
        reflect_reasoning_effort: str | None = None,
        max_retries: int | None = None,
        request_timeout: float | None = None,
        timeout_retries: int | None = None,
        reflect_retry_policy: RetryPolicy | None = None,
        max_output_tokens: int | None = None,
        reflect_max_output_tokens: int | None = None,
        transport: PydanticTransportConfig | None = None,
        reflect_transport: PydanticTransportConfig | None = None,
    ):
        """
        Unified LLM bridge with legacy SDK and optional Pydantic AI Direct transports.

        For known providers (``"openai"``, ``"gemini"``), ``base_url`` and
        ``api_key`` are resolved automatically from environment variables.
        Any OpenAI-compatible endpoint can be used by passing ``base_url``
        and ``api_key`` explicitly.

        New providers anthropic/moonshot/zai select Pydantic AI Direct API.
        See llm_transport/transport-contract.md for protocols and limitations.
        max_output_tokens optionally bounds output; None preserves legacy defaults
        and uses 8192 for the new Anthropic route. reflect_max_output_tokens
        inherits it when omitted. transport/reflect_transport explicitly override
        protocol selection for Python callers without changing workflow defaults.

        Args:
            provider: Provider label (used for logging / identification).
            model_id: Model identifier (e.g. ``"gpt-4o"``, ``"gemini-3-flash"``).
                      Falls back to the provider's default when ``None``.
            base_url: Override the API base URL.  Required for providers not in
                      the known-providers map.
            api_key:  Override the API key.  When ``None``, looked up from the
                      environment variable associated with the provider.
            reflect_provider:
                      Optional separate provider for the reflector method
                      (``reflect()``). When set, the bridge instantiates a
                      second OpenAI client pointed at this provider's
                      base_url and uses its API key. When unset (default),
                      ``reflect()`` uses the same provider/client as
                      ``generate()``. Designed to let the reflector use a
                      different vendor entirely (e.g. main planner on
                      gemini, reflector on openai).
            reflect_model_id:
                      Optional separate model ID for the reflector method
                      (``reflect()``). When set, ``reflect()`` uses this model
                      while ``plan()`` and other methods continue to use
                      ``model_id``. Designed to let cheaper/faster models
                      handle the templated reflection step while keeping the
                      main reasoning model for planning. When unset (default),
                      both planner and reflector use ``model_id``.

                      ``reflect_provider`` and ``reflect_model_id`` are
                      independent — you can set either or both, or neither.
                      Common patterns:
                        - Both unset: planner and reflector use the same
                          provider+model (legacy behavior).
                        - Only ``reflect_model_id`` set: same provider, two
                          different models (e.g. gemini-3.1-pro for planner,
                          gemini-2.5-flash for reflector).
                        - Both set: cross-provider routing (e.g. gemini for
                          planner, openai for reflector).
            max_retries:
                      Maximum total transport attempts, including the initial
                      call, for 429, 5xx, connection and timeout failures.
                      Both 0 and 1 allow only the initial attempt; 2 allows
                      one retry. ``None`` (constructor default) permits
                      unbounded status-error retries, subject to any enclosing
                      deadline or process cancellation. Selected route profiles
                      may set a finite limit. Timeout/connection failures also
                      consume the bounded ``timeout_retries`` allowance.
                      Backoff doubles from 2.5s up to a 60s cap unless the
                      provider supplies a retry delay. Attempt counts do not
                      bound elapsed time, content repair or workflow rounds.
            reflect_retry_policy:
                      Optional independent reflector transport policy. Omitted inherits
                      max_retries; an explicit policy with None is unbounded.
            request_timeout:
                      Per-request wall-clock timeout in seconds, passed to
                      the OpenAI client. ``None`` uses
                      ``DEFAULT_REQUEST_TIMEOUT_SECONDS`` (600 s), which is
                      the OpenAI SDK's own default.

                      This was hardcoded to 120 s until 2026-08-17, when a
                      real Gate proved it was cutting off legitimate work:
                      the implementor's code-generation call against a
                      reasoning model repeatedly exceeded 120 s and was
                      killed by OUR client, ten times in a row, while a
                      small probe to the same model returned in 1.3 s. A
                      fixed 120 s bound has no basis — it was one fifth of
                      the SDK default — and long generations are exactly
                      what this system asks for.
            timeout_retries:
                      Bounded retry budget for TIMEOUT and CONNECTION
                      errors specifically. ``None`` uses
                      ``DEFAULT_TIMEOUT_RETRIES`` (3 total attempts).

                      Deliberately separate from ``max_retries``. The
                      pathological combination this removes is
                      ``timeout=120s`` with unbounded retry: a request that
                      legitimately needs 150 s is killed, retried, killed,
                      retried — forever, making no progress and billing
                      every attempt. A timeout that recurs is evidence the
                      request does not fit the budget, not evidence that
                      waiting longer will help.
        """
        validate_output_limit(max_output_tokens)
        validate_output_limit(reflect_max_output_tokens, field="reflect_max_output_tokens")
        load_dotenv()
        main_settings = resolve_main_transport(
            provider=provider,
            model_id=model_id,
            base_url=base_url,
            reasoning_effort=reasoning_effort,
            request_timeout=request_timeout,
            timeout_retries=timeout_retries,
        )
        self.provider = main_settings.provider
        self.reasoning_effort = main_settings.reasoning_effort
        self.max_retries = max_retries
        self.reflect_retry_policy = (
            RetryPolicy.model_validate(reflect_retry_policy)
            if reflect_retry_policy is not None
            else None
        )
        self.request_timeout = main_settings.request_timeout
        self.timeout_retries = main_settings.timeout_retries

        known = _KNOWN_PROVIDERS.get(self.provider)

        # Resolve api_key: explicit arg > env var > REFUSE.
        # The refusal rule lives in `_provider_credential_or_refuse`, which
        # the reflect client below calls too — see its docstring for why an
        # unset key is a credential-egress hazard rather than a usability one.
        if api_key is None and known:
            api_key = _provider_credential_or_refuse(self.provider, known)
        self.api_key = api_key

        base_url = main_settings.base_url
        # Unknown providers historically accept an omitted model until request
        # time. The cast preserves that contract rather than adding validation.
        self.model_name: str = cast(str, main_settings.model_id)

        # Retry policy: SDK retries are disabled (max_retries=0) and
        # replaced with our own loop in _chat_json that uses a longer
        # backoff schedule (2.5s, 5s, 10s, 20s, 40s — total ~77s).
        # The default SDK schedule (capped at ~8s, ~25s total) gave up
        # too fast on the E9 SDSC iter 47950268 503 (Google "high
        # demand" / per-key QPM saturation under parallel runs).
        #
        # The conditional ``**({"base_url": ...} if base_url else {})``
        # spread used here previously collapsed pyright's kwarg resolution
        # into spurious ``default_headers``/``default_query`` complaints.
        # ``_legacy_client`` branches the call instead, keeping the runtime
        # identical (omitting ``base_url`` lets the SDK fall back to its default
        # endpoint) while giving the type-checker concrete keyword arguments.
        self.max_output_tokens = max_output_tokens
        self.reflect_max_output_tokens = (
            max_output_tokens if reflect_max_output_tokens is None else reflect_max_output_tokens
        )
        native = optional_client(
            provider=self.provider,
            model_id=self.model_name,
            base_url=base_url,
            api_key=self.api_key,
            timeout=self.request_timeout,
            max_output_tokens=max_output_tokens,
            config=transport,
        )
        self.client = native if native is not None else self._legacy_client(base_url)

        # --- Reflect client setup (Phase A.2: cross-provider support) ---
        # When reflect_provider is None or matches the main provider, the
        # reflect client is the same object as the main client (no duplicate
        # connections, no extra resource cost). When it differs, we
        # instantiate a second OpenAI client with the reflect provider's
        # credentials.
        reflect_settings = resolve_reflect_transport(
            main_settings,
            provider=reflect_provider,
            model_id=reflect_model_id,
            reasoning_effort=reflect_reasoning_effort,
        )
        self.reflect_provider = reflect_settings.provider
        self.reflect_model_name: str = cast(str, reflect_settings.model_id)
        self.reflect_reasoning_effort = reflect_settings.reasoning_effort

        reflect_native = None
        if reflect_transport is not None or not reflect_settings.reuse_main_client:
            reflect_known = provider_configuration(reflect_settings.provider)
            reflect_key = (
                self.api_key
                if reflect_settings.reuse_main_client
                else os.getenv(reflect_known["api_key_env"])
                if reflect_known
                else None
            )
            reflect_native = optional_client(
                provider=self.reflect_provider,
                model_id=self.reflect_model_name,
                base_url=reflect_settings.base_url,
                api_key=reflect_key,
                timeout=self.request_timeout,
                max_output_tokens=self.reflect_max_output_tokens,
                config=reflect_transport,
            )
        # Background mode is opted into per route: a reflector without its own
        # background transport never inherits the main route's background client.
        main_background = (
            isinstance(self.client, PydanticClient) and self.client.config.background is not None
        )
        if reflect_native is not None:
            self.reflect_client = reflect_native
        elif reflect_settings.reuse_main_client and not main_background:
            self.reflect_client = self.client
        elif reflect_settings.reuse_main_client:
            self.reflect_client = self._legacy_client(base_url)
        else:
            reflect_known = _KNOWN_PROVIDERS[reflect_settings.provider]
            reflect_api_key = _provider_credential_or_refuse(
                reflect_settings.provider, reflect_known
            )
            self.reflect_client = OpenAI(
                api_key=reflect_api_key,
                max_retries=0,
                timeout=self.request_timeout,
                base_url=reflect_settings.base_url,
            )

        # --- Run-context state (Commit 1: scaffolding; Commit 2: setter) ---
        # The four primary fields stay None until set_run_context() is called
        # by the workflow runner (Commit 4). While None, _record_usage is a
        # silent no-op — the bridge captures response.usage but does not write
        # a row anywhere. This lets unit tests that patch the OpenAI client
        # run without touching disk, and ensures that production runs which
        # never get a setter call do not start writing half-formed rows.
        self._token_usage_path: Path | None = None
        self._iter: int | None = None
        self._run_id: str | None = None
        self._run_name: str | None = None

        # --- Setter Safety Protocol state (Commit 2) ---
        # _lock serializes set_run_context with _record_usage so that the
        # state-check / iter-flush write / state-update sequence is atomic.
        # Any code path that mutates run-context state OR appends a row must
        # be inside `with self._lock:`. Helpers suffixed `_locked` assume the
        # caller already holds the lock. This is a plain Lock (not RLock) —
        # we never re-enter from inside a locked block.
        self._lock = threading.Lock()
        # Set when set_run_context() is called; copied into rows' extra if
        # callers ask for it. Plain ISO-8601 string for cheap diffing.
        self._set_at_ts: str | None = None
        # Lazy cache of the file's first-row run_id (read once on first write).
        # If the file does not exist or is empty when we first try to write,
        # this is set to our own run_id (we own the file from row 0).
        self._first_row_run_id_cache: str | None = None
        # Tracks the highest iter value successfully appended (rows + markers).
        # Used to detect backwards-iter leaks per §1.4.1.
        self._last_logged_iter: int | None = None
        # Tracks the most recent ts string written; used for the soft
        # monotonic-timestamp warning (clock-skew detection — not a raise).
        self._last_ts: str | None = None

    # ------------------------------------------------------------------
    # Setter Safety Protocol (§1.4.1 / §1.4.2 of the design doc)
    # ------------------------------------------------------------------
    # set_run_context is the *only* way to bind run-context state on the
    # bridge. It is called by the workflow runner once per iter (Commit 4
    # wires it). The body is wrapped in self._lock so that the
    # state-check / iter-flush / state-update sequence is atomic with
    # respect to concurrent _record_usage callers — without the lock,
    # an in-flight _record_usage could write a row using stale iter
    # *after* a flush marker was emitted, leaking into a flushed iter.
    #
    # Two invariants are enforced loudly (LLMBridgeContextError):
    #   - run_id immutability: once set, the bridge refuses any setter
    #     call with a different run_id. This is the strongest guard
    #     against pointing a bridge instance at another run's log.
    #   - forward-only iter: same-iter re-entry is allowed (stage retries
    #     within the same iter), but going backwards is rejected.
    #
    # On legitimate iter advancement (new_iter > current self._iter),
    # _flush_iter_marker_locked appends one synthetic row with
    # label='_iter_flush' for the *previous* iter, then state is updated.
    # ------------------------------------------------------------------
    def set_run_context(self, *, workspace: Path, iter: int, run_name: str, run_id: str) -> None:
        """Bind run-context state used by ``_record_usage``.

        Args:
            workspace:  Directory that owns ``token_usage.jsonl``. The file
                        path is ``workspace / "token_usage.jsonl"``. Must be
                        an existing, writable directory; checked once here.
            iter:       Iteration index for subsequent calls. Must be
                        non-negative; must be ``>=`` any prior value bound
                        on this bridge.
            run_name:   Human-readable run name (e.g. ``"explore_v12_0504"``).
            run_id:     Immutable run identifier (format
                        ``{run_name}-{utc_ts}-{pid}``). Once bound on this
                        bridge, calling the setter with a different
                        ``run_id`` raises :class:`LLMBridgeContextError`.

        Raises:
            LLMBridgeContextError: on run_id mutation or backwards iter.
            OSError: if ``workspace`` does not exist or is not writable.
            ValueError: if ``iter`` is negative.
        """
        if iter < 0:
            raise ValueError(f"iter must be non-negative, got {iter}")
        workspace = Path(workspace)

        with self._lock:
            # --- run_id immutability check (§1.4.1 row 1) ---
            if self._run_id is not None and run_id != self._run_id:
                raise LLMBridgeContextError(
                    f"run_id mutation forbidden: bridge bound to "
                    f"{self._run_id!r}, refused new {run_id!r}. "
                    f"A new run_id requires a fresh LLMBridge instance."
                )
            # --- forward-only iter check (§1.4.1 row 3 of contract) ---
            if self._iter is not None and iter < self._iter:
                raise LLMBridgeContextError(
                    f"backwards iter rejected: bridge at iter={self._iter}, "
                    f"refused setter call with iter={iter}. "
                    f"Same-iter re-entry is allowed; backwards is not."
                )
            # --- workspace writability check (loud OSError per §1.4.1) ---
            if not workspace.exists():
                raise OSError(
                    f"workspace does not exist: {workspace}. "
                    f"Refusing to bind token-usage path to a missing dir."
                )
            if not os.access(workspace, os.W_OK):
                raise OSError(
                    f"workspace not writable: {workspace}. Cannot append token_usage.jsonl."
                )
            # --- legitimate iter advancement: flush prior iter first ---
            #
            # Strict-greater-than per the user's concurrency directive
            # ("State-Change Guard: ensure that _iter_flush only fires if
            # the new iter is strictly greater than the current self._iter,
            # to prevent redundant flush markers if multiple components
            # call the setter for the same iteration").
            if self._iter is not None and iter > self._iter:
                self._flush_iter_marker_locked(prev_iter=self._iter)

            # --- update state (last step inside the lock) ---
            self._token_usage_path = workspace / "token_usage.jsonl"
            self._iter = iter
            self._run_name = run_name
            self._run_id = run_id
            self._set_at_ts = (
                datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")
            )

    def _flush_iter_marker_locked(self, *, prev_iter: int) -> None:
        """Append one synthetic row marking the close of ``prev_iter``.

        Caller must hold ``self._lock``. The marker uses
        ``label='_iter_flush'``, zeroed token/char counts, and
        ``extra={'marker': 'iter_end'}`` per §1.4.1 of the design doc.

        Pre-write checks (run_id, path, ts) are run via
        ``_validate_pre_write_locked`` so a marker write that would
        corrupt the log fails the same way a normal row would.
        """
        # Defensive: if the path is unset (shouldn't happen — set_run_context
        # only calls this on iter advancement, and iter advancement implies
        # a prior bind), silently no-op.
        if self._token_usage_path is None:
            return
        ts = datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")
        # Run pre-write invariant checks (loud on violation).
        self._validate_pre_write_locked(target_iter=prev_iter, ts=ts)
        try:
            row = TokenUsageRow(
                ts=ts,
                run_id=self._run_id or "unbound",
                run_name=self._run_name or "unbound",
                iter=prev_iter,
                label="_iter_flush",
                model=None,
                provider=None,
                tokens=TokenCounts(),
                chars=TokenUsageChars(system=0, user=0, total=0),
                components={},
                extra={"marker": "iter_end"},
                **token_unit_fields(),
            )
        except ValidationError as ve:
            print(
                f"[LLMBridge._flush_iter_marker] schema validation failed "
                f"for iter={prev_iter}: {ve}",
                file=sys.stderr,
                flush=True,
            )
            return
        # Append (line-buffered). Transient OSError swallowed; structural
        # writability was already verified by _validate_pre_write_locked.
        try:
            with open(self._token_usage_path, "a", buffering=1) as f:
                f.write(row.model_dump_json() + "\n")
                f.flush()  # Per concurrency directive: explicit flush in lock
        except OSError as oe:
            print(
                f"[LLMBridge._flush_iter_marker] append failed for {self._token_usage_path}: {oe}",
                file=sys.stderr,
                flush=True,
            )
            return
        # Track that this iter has been flushed (for monotonic check).
        self._last_logged_iter = prev_iter
        self._last_ts = ts

    # ------------------------------------------------------------------
    # Public marker emit (Commit 6.1 — Stability Filter audit support)
    # ------------------------------------------------------------------
    # Callers that deliberately *skip* a labelled LLM call (e.g. the
    # interpretation agent's Stability Filter, which reuses a cached
    # per_model entry instead of re-querying the LLM) emit a synthetic
    # row through this method so the skip is countable in
    # token_usage.jsonl. Without this, build_token_baseline_report.py
    # cannot quantify the savings — the skip would be invisible to the
    # audit. Mirrors _flush_iter_marker_locked's row shape (zeroed
    # tokens/chars, marker-style extra) but with caller-provided label
    # and extra. See docs/audit_and_optimize_token_usage_and_growth.md
    # Commit 6.1 (T4 wiring + audit-log test).
    # ------------------------------------------------------------------
    def emit_marker(self, *, label: str, extra: dict[str, Any] | None = None) -> None:
        """Append a synthetic marker row without an LLM call.

        Args:
            label: Stable call-site identifier, e.g.
                ``"interpretation.per_model_skipped"``. Must be non-empty.
            extra: Free-form caller context, e.g.
                ``{"reason": "stable", "model_type": "punet"}``.

        Silent no-op when run context is unset (mirrors ``_record_usage``).
        Pre-write invariants (run_id, path, ts) are validated the same
        way as a real LLM row — a marker that would corrupt the log
        fails as loudly as a real row would.

        Raises:
            ValueError: empty ``label``.
            LLMBridgeContextError: pre-write invariant violation
                (run_id mutation, backwards iter). Propagates per §1.4.2.
        """
        if not label:
            raise ValueError("emit_marker requires a non-empty label")
        if self._token_usage_path is None:
            return  # context unset — silent no-op

        ts = datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")

        with self._lock:
            self._validate_pre_write_locked(target_iter=self._iter, ts=ts)
            try:
                row = TokenUsageRow(
                    ts=ts,
                    run_id=self._run_id or "unbound",
                    run_name=self._run_name or "unbound",
                    iter=self._iter,
                    label=label,
                    model=None,
                    provider=None,
                    tokens=TokenCounts(),
                    chars=TokenUsageChars(system=0, user=0, total=0),
                    components={},
                    extra=dict(extra) if extra else {},
                    **token_unit_fields(),
                )
            except ValidationError as ve:
                print(
                    f"[LLMBridge.emit_marker] schema validation failed for label={label!r}: {ve}",
                    file=sys.stderr,
                    flush=True,
                )
                return
            try:
                with open(self._token_usage_path, "a", buffering=1) as f:
                    f.write(row.model_dump_json() + "\n")
                    f.flush()
            except OSError as oe:
                print(
                    f"[LLMBridge.emit_marker] append failed for {self._token_usage_path}: {oe}",
                    file=sys.stderr,
                    flush=True,
                )
                return
            # Track for monotonic checks (mirrors _flush_iter_marker_locked).
            if self._iter is not None and (
                self._last_logged_iter is None or self._iter > self._last_logged_iter
            ):
                self._last_logged_iter = self._iter
            self._last_ts = ts

    def _validate_pre_write_locked(self, *, target_iter: int | None, ts: str) -> None:
        """Run the four §1.4.1 pre-write invariant checks. Caller holds lock.

        Raises:
            LLMBridgeContextError: on run_id or backwards-iter violation
                (rows 1-2 of the §1.4.1 table).
            OSError: on path corruption (row 3). Logs a stderr warning on
                non-monotonic ts (row 4) but does *not* raise — clock skew
                is real but rare and shouldn't tank a run.
        """
        # --- Row 3: path writable ---
        path = self._token_usage_path
        if path is None:
            # Caller bug: pre-write should never run with unset path.
            raise OSError("_validate_pre_write_locked called with no path")
        parent = path.parent
        if not parent.exists():
            raise OSError(f"token_usage.jsonl parent dir vanished: {parent}")
        if not os.access(parent, os.W_OK):
            raise OSError(f"token_usage.jsonl parent dir no longer writable: {parent}")

        # --- Row 1: first-row run_id matches (lazy, cached) ---
        if self._first_row_run_id_cache is None:
            if path.exists() and path.stat().st_size > 0:
                with open(path) as f:
                    first_line = f.readline().strip()
                if first_line:
                    try:
                        first_row = json.loads(first_line)
                    except json.JSONDecodeError as e:
                        raise LLMBridgeContextError(
                            f"first line of {path} is not valid JSON; "
                            f"audit log already corrupted, refusing to write."
                        ) from e
                    file_run_id = first_row.get("run_id")
                    if file_run_id != self._run_id:
                        raise LLMBridgeContextError(
                            f"run_id mismatch: file owner={file_run_id!r}, "
                            f"bridge={self._run_id!r}. Audit-log integrity "
                            f"violation — refusing write to {path}."
                        )
                    self._first_row_run_id_cache = file_run_id
                else:
                    # File exists but empty — we own it.
                    self._first_row_run_id_cache = self._run_id
            else:
                # File missing — we will create it; we own row 0.
                self._first_row_run_id_cache = self._run_id
        else:
            # Cache hit — verify the bridge's run_id hasn't drifted.
            if self._first_row_run_id_cache != self._run_id:
                raise LLMBridgeContextError(
                    f"run_id mismatch (cached): file owner="
                    f"{self._first_row_run_id_cache!r}, "
                    f"bridge={self._run_id!r}."
                )

        # --- Row 2: iter not less than last logged ---
        if (
            target_iter is not None
            and self._last_logged_iter is not None
            and target_iter < self._last_logged_iter
        ):
            raise LLMBridgeContextError(
                f"backwards iter leak: trying to write iter={target_iter} "
                f"but last logged iter={self._last_logged_iter}. "
                f"Audit log would be non-monotonic — aborting."
            )

        # --- Row 4: ts monotonic (warn-only) ---
        if self._last_ts is not None and ts < self._last_ts:
            print(
                f"[LLMBridge] WARNING: non-monotonic timestamp "
                f"({ts} < last {self._last_ts}). Clock skew? Row still written.",
                file=sys.stderr,
                flush=True,
            )

    def list_models(self) -> list[str]:
        """
        List model IDs available from the current provider.

        Calls the ``GET /models`` endpoint exposed by OpenAI-compatible APIs.
        Returns a sorted list of model ID strings.
        """
        if isinstance(self.client, PydanticClient):
            raise NotImplementedError("Model enumeration is not part of the Direct API transport")
        response = self.client.models.list()
        return sorted(m.id for m in response)

    def plan(
        self,
        memory_history: list[dict],
        expert_advice: str = "None",
        force_model: str = "auto",
        config_manual: dict | None = None,
        model_description: str | None = None,
        exploration_checklist: str = "",
        plugin_source_excerpt: str = "",
        current_round: int | None = None,
        max_rounds: int | None = None,
        trial_allowed: bool = True,
        force_formal_round: bool = True,
        plan_overrides: dict | None = None,
        max_epochs: int | None = None,
        # D-BUD-6 — per-mode EFFECTIVE epoch ceilings for prompt disclosure
        # (already resolved by HyperparamTuningInput.resolve_epoch_cap;
        # None/None = no per-mode cap configured, legacy rendering).
        training_budget_reserve_fraction: float | None = None,
        trial_max_epochs: int | None = None,
        formal_max_epochs: int | None = None,
        resolved_data_scope: list[int] | None = None,
        # --- Phase K (K.6) — [CONFIGURED RESOURCE BUDGETS] block inputs ---
        trial_vram_budget_gb: float | None = None,
        formal_vram_budget_gb: float | None = None,
        trial_time_budget_minutes: float | None = None,
        formal_time_budget_minutes: float | None = None,
        last_vram_estimate_gb: float | None = None,
        last_time_estimate_minutes: float | None = None,
        last_batch_size: int | None = None,
        last_mode: str | None = None,
        score_table_md: str | None = None,
        task_description: str = "",
        # --- task-compatible custom-loss inventory ---
        custom_loss_inventory=None,
        # --- Step 07 PR 07b (P2) — the run's authority-rendered task tokens ---
        task_render: TunerTaskRender | None = None,
        # --- Step 07 PR 07b (P3) — the run's golden-metric declaration ---
        metric_spec: MetricSpec | None = None,
        timing_context: PlannerTimingContext | None = None,
        planner_strategy: str | None = None,
        expected_planner_strategy: PlannerStrategyIdentity | None = None,
        *,
        constraint_context: ConstraintContext | None = None,
    ) -> dict:
        """
        Uses the Planner logic to observe Research Memory and decide next steps.
        Incorporates physical constraints from config_manual and architecture
        knowledge from model_description to prevent hallucinations.

        Args:
            config_manual:    JSON schema of the model's config fields.
            model_description: Markdown description of the architecture and its physics.
            plugin_source_excerpt: Pre-formatted block (e.g. from
                              ``format_plugin_source_excerpt_block``) showing the
                              raw Pydantic config class source so the LLM can
                              see ``@model_validator`` / ``@field_validator``
                              bodies that ``config_manual`` (JSON schema) cannot
                              represent. Empty string disables the section.
                              Phase D.1 — see docs/improving_validation_awareness.md.
            current_round:    Current round number (1-based). Forwarded to prompt.
            max_rounds:       Total rounds in this run. Forwarded to prompt.
            trial_allowed:    Whether the LLM may choose trial mode. Forwarded to prompt.
            force_formal_round:
                              When True (default), the final round is presented
                              to the LLM as MANDATORY formal mode. When False,
                              the final round is presented as OPTIONAL formal
                              and the planner may pick trial mode (testing /
                              debugging only).
            plan_overrides:   Operator-frozen plan fields. When set, the prompt
                              renders a SYSTEM-FIXED PARAMETERS block so the LLM
                              knows which knobs it does not control.
            max_epochs:       Hard cap on epochs. Forwarded to the FIXED block.
            trial_max_epochs,
            formal_max_epochs:
                D-BUD-6 per-mode EFFECTIVE epoch ceilings (resolved upstream
                by HyperparamTuningInput.resolve_epoch_cap). When either is
                set the FIXED block renders the mode-aware pair instead of
                the single max_epochs line; both None keeps the legacy
                rendering byte-identical.
            trial_vram_budget_gb,
            formal_vram_budget_gb,
            trial_time_budget_minutes,
            formal_time_budget_minutes:
                Operator-supplied per-mode resource budgets. Forwarded into the
                [CONFIGURED RESOURCE BUDGETS] planner-prompt block. Both modes
                are shown; None renders "not supplied", not a claim that
                every gate is disabled.
            last_vram_estimate_gb,
            last_time_estimate_minutes,
            last_batch_size,
            last_mode:
                Resource snapshot from the most recent prior attempt's record,
                surfaced separately in [PRIOR ATTEMPT EVIDENCE]. This snapshot
                does not select the upcoming candidate's mode or budget. None means "no prior
                data" (round 1 before any pre-flight has run).
            score_table_md:
                Pre-rendered markdown from the best-so-far record's
                ``score_table.rendered_markdown``. Substituted into the
                ``{SCORE_COMPARISON_TABLE}`` placeholder in ``PLANNER_PROMPT``
                (see docs/aggregated_score_table_awareness.md §9.1). ``None``
                on iteration 1 (no prior records) renders the "no prior round
                yet" fallback.
            task_description:
                Plain-English description of the research task, sourced from
                ``configs/task_config.yaml`` via the workflow. Substituted
                into the ``{TASK_DESCRIPTION}`` placeholder in
                ``PLANNER_PROMPT`` (T4a — see
                ``docs/design/enable_global_task_config.md`` § Commit T4a).
                Empty string is the test-fixture default; production callers
                always pass a non-empty value.
            task_render:
                The run's ``TunerTaskRender`` (Step 07 PR 07b, P2) — the model
                roster, the full-scope segment count, the output-contract
                shape, the focal defaults, the effective health config's check
                names and the efficiency band, each rendered ONCE at run scope
                from the authority that owns it.

                **Required at a real render.** The default is ``None`` only so
                the kwarg surface stays additive for the pseudo/stub bridges;
                a real ``plan()`` with ``None`` raises. There is deliberately
                no fallback to the shipped TIDMAD values: a bridge that
                silently rendered them would hardcode one task's facts into the
                framework's prompt layer, which is exactly what P2 removes.

            metric_spec:
                The run's bound golden-metric declaration (Step 07 PR 07b, P3).
                Its ``direction`` decides whether the planner is told to
                maximize or minimize, and its ``id`` names what the
                ``denoising_score`` field actually measures.

                **Required at a real render**, for the same reason as
                ``task_render``: rendering "maximize" by default would state
                TIDMAD's convention as if it were the framework's, and would be
                actively wrong — not merely incomplete — for a minimised
                metric.

        Raises:
            ValueError: ``task_render`` or ``metric_spec`` is ``None``.
        """
        if task_render is None:
            raise ValueError(
                "LLMBridge.plan requires task_render: the planner prompt's task "
                "content (model roster, full-scope segments, output-contract "
                "shape, focal defaults, health-check names, efficiency band) is "
                "rendered from the run's authorities and has no default. The "
                "tuner builds one TunerTaskRender at run scope; pass it."
            )
        if metric_spec is None:
            raise ValueError(
                "LLMBridge.plan requires metric_spec: the planner prompt states "
                "which way is better, and there is no safe default — 'maximize' "
                "is TIDMAD's convention, not the framework's, and would invert "
                "the goal for a lower-is-better metric. The tuner passes "
                "run_metric.spec."
            )
        _direction = render_metric_direction_words(metric_spec)
        from agent.prompt_templates.tuner.loss_rendering import render_loss_sections

        loss_context = task_render.loss_context
        if loss_context is not None:
            loss_context.validate_fixed_model(force_model)
        selected_strategy = resolve_planner_strategy(
            planner_strategy, expected=expected_planner_strategy
        )
        print("    [PLANNER_STRATEGY] " + selected_strategy.identity.model_dump_json())
        if selected_strategy.task_renderer is not None:
            task_description = selected_strategy.task_renderer(task_description, timing_context)
        planner_template = selected_strategy.render_system_template(task_render)
        for token, section in render_loss_sections(loss_context).items():
            planner_template = planner_template.replace("{" + token + "}", section)
        # Both planner prompts consume this one already-resolved inventory;
        # neither re-reads the registry or re-decides task compatibility.
        if custom_loss_inventory is not None:
            from agent.prompt_templates.proposal import render_custom_loss_inventory

            available_losses_block = render_custom_loss_inventory(custom_loss_inventory)
        else:
            available_losses_block = "No custom losses registered yet.\n"
        # Step 07 PR 07b (P2) — the authority-rendered task tokens travel the
        # SAME `str.replace` seam the task description and the score table
        # already use. Under TIDMAD every one of them renders the exact bytes
        # the template used to carry as a literal, which is why PB-1/PB-2 must
        # pass UNCHANGED after this commit.
        system_prompt = (
            planner_template.replace(
                "{SCORE_COMPARISON_TABLE}",
                score_table_md or _PLANNER_SCORE_TABLE_FALLBACK,
            )
            .replace("{TASK_DESCRIPTION}", task_description)
            # Step 12 / PR-12a C7 (D-12a-5) — composition-gated task science.
            # The gating lives in the RENDER authority; this site substitutes
            # a token like every other, so the bridge never learns what a
            # composition is. Un-composed, each renders the exact bytes the
            # template used to carry as a literal.
            .replace("{AVAILABLE_MODELS_BLOCK}", task_render.available_models_block)
            .replace("{PER_FILE_TABLE_PROTOCOL}", task_render.per_file_table_protocol)
            .replace("{SCORE_FIELD_NOUN}", task_render.score_field_noun)
            .replace("{TARGET_STRATEGY_IMPACT_NOTE}", task_render.target_strategy_impact_note)
            .replace("{SAMPLING_IMPACT_TRADEOFF}", task_render.sampling_impact_tradeoff)
            .replace("{available_losses_block}", available_losses_block)
            .replace(
                "{GATE_OUTPUT_DIVERSITY_ADVICE}",
                render_collapse_advice(task_render, "output_diversity"),
            )
            .replace(
                "{GATE_AMPLITUDE_COLLAPSE_ADVICE}",
                render_collapse_advice(task_render, "amplitude_collapse"),
            )
            .replace("{FOCAL_ALPHA_DEFAULT}", task_render.focal_alpha_default)
            .replace("{FOCAL_GAMMA_DEFAULT}", task_render.focal_gamma_default)
            .replace("{EFFICIENCY_BAND_PCT}", task_render.efficiency_band_pct)
            .replace(
                "{FULL_SCOPE_SEGMENTS}",
                render_full_scope_segments_token(task_render.full_scope_segments),
            )
            # P3 — the ONLY intentional LLM-visible byte deltas in 07b (§3.7).
            .replace("{METRIC_VERB}", _direction["verb"])
            .replace("{METRIC_COMPARATIVE}", _direction["comparative"])
            .replace("{METRIC_IDENTITY_LINE}", render_metric_identity_line(metric_spec))
        )

        # --- 2. Inject model description + config manual ---
        manual_context = ""
        if model_description:
            manual_context += f"\n\n[MODEL ARCHITECTURE DESCRIPTION]:\n{model_description}"
        if config_manual:
            manual_context += (
                "\n\n[STRICT PHYSICAL CONSTRAINTS / CONFIG MANUAL]:\n"
                + selected_strategy.render_config_manual(config_manual)
            )

        # Pass the new arguments to the prompt generator
        user_prompt = selected_strategy.render_user(
            dict(
                memory_history=memory_history,
                timing_context=timing_context,
                expert_advice=expert_advice,
                force_model=force_model,
                current_round=current_round,
                max_rounds=max_rounds,
                trial_allowed=trial_allowed,
                force_formal_round=force_formal_round,
                plan_overrides=plan_overrides,
                max_epochs=max_epochs,
                trial_max_epochs=trial_max_epochs,
                formal_max_epochs=formal_max_epochs,
                resolved_data_scope=resolved_data_scope,
                trial_vram_budget_gb=trial_vram_budget_gb,
                formal_vram_budget_gb=formal_vram_budget_gb,
                trial_time_budget_minutes=trial_time_budget_minutes,
                formal_time_budget_minutes=formal_time_budget_minutes,
                last_vram_estimate_gb=last_vram_estimate_gb,
                last_time_estimate_minutes=last_time_estimate_minutes,
                last_batch_size=last_batch_size,
                last_mode=last_mode,
                custom_loss_inventory=custom_loss_inventory,
                # Step 07 PR 07b (P2) — roster + output-contract shape.
                task_render=task_render,
            )
        )

        # Assemble final prompt: user prompt + plugin source + checklist + description + manual.
        # ``plugin_source_excerpt`` is rendered before the exploration checklist so the
        # raw ``@model_validator`` bodies are adjacent to the field-by-field tried-value
        # list — the planner reasons about both at the same moment.
        final_user_prompt = user_prompt
        if plugin_source_excerpt:
            final_user_prompt += f"\n\n{plugin_source_excerpt}"
        if exploration_checklist:
            final_user_prompt += f"\n\n{exploration_checklist}"
        final_user_prompt += manual_context

        print(f"    [PROMPT_SIZE] planner: {len(final_user_prompt)} chars")
        # Internal call site: label is fixed (§1.5), wired in Commit 1 so
        # the V12 baseline run is meaningfully labeled and chain_log is
        # clean of "unlabeled" warnings from inside the bridge itself.
        if training_budget_reserve_fraction is not None:
            final_user_prompt += (
                "\n[OPERATOR TRAINING ALLOCATION]\n"
                "Cooperative training is enabled. Your proposed epochs are an initial "
                "proposal, not the execution horizon. The executor may continue up to "
                "the disclosed role epoch cap while complete training/validation epochs "
                "fit the role time budget. It reserves "
                f"{training_budget_reserve_fraction:.1%} for final inference/scoring/save. "
                "There is no loss-based early stopping; the last completed weights are "
                "returned. Formal uses its own allocation even when cloning Trial settings. "
                "Do not infer convergence or GPU utilization from a budget/cap stop.\n"
            )
        if constraint_context is not None and timing_context is not None:
            constraint_context = constraint_context.model_copy(update={"timing": timing_context})
        final_user_prompt = append_constraint_disclosure(final_user_prompt, constraint_context)
        return self.generate(system_prompt, final_user_prompt, label="tuner.planner")

    def reflect(
        self,
        exp_id: str,
        hypothesis: str,
        actual_results: dict,
        reflection_context: dict | None = None,
        *,
        metric_spec: MetricSpec | None = None,
        training_diagnosis: Any = None,
        task_render: TunerTaskRender | None = None,
        execution_provenance: Any = None,
        constraint_context: ConstraintContext | None = None,
        round_workload: RoleTimingContext | None = None,
        validation_clamps: tuple[ValidationPortionClamp, ...] = (),
    ) -> dict:
        """
        Uses the Reflector logic to transform results into new Memory entries.
        reflection_context provides baseline/best score comparisons so the
        reflector can judge results correctly.

        Routes through ``self.reflect_client`` and ``self.reflect_model_name``,
        both of which default to the main client/model when ``reflect_provider``
        and ``reflect_model_id`` were not passed to ``__init__``. When set
        independently, the reflector can use a different provider AND/OR a
        different model than the planner — it is a templated structured-
        extraction task, not a reasoning task, and does not need a frontier
        model.

        The ``{SCORE_COMPARISON_TABLE}`` token in ``REFLECTOR_PROMPT`` is
        substituted with ``reflection_context["score_comparison_table"]`` when
        present (threaded by the tuner per sub-commit B), otherwise a fallback
        notice. See docs/aggregated_score_table_awareness.md §9.4.
        """
        if metric_spec is None:
            raise ValueError(
                "LLMBridge.reflect requires metric_spec: the reflector is told "
                "which direction counts as GOOD, and defaulting to 'HIGHER' "
                "would make it praise every regression on a lower-is-better "
                "metric. The tuner passes run_metric.spec."
            )
        _direction = render_metric_direction_words(metric_spec)
        score_table_md = (
            reflection_context.get("score_comparison_table") if reflection_context else None
        )
        # Step 07 PR 07b (P2): the efficiency band needs no transport — it is
        # a framework constant, and the reflector's bridge surface stays the
        # frozen additive one (§3.9 gives `reflect` no `task_render`). The
        # reflector's "200 vs 4000" anchor therefore stays literal, recorded as
        # a gap rather than smuggled through a new kwarg.
        system_prompt = (
            REFLECTOR_PROMPT.replace(
                "{SCORE_COMPARISON_TABLE}",
                score_table_md or _REFLECTOR_SCORE_TABLE_FALLBACK,
            )
            .replace("{EFFICIENCY_BAND_PCT}", EFFICIENCY_BAND_PCT)
            # P3 — the declared §3.7 deltas.
            .replace("{METRIC_COMPARATIVE_UPPER}", _direction["comparative"].upper())
            .replace("{METRIC_ANTONYM_UPPER}", _direction["antonym"].upper())
            .replace("{METRIC_COMPARATIVE}", _direction["comparative"])
            .replace("{METRIC_IDENTITY_LINE}", render_metric_identity_line(metric_spec))
            # Step 12 / PR-12a C7 (D-12a-5) — the reflector's judgement
            # protocol is task-GENERIC (compare against baseline and best;
            # never call a negative score a failure); only its NAMING is
            # TIDMAD's. `task_render` is the additive kwarg carrying the
            # rendered noun, mirroring how `metric_spec` and
            # `training_diagnosis` arrived in 07b. `None` renders the legacy
            # words, so an un-composed run's bytes do not move.
            .replace(
                "{SCORE_DISPLAY_NOUN_UPPER}",
                _reflector_score_noun(task_render).upper(),
            )
            .replace("{SCORE_DISPLAY_NOUN}", _reflector_score_noun(task_render))
            .replace(
                "{PER_FILE_COMPARISON_BLOCK}",
                _reflector_per_file_block(task_render),
            )
        )
        user_prompt = get_reflector_user_prompt(
            exp_id,
            hypothesis,
            actual_results,
            reflection_context,
            training_diagnosis=training_diagnosis,
            metric_spec=metric_spec,
            execution_provenance=execution_provenance,
            round_workload=round_workload,
            validation_clamps=validation_clamps,
        )

        # Internal call site: label is fixed (§1.5). Provider is the
        # reflect provider (may differ from self.provider when cross-
        # provider routing is configured).
        return self._chat_json(
            self.reflect_client,
            self.reflect_model_name,
            system_prompt,
            append_constraint_disclosure(user_prompt, constraint_context),
            label="tuner.reflector",
            provider=self.reflect_provider,
        )

    # Retry policy for ALL OpenAI API calls. SDK-level retry is disabled
    # (max_retries=0 in the client constructors), so this helper is the
    # single source of truth for how we handle transient API failures.
    #
    # Backoff: doubles from 2.5s up to a 60s cap, then stays at 60s.
    # Schedule: 2.5, 5, 10, 20, 40, 60, 60, 60, ...
    #
    # max_retries counts total transport attempts, including the initial call.
    # Both 0 and 1 allow only the initial attempt. None leaves status retries
    # unbounded; route profiles may set a finite limit. Enclosing deadlines
    # and process cancellation still apply. See retry-policy.md.
    #
    # Retryable statuses are 429 and 5xx. Other 4xx errors raise immediately.
    # Timeout/connection failures count toward the total-attempt limit AND
    # their separate bounded timeout_retries allowance. Neither limit controls
    # content repair or workflow rounds, or establishes a total cost budget.
    _RETRY_INITIAL_WAIT = 2.5
    _RETRY_MAX_WAIT = 60.0

    # Content-level retry policy for _chat_json. Distinct from the HTTP-level
    # _call_with_retry budget above. Triggers when the API returns a successful
    # HTTP response whose body is empty, non-JSON, or decodes to a non-dict/list
    # — the failure mode observed with deepseek-v4-pro on long structured
    # prompts (HTTP 200 + empty content). Bounded so a genuinely malformed
    # contract still surfaces promptly.
    _CONTENT_RETRY_BUDGET = 3
    _CONTENT_RETRY_INITIAL_WAIT = 2.0
    _CONTENT_RETRY_MAX_WAIT = 16.0

    @staticmethod
    def _parse_retry_delay(exc) -> float | None:
        """Extract retryDelay seconds from a Google API 429 error body, if present.

        Google embeds a RetryInfo detail with a delay string like "28890s".
        Returns None if the field is absent or unparseable.
        """
        try:
            details = exc.body.get("error", {}).get("details", [])
            for d in details:
                if d.get("@type", "").endswith("RetryInfo"):
                    delay_str = d.get("retryDelay", "")
                    if delay_str.endswith("s"):
                        return float(delay_str[:-1])
        except Exception:
            pass
        return None

    def _call_with_retry(
        self,
        fn,
        label: str = "api_call",
        *,
        retry_policy: RetryPolicy | None = None,
        on_late_response: Callable[[Any], None] | None = None,
        on_failed_response: Callable[[Completion], None] | None = None,
    ):
        """Retry transport failures; preserve measured usage of late and failed attempts.

        ``on_late_response`` runs only after a response has returned successfully
        but exceeded the continuing deadline. It cannot admit the late result.
        ``on_failed_response`` runs once for each failed transport attempt whose
        error carries usage the provider measured (``take_measured_failure``),
        before that attempt is retried or raised. The receipt names the error class
        (``provider_error``) and the 1-based ``transport_attempt``; its refusal
        makes the row's status ``invalid_provider_response``. Ordinary response recording stays with the
        caller's content classification.
        """
        from openai import APIConnectionError, APIError, APIStatusError, APITimeoutError

        def account_failure(exc: BaseException) -> None:
            measured = take_measured_failure(exc)
            if measured is not None and on_failed_response is not None:
                measured.transport_metadata.update(
                    provider_error=type(exc).__name__, transport_attempt=attempt + 1
                )
                on_failed_response(measured)

        max_retries = self.max_retries if retry_policy is None else retry_policy.max_retries
        last_exc = None
        attempt = 0
        timeout_attempts = 0
        wait = self._RETRY_INITIAL_WAIT
        while True:
            timed_out = False
            try:
                remaining_seconds(label)
                result = fn()
            except (APIConnectionError, APITimeoutError) as e:
                account_failure(e)
                last_exc = e
                timed_out = True
            except APIStatusError as e:
                account_failure(e)
                if e.status_code != 429 and not (500 <= e.status_code < 600):
                    raise
                last_exc = e
                # Honor the API-suggested retry delay for hard quota errors
                # (e.g. daily RPD reset). Overrides the exponential backoff
                # for this attempt only; next attempt resumes normal schedule.
                if e.status_code == 429:
                    suggested = self._parse_retry_delay(e)
                    if suggested is not None:
                        wait = suggested
            except APIError as e:
                account_failure(e)
                raise
            else:
                # A returned response has finished transport. Recording a late
                # receipt must never re-enter transport retries, even if logging
                # itself raises an error.
                try:
                    remaining_seconds(label)
                except ExecutionDeadlineExceeded:
                    if isinstance(result, BackgroundTicket):
                        result.cancel_quietly()
                    if on_late_response is not None:
                        on_late_response(result)
                    raise
                return result
            attempt += 1
            # TIMEOUT / CONNECTION errors carry their OWN bounded budget.
            #
            # A timeout is not a "try again shortly" signal: it says the
            # request did not fit the configured budget, and repeating it
            # unchanged reproduces the same outcome. Left unbounded — as it was
            # until 2026-08-17 — `timeout=120s` plus `max_retries=None` became
            # a loop that killed a legitimate 150 s request forever, made no
            # progress, and billed every attempt. A real Gate run hit exactly
            # that, ten times, and never reached the phase it was testing.
            if timed_out:
                timeout_attempts += 1
                if timeout_attempts >= self.timeout_retries:
                    print(
                        f"[LLMBridge.{label}] {timeout_attempts} attempts timed out or failed "
                        f"to connect (per-request timeout {self.request_timeout:g}s); raising "
                        f"rather than retrying indefinitely. If the request legitimately needs "
                        f"longer, raise request_timeout — retrying will not help.",
                        flush=True,
                    )
                    raise last_exc
            # Check if we've exhausted the retryable-status budget
            if max_retries is not None and attempt >= max_retries:
                print(f"[LLMBridge.{label}] All {attempt} attempts failed; raising.", flush=True)
                raise last_exc
            print(
                f"[LLMBridge.{label}] Attempt {attempt} failed "
                f"({type(last_exc).__name__}: {last_exc}); "
                f"retrying in {wait}s...",
                flush=True,
            )
            deadline_sleep(wait, "llm.retry")
            wait = min(wait * 2, self._RETRY_MAX_WAIT)

    @staticmethod
    def _sanitize_json_text(text: str) -> str:
        """Best-effort cleanup of LLM-generated JSON text before parsing.

        Handles common LLM output quirks in a model-agnostic way:

        1. Markdown fence stripping — some models wrap the JSON in ```json...```
           despite being asked for raw JSON.
        2. Invalid escape sequences — JSON only permits \\", \\\\, \\/, \\b, \\f,
           \\n, \\r, \\t, \\uXXXX after a backslash. Any other \\X is illegal.
           LLMs sometimes escape characters that don't need escaping (e.g. \\`
           for backtick, \\' for apostrophe, \\( in math notation).

           We fix this iteratively using the JSON parser's own error position:
           each JSONDecodeError with "escape" in its message reports the exact
           character position of the offending \\X. We drop the backslash at
           pos-1 and keep the character at pos, then re-parse. Repeat until the
           JSON is valid or a non-escape error is encountered.

           This approach is model-agnostic — it doesn't assume which character
           follows the backslash, and handles multiple bad escapes in one pass.
        """
        import json as _json

        # 1. Strip markdown fences
        if text.startswith("```json"):
            text = text[7:]
        elif text.startswith("```"):
            text = text[3:]
        if text.endswith("```"):
            text = text[:-3]
        text = text.strip()

        # 2. Fix invalid escape sequences using parser error-position feedback.
        # The JSON parser reports the backslash position inconsistently across
        # versions (sometimes e.pos is the backslash, sometimes the char after it).
        # We probe both positions bidirectionally, so this works regardless.
        _MAX_FIXES = 100  # guard against pathological input
        for _ in range(_MAX_FIXES):
            try:
                _json.loads(text)
                break  # valid JSON — stop
            except _json.JSONDecodeError as e:
                if "escape" not in e.msg.lower():
                    break  # different error class; let caller handle it
                pos = e.pos
                # Probe both pos-1 and pos for the offending backslash.
                if pos > 0 and text[pos - 1] == "\\":
                    idx = pos - 1  # backslash is before the reported position
                elif pos < len(text) and text[pos] == "\\":
                    idx = pos  # backslash is at the reported position
                else:
                    break  # no backslash found near the error site; give up
                text = text[:idx] + text[idx + 1 :]  # drop the backslash

        return text

    # ------------------------------------------------------------------
    # Telemetry — per-LLM-call audit row (Phase 1, Commit 1)
    # ------------------------------------------------------------------
    # See docs/audit_and_optimize_token_usage_and_growth.md §1.2 / §1.7.
    # _record_usage is the single point where we serialize one
    # TokenUsageRow per API call. The row schema lives in
    # agent/schemas/telemetry/token_usage.py.
    #
    # Behaviour summary:
    #   - Silent no-op when self._token_usage_path is None (context
    #     unset; Commit 2 wires set_run_context()).
    #   - Per-attempt: every successful API response produces one row,
    #     including content-retry attempts where the JSON later fails
    #     to parse (Q1 confirmed 2026-05-04). The caller passes
    #     extra={"attempt": N, "status": "ok"|"json_decode_error"|...}
    #     to make the retry-cost visible.
    #   - A successful response rejected by the continuing deadline is still
    #     recorded once, with status="deadline_exceeded", before refusal.
    #     The late content is never parsed or returned to the caller.
    #   - Graceful degradation when response.usage is missing: token
    #     counts written as None; char counts always populated.
    #
    # The row is appended in "a" mode with line buffering (buffering=1)
    # so concurrent bridge instances inside the same process do not
    # interleave partial lines. Cross-process safety is not yet
    # required — only the workflow runner writes here.
    # ------------------------------------------------------------------
    def _record_usage(
        self,
        *,
        response: Any,
        label: str,
        system_prompt: str,
        user_prompt: str,
        model_name: str,
        provider: str,
        components: dict[str, int] | None = None,
        extra: dict[str, Any] | None = None,
    ) -> None:
        """Append one ``TokenUsageRow`` to ``{workspace}/token_usage.jsonl``.

        Silent no-op when ``self._token_usage_path is None`` (run context
        unset). Telemetry must never abort a real run — any unexpected
        error in this helper is logged to stderr and swallowed, *except*
        for ``LLMBridgeContextError`` which propagates per §1.4.2.

        Args:
            response:       The raw OpenAI SDK response object. ``response.usage``
                            is read if present; missing/None is fine.
            label:          Stable call-site identifier (see §1.5). Defaults
                            to ``"unlabeled"`` at the public-method level.
            system_prompt:  The system prompt as sent to the API.
            user_prompt:    The user prompt as sent to the API.
            model_name:     Provider model id used for this call.
            provider:       Provider name (``"openai"``, ``"gemini"``, etc.).
            components:     Pre-merge char-count breakdown of the user prompt,
                            produced by the proposer's
                            ``_audit_proposer_components`` hook (§1.3). ``None``
                            for non-proposer calls and the legacy 2-call path —
                            stored as an empty dict in that case.
            extra:          Free-form caller context, e.g.
                            ``{"attempt": 0, "status": "ok"}``.
        """
        if isinstance(response, (Completion, BackgroundTicket)):
            extra = {**(extra or {}), **response.transport_metadata}
        if isinstance(response, Completion) and response.failure:
            extra = {**(extra or {}), "status": "invalid_provider_response"}
        if self._token_usage_path is None:
            # Context not set — silent no-op until set_run_context is called.
            return

        # --- Pull what the provider REPORTED SERVING (D-LLM-1 / 66b) ---
        # Read here, beside the usage capture, because this is the one place
        # that already holds the raw response. `model_name` below is the
        # CONFIGURED id the caller passed in; echoing that back as provenance
        # would record what we asked for rather than what we got, and could
        # never disagree with the request. This can.
        # Deliberately NOT compared to `model_name` — see the field's own
        # docstring; recording is the prerequisite for that decision, not it.
        served_model = getattr(response, "model", None)
        if not isinstance(served_model, str):
            served_model = None

        # --- Pull provider-reported token counts (graceful if missing) ---
        usage = getattr(response, "usage", None)
        if usage is None:
            tokens = TokenCounts()  # all None
        else:
            tokens = TokenCounts(
                prompt=getattr(usage, "prompt_tokens", None),
                completion=getattr(usage, "completion_tokens", None),
                total=getattr(usage, "total_tokens", None),
            )

        # --- Compute local char counts (always available) ---
        sys_chars = len(system_prompt) if system_prompt else 0
        usr_chars = len(user_prompt) if user_prompt else 0
        chars = TokenUsageChars(
            system=sys_chars,
            user=usr_chars,
            total=sys_chars + usr_chars,
        )

        # --- Close the component-coverage gap (§1.5 Phase 1.5 / Commit 4.2;
        #     audit-hook content key count grown by Commit 4.3.3) ---
        # The proposer's `_audit_proposer_components` hook reports N named
        # content payloads (currently 10 — see that hook's docstring; was 9
        # pre-Commit-4.3.3) but not the user-prompt template wrapper text
        # (section headers like "## Interpretation Summary", key-value preludes
        # like "Models analysed: [...]", stage-specific instructions) that
        # `_build_*_prompt` injects around them. Gate T1 (2026-05-04) measured
        # the wrapper gap at ~7.5-8.3 K chars per proposer call (~22 % of each
        # user prompt under the 9-key audit). To make the audit lossless, we
        # inject a catch-all key
        # `template_and_scaffolding = chars.total - sum(content components)`.
        # The formula is generic in N, so growing the hook's content-key set
        # (e.g. Commit 4.3.3 added `non_candidates_overview`) just shrinks the
        # catch-all without touching this code. Only applied to rows that carry
        # a non-empty components dict (i.e. proposer rows): keeps the
        # schema-empty default for non-proposer rows untouched. `max(0, ...)`
        # guards against a future audit-hook bug that overcounts; we'd rather
        # log zero than a negative.
        if components:
            content_sum = sum(components.values())
            components = {
                **components,
                "template_and_scaffolding": max(0, chars.total - content_sum),
            }

        ts = datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")

        # --- Lock-protected validate + append + state update.
        # The §1.4.1 pre-write checks must observe the same run-context
        # that the row is built from, and the state-update (last_logged_iter
        # / last_ts) must follow the append without interleaving with a
        # concurrent set_run_context call. The lock provides that guarantee.
        with self._lock:
            # Pre-write invariants (loud on violation; LLMBridgeContextError
            # propagates per §1.4.2 — never wrap this in try/except).
            self._validate_pre_write_locked(target_iter=self._iter, ts=ts)

            # Build + validate the row (schema errors are programming bugs;
            # log + skip rather than abort the run).
            try:
                row = TokenUsageRow(
                    ts=ts,
                    run_id=self._run_id or "unbound",
                    run_name=self._run_name or "unbound",
                    iter=self._iter,
                    label=label,
                    model=model_name,
                    served_model=served_model,
                    provider=provider,
                    tokens=tokens,
                    chars=chars,
                    components=components or {},
                    extra=extra or {},
                    **token_unit_fields(),
                )
            except ValidationError as ve:
                print(
                    f"[LLMBridge._record_usage] schema validation failed for label={label!r}: {ve}",
                    file=sys.stderr,
                    flush=True,
                )
                return

            # Append + explicit flush (per concurrency directive).
            # Transient OSError on append (e.g. ENOSPC mid-write) is
            # logged + swallowed — structural writability was verified
            # in _validate_pre_write_locked above, so any error here is
            # a transient I/O issue and shouldn't tank the run.
            try:
                with open(self._token_usage_path, "a", buffering=1) as f:
                    f.write(row.model_dump_json() + "\n")
                    f.flush()
            except OSError as oe:
                print(
                    f"[LLMBridge._record_usage] append failed for {self._token_usage_path}: {oe}",
                    file=sys.stderr,
                    flush=True,
                )
                return

            # Update tracking state (success path only).
            if self._iter is not None:
                self._last_logged_iter = self._iter
            self._last_ts = ts

    def _chat_json(
        self,
        client: OpenAI | PydanticClient,
        model_name: str,
        system_prompt: str,
        user_prompt: str,
        *,
        label: str = "unlabeled",
        provider: str | None = None,
        components: dict[str, int] | None = None,
    ) -> dict:
        """
        Internal helper: send a system+user prompt through a specific client
        to a specific model, and return the parsed JSON response.

        Used by ``generate()`` (which always uses ``self.client`` and
        ``self.model_name``) and by ``reflect()`` (which uses
        ``self.reflect_client`` and ``self.reflect_model_name`` so callers
        can route the reflector to a cheaper/faster/different-quota model on
        the same OR a different provider than the main planner).

        The client and model are passed as explicit arguments so the helper
        is fully decoupled from any per-method state — easy to mock and easy
        to extend with future per-method routing.
        """
        # Content-level retry loop. HTTP-level transients (429/5xx/connection/
        # timeout) are handled inside _call_with_retry. This outer loop handles
        # the orthogonal failure mode where the API returns HTTP 200 but the
        # body is empty / non-JSON / wrong top-level type — observed with
        # deepseek-v4-pro on long structured prompts. Bounded so genuinely
        # malformed contracts surface promptly.
        #
        # Per-attempt telemetry (Phase 1, Commit 1): every attempt that
        # successfully returns from _call_with_retry produces one row in
        # token_usage.jsonl, regardless of whether the JSON parses. The row
        # carries extra={"attempt": N, "status": "ok"|"json_decode_error"|
        # "empty_content"|"wrong_type"} so content-retry cost is visible.
        # Provider defaults to self.provider for the main client, falls back
        # to self.reflect_provider when the reflect client is in use.
        if provider is None:
            provider = self.reflect_provider if client is self.reflect_client else self.provider
        # The reflector has a dedicated fixed call-site label; selecting here
        # preserves the established _chat_json override contract for stubs.
        effort = (
            self.reflect_reasoning_effort if label == "tuner.reflector" else self.reasoning_effort
        )
        record_usage = partial(
            self._record_usage,
            label=label,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            model_name=model_name,
            provider=provider,
            components=components,
        )
        last_text = ""
        last_err_label = ""
        retry_options = {}
        if label == "tuner.reflector" and getattr(self, "reflect_retry_policy", None) is not None:
            retry_options["retry_policy"] = self.reflect_retry_policy
        wait = self._CONTENT_RETRY_INITIAL_WAIT
        for attempt in range(self._CONTENT_RETRY_BUDGET + 1):
            response = self._call_with_retry(
                lambda: self._create_completion(
                    client,
                    reasoning_effort=effort,
                    model=model_name,
                    messages=[
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_prompt},
                    ],
                    response_format={"type": "json_object"},
                    **(
                        {"max_completion_tokens": cap}
                        if (
                            cap := (
                                getattr(self, "reflect_max_output_tokens", None)
                                if label == "tuner.reflector"
                                else getattr(self, "max_output_tokens", None)
                            )
                        )
                        is not None
                        else {}
                    ),
                ),
                label="_chat_json",
                on_late_response=lambda response, attempt=attempt: record_usage(
                    response=response, extra={"attempt": attempt, "status": "deadline_exceeded"}
                ),
                on_failed_response=lambda response, attempt=attempt: record_usage(
                    response=response, extra={"attempt": attempt}
                ),
                **retry_options,
            )
            response = finish_background(
                response,
                label=label,
                attempt=attempt,
                model_name=model_name,
                provider=provider,
                record_usage=record_usage,
                emit_marker=self.emit_marker,
            )
            raw = response.choices[0].message.content or ""
            text = self._sanitize_json_text(raw.strip())
            last_text = text

            # Determine attempt status before recording so each row carries
            # an honest status field. Decode is repeated below in the
            # success branch — the first decode here is consulted only for
            # status classification; the second is the source of truth for
            # the returned object.
            decoded = None
            end_idx = None
            attempt_status: str
            if not text:
                attempt_status = "empty_content"
                last_err_label = "empty_content"
            else:
                try:
                    decoded, end_idx = json.JSONDecoder().raw_decode(text)
                except json.JSONDecodeError as e:
                    attempt_status = "json_decode_error"
                    last_err_label = f"json_decode_error: {e.msg}"
                    decoded = None
                else:
                    if not isinstance(decoded, (dict, list)):
                        attempt_status = "wrong_type"
                        last_err_label = f"wrong_type: decoded to {type(decoded).__name__}"
                        decoded = None
                    else:
                        attempt_status = "ok"

            # Record one row per attempt, including content-retry failures.
            # No-op when run context is unset (Commit 2 wires the setter).
            record_usage(
                response=response,
                extra={"attempt": attempt, "status": attempt_status},
            )

            validate_completion(response)
            if attempt_status == "ok":
                trailing = text[end_idx:].strip()
                if trailing:
                    print(
                        f"[LLMBridge._chat_json] Discarded {len(trailing)} chars of "
                        f"trailing data after valid JSON (model={model_name}).",
                        flush=True,
                    )
                # Type-system proof: ``attempt_status == "ok"`` is set
                # exclusively in the ``isinstance(decoded, (dict, list))``
                # branch above (L1332-1337), so ``decoded`` is provably
                # ``dict | list`` here. The assert restates the invariant
                # for pyright; it cannot fire at runtime under the existing
                # code flow.
                #
                # The trailing ``cast(dict, decoded)`` is a deliberate
                # type-lie that quarantines a long-standing contract
                # mismatch: the signature says ``-> dict`` but the runtime
                # explicitly accepts top-level JSON arrays (the ``list``
                # branch at L1332). Widening the signature would propagate
                # the union into every downstream caller of ``generate()``
                # / ``reflect()`` and create new errors. Identity at
                # runtime — ``decoded`` is returned verbatim, so lists
                # still flow through untouched.
                assert isinstance(decoded, (dict, list))
                return cast(dict, decoded)

            # Content-level failure — retry if budget remains.
            if attempt < self._CONTENT_RETRY_BUDGET:
                print(
                    f"[LLMBridge._chat_json] Content-level retry "
                    f"{attempt + 1}/{self._CONTENT_RETRY_BUDGET} (model={model_name}, "
                    f"err={last_err_label}, body_preview={last_text[:80]!r}); "
                    f"sleeping {wait}s.",
                    flush=True,
                )
                deadline_sleep(wait, "llm.retry")
                wait = min(wait * 2, self._CONTENT_RETRY_MAX_WAIT)

        # Budget exhausted — raise the same ValueError shape callers expect.
        print(
            f"[LLMBridge._chat_json] Failed to parse JSON from model={model_name} "
            f"after {self._CONTENT_RETRY_BUDGET + 1} attempts (last_err={last_err_label}): "
            f"{last_text[:200]}",
            flush=True,
        )
        raise ValueError(
            f"Model response was not valid JSON after "
            f"{self._CONTENT_RETRY_BUDGET + 1} attempts. Return ONLY a raw JSON object. "
            f"Last response started with: {last_text[:200]}"
        )

    # Sentinel used by the public-method `label` kwargs. Calls that pass
    # the default "unlabeled" emit a one-line warning to stderr so a
    # missed label site is visible without aborting the run. Production
    # call sites are labeled in Commit 3 (proposer, interp, validator);
    # internal sites (plan / reflect) are labeled in this commit.
    _DEFAULT_LABEL = "unlabeled"

    def _warn_default_label(self, method_name: str) -> None:
        """Print a one-line stderr warning when label= falls to the default."""
        print(
            f"[LLMBridge.{method_name}] WARNING: called without label= kwarg "
            f"(label fell back to {self._DEFAULT_LABEL!r}). Pass an explicit "
            f"label per docs/audit_and_optimize_token_usage_and_growth.md §1.5.",
            file=sys.stderr,
            flush=True,
        )

    def generate(
        self,
        system_prompt: str,
        user_prompt: str,
        *,
        label: str = _DEFAULT_LABEL,
        components: dict[str, int] | None = None,
    ) -> dict:
        """
        Call the main LLM (``self.client`` + ``self.model_name``) with a
        system prompt and a user prompt, return a JSON dict.

        Uses ``response_format={"type": "json_object"}`` via the unified
        OpenAI-compatible ``chat.completions.create`` endpoint for all providers.

        Args:
            system_prompt: System role content.
            user_prompt:   User role content.
            label:         Stable call-site identifier (see §1.5). Defaults
                           to ``"unlabeled"`` to keep legacy callers working;
                           a one-line warning is emitted to stderr until
                           every site is labeled (Commit 3).
            components:    Pre-merge char-count breakdown for proposer call
                           sites (see §1.3 / ``_audit_proposer_components``).
                           ``None`` for non-proposer calls — stored as an
                           empty dict on the row.
        """
        if label == self._DEFAULT_LABEL:
            self._warn_default_label("generate")
        return self._chat_json(
            self.client,
            self.model_name,
            system_prompt,
            user_prompt,
            label=label,
            provider=self.provider,
            components=components,
        )

    def generate_text(
        self,
        system_prompt: str,
        user_prompt: str,
        *,
        label: str = _DEFAULT_LABEL,
        components: dict[str, int] | None = None,
    ) -> str:
        """
        Call the LLM with a system prompt and user prompt, return plain text.

        Used for free-form reasoning steps where JSON mode would constrain
        output quality. ``label`` is captured into the per-call telemetry row.
        ``components`` carries the optional pre-merge char-count breakdown
        from ``_audit_proposer_components`` (proposer text-mode stages only).
        """
        if label == self._DEFAULT_LABEL:
            self._warn_default_label("generate_text")
        record_usage = partial(
            self._record_usage,
            label=label,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            model_name=self.model_name,
            provider=self.provider,
            components=components,
        )
        response = self._call_with_retry(
            lambda: self._create_completion(
                self.client,
                reasoning_effort=self.reasoning_effort,
                **(
                    {"max_completion_tokens": self.max_output_tokens}
                    if getattr(self, "max_output_tokens", None) is not None
                    else {}
                ),
                model=self.model_name,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
            ),
            label="generate_text",
            on_late_response=lambda response: record_usage(
                response=response, extra={"attempt": 0, "status": "deadline_exceeded"}
            ),
            on_failed_response=lambda response: record_usage(
                response=response, extra={"attempt": 0}
            ),
        )
        response = finish_background(
            response,
            label=label,
            attempt=0,
            model_name=self.model_name,
            provider=self.provider,
            record_usage=record_usage,
            emit_marker=self.emit_marker,
        )
        # Telemetry: one row per successful API response. Plain-text mode
        # has no content-retry, so attempt is always 0 and status "ok".
        record_usage(
            response=response,
            extra={"attempt": 0, "status": "ok"},
        )
        validate_completion(response)
        # Pure type-system shim. ``message.content`` is ``Optional[str]``
        # per the OpenAI SDK; an ``AttributeError`` on a ``None`` payload
        # is the *intended* fail-fast signal that the workflow-level
        # ``except Exception`` envelope (model_exploration.py L1211) uses
        # to mark the proposer/implementor attempt failed and retry with
        # a fresh proposal. Catching it locally would feed an empty string
        # downstream and starve that retry signal — see Phase 2b envelope
        # audit. Cast preserves the existing crash behavior verbatim.
        return cast(str, response.choices[0].message.content).strip()

    def tool_call(
        self,
        system_prompt: str,
        user_prompt: str,
        tools: list[dict[str, Any]],
        *,
        label: str = _DEFAULT_LABEL,
        components: dict[str, int] | None = None,
    ) -> ToolCallResult:
        """
        Ask the LLM to select a tool and provide arguments.

        Uses the OpenAI ``tools`` parameter so the model is structurally
        constrained to emit a valid tool call — no free-form JSON parsing.

        Args:
            system_prompt: System-level instruction for the LLM.
            user_prompt:   The user message describing the goal or context.
            tools:         List of OpenAI-format tool definitions.  Typically
                           built via ``SkillSpec.to_openai_tool()``.
            label:         Stable call-site identifier (see §1.5).

        Returns:
            A ``ToolCallResult`` with the chosen tool name, parsed arguments
            dict, and the API's call ID.

        Raises:
            ValueError: If SDK admission refuses the response: incomplete finish,
                        missing/multiple response choices or calls, non-function/undeclared call,
                        missing call ID, refusal, or incomplete/non-object JSON.
            APIError: If Direct API admission refuses a normalized response, or
                      provider transport fails under the existing retry budget.
            ExecutionDeadlineExceeded: If the continuing execution deadline expires.
        """
        if label == self._DEFAULT_LABEL:
            self._warn_default_label("tool_call")
        record_usage = partial(
            self._record_usage,
            label=label,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            model_name=self.model_name,
            provider=self.provider,
            components=components,
        )
        response = self._call_with_retry(
            lambda: self._create_completion(
                self.client,
                reasoning_effort=self.reasoning_effort,
                **(
                    {"max_completion_tokens": self.max_output_tokens}
                    if getattr(self, "max_output_tokens", None) is not None
                    else {}
                ),
                model=self.model_name,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                # ``tools`` enters as ``list[dict[str, Any]]`` (built by
                # ``SkillSpec.to_openai_tool``); the SDK signature wants
                # ``Iterable[ChatCompletionToolUnionParam]``. Cast is a
                # pure type-system shim — no runtime change.
                tools=cast(Any, tools),
                tool_choice="auto",
            ),
            label="tool_call",
            on_late_response=lambda response: record_usage(
                response=response, extra={"attempt": 0, "status": "deadline_exceeded"}
            ),
            on_failed_response=lambda response: record_usage(
                response=response, extra={"attempt": 0}
            ),
        )
        response = finish_background(
            response,
            label=label,
            attempt=0,
            model_name=self.model_name,
            provider=self.provider,
            record_usage=record_usage,
            emit_marker=self.emit_marker,
        )

        # Account even an empty or ambiguous envelope before admission rejects it.
        has_calls = bool(response.choices and response.choices[0].message.tool_calls)
        record_usage(
            response=response,
            extra={"attempt": 0, "status": "ok" if has_calls else "no_tool_call"},
        )
        validate_completion(response)
        name, arguments, call_id = admit_tool_response(response, tools)
        return ToolCallResult(name=name, arguments=arguments, call_id=call_id)


# ---------------------------------------------------------------------------
# StubLLMBridge — stateless generative stub (Commit 4.4 Stage 2 / PR-B B2)
#
# Drop-in LLMBridge replacement for 0-cost chain smokes. Returns deterministic,
# schema-valid synthetic responses for every production label without any
# HTTP call. Selected via Stage 3 CLI flags (`--is_pseudo_llm`); dormant in
# production until then.
#
# Design contract (see docs/audit_and_optimize_token_usage_and_growth.md
# §8 Commit 4.4):
#   * Inherits `set_run_context`, `emit_marker`, `_validate_pre_write_locked`,
#     and the run-context state machine — the test harness watches
#     `token_usage.jsonl` flush + skip markers exactly as for the real bridge.
#   * Overrides `_record_usage` to a no-op so synthetic calls never pollute
#     production telemetry with zero-token rows (defensive — synthesise paths
#     do not call `_record_usage` either, but the override is the contract).
#   * Skips `OpenAI()` construction in `__init__` so the stub works with no
#     API key and no network.
#   * Overrides `_chat_json` (catches `generate` + `reflect` JSON paths),
#     `generate_text`, and `tool_call`.
#   * Each label dispatches through `_SYNTH_HANDLERS_JSON` /
#     `_SYNTH_HANDLERS_TEXT`. Unknown labels raise `NotImplementedError`
#     instead of silently returning something — drift is loud.
#
# B2a covers 5 labels (tuner.{planner,reflector} +
# interpretation.{per_model, synthesis, dedup}); B2b adds 9 more
# (proposer.{legacy_reasoning, legacy_commit, comparison,
# causal_reasoning, proposing} + implementor.{reasoning, code, repair}
# + validator.code_review). Total: 14 cognitive labels.
# ---------------------------------------------------------------------------
class StubLLMBridge(LLMBridge):
    """Generative stub LLMBridge for 0-cost chain smokes.

    Returns deterministic, schema-valid synthetic responses for every label
    without HTTP calls. Selected by the Stage 3 chain-runner factory when
    ``--is_pseudo_llm`` is passed; dormant otherwise.

    Public surface mirrors :class:`LLMBridge` so downstream nodes do not
    need to know which bridge is wired:
      * ``set_run_context`` / ``emit_marker`` are inherited as-is (the
        run-context state machine and skip-marker emission are shared
        behaviour the smoke harness depends on).
      * ``generate`` / ``plan`` / ``reflect`` are inherited; they call into
        ``_chat_json`` which is overridden.
      * ``generate_text`` / ``tool_call`` / ``_chat_json`` are overridden.
      * ``_record_usage`` is overridden to a no-op so synthetic calls never
        write zero-token rows to ``token_usage.jsonl``.

    Cross-stub coupling: ``_synth_stub_model_name(iter, slot)`` is the
    single source of truth for the plugin slug — ``tuner.planner`` (here)
    and ``proposer.proposing`` / ``implementor.code`` (B2b) all derive
    their model_name from it so the chain's training step finds the same
    plugin file.
    """

    # --- Dispatch tables (label -> method-name) --------------------------
    # Keyed by string method names rather than method objects so the dict
    # can sit in the class body without forward-referencing each method.
    _SYNTH_HANDLERS_JSON: ClassVar[dict[str, str]] = {
        # B2a — tuner + interpretation
        "tuner.planner": "_synth_tuner_planner",
        "tuner.reflector": "_synth_tuner_reflector",
        "interpretation.per_model": "_synth_interpretation_per_model",
        "interpretation.synthesis": "_synth_interpretation_synthesis",
        "interpretation.dedup": "_synth_interpretation_dedup",
        # B2b — proposer (4 of 5: the 5th, legacy_reasoning, is text)
        "proposer.legacy_commit": "_synth_proposer_legacy_commit",
        "proposer.comparison": "_synth_proposer_comparison",
        "proposer.causal_reasoning": "_synth_proposer_causal_reasoning",
        "proposer.proposing": "_synth_proposer_proposing",
        # B2b — implementor (2 of 3: reasoning is text)
        "implementor.code": "_synth_implementor_code",
        "implementor.repair": "_synth_implementor_repair",
        # B2b — validator
        "validator.code_review": "_synth_validator_code_review",
    }
    _SYNTH_HANDLERS_TEXT: ClassVar[dict[str, str]] = {
        # B2b — proposer + implementor free-text labels
        "proposer.legacy_reasoning": "_synth_proposer_legacy_reasoning",
        "implementor.reasoning": "_synth_implementor_reasoning",
    }

    def __init__(
        self,
        *,
        provider: str | None = None,
        model_id: str | None = None,
        reflect_provider: str | None = None,
        reflect_model_id: str | None = None,
        reasoning_effort: str | None = None,
        reflect_reasoning_effort: str | None = None,
        max_retries: int | None = 0,
        reflect_retry_policy: RetryPolicy | None = None,
        max_output_tokens: int | None = None,
        reflect_max_output_tokens: int | None = None,
        transport: PydanticTransportConfig | None = None,
        reflect_transport: PydanticTransportConfig | None = None,
    ):
        """Initialise stub bridge state without any OpenAI client.

        Deliberately does NOT call ``super().__init__()``: the parent
        constructor instantiates ``OpenAI()`` clients which need an API
        key and (for the gemini default) hit the network during list_models
        probes. The stub bridge has neither; it sets only the state that
        the inherited ``set_run_context`` / ``emit_marker`` /
        ``_validate_pre_write_locked`` paths require.

        Args:
            provider, model_id, reflect_provider, reflect_model_id:
                Accepted for call-shape parity with ``LLMBridge`` so
                every agent's ``self._bridge_factory(provider=..., ...)``
                call works without an isinstance check. Values are
                **ignored** — the stub is a single black-box and hard-codes
                its own identity (``self.provider = "stub"``,
                ``self.model_name = "stub_model"``). See call sites in
                ``nodes/result_interpretation_agent.py``,
                ``nodes/ml_model_proposal_agent.py``,
                ``nodes/ml_model_implementor.py``,
                ``nodes/ml_code_validator_agent.py``, and
                ``nodes/ml_hyperparameter_tune_agent.py`` (the last passes
                the two extra ``reflect_*`` kwargs).
            max_retries: Honoured for API-shape parity only — no HTTP calls
                         are made, so the value is unused. Defaults to ``0``
                         (clearer than ``None`` for "no retries needed").
            max_output_tokens, reflect_max_output_tokens, transport, reflect_transport:
                Route options a workflow profile may forward; accepted for
                call-shape parity. The stub sends no request, but a background
                transport still applies its window admission, so a pseudo run
                catches a deadline shorter than the configured window.

        Brake-stress hook (Stage 4 / Commit 4.6): the env var
        ``SIDERIUS_STUB_FORCE_CRASH=1`` flips ``self._force_crash`` to
        True at construction. The three entry-point overrides
        (``_chat_json`` / ``generate_text`` / ``tool_call``) then raise
        ``RuntimeError`` on every invocation, simulating an LLM-pipeline
        crash so the consecutive-iter failure brake can be stress-tested
        end-to-end without burning real tokens. ``_record_usage`` is
        intentionally NOT hooked — telemetry must finalize during a
        forced crash. Production callers never set this env var.
        """
        load_dotenv()
        self.provider: str = "stub"
        self.model_name: str | None = "stub_model"
        self.api_key: str | None = None
        self.max_retries: int | None = max_retries
        self.reflect_retry_policy = reflect_retry_policy

        # Reflect-side mirror — same provider/model so cross-provider
        # routing is a no-op in stub mode.
        self.reflect_provider: str = "stub"
        self.reflect_model_name: str | None = "stub_model"

        # No OpenAI clients. Both attributes exist so any inherited code
        # that grabs `self.client` / `self.reflect_client` fails fast
        # (NoneType attribute access) instead of silently masking a bug.
        self.client = None
        self.reflect_client = None
        self._stub_background = {
            "main": transport.background if transport is not None else None,
            "tuner.reflector": (
                reflect_transport.background if reflect_transport is not None else None
            ),
        }

        # --- Run-context state (mirrors LLMBridge.__init__) ---
        self._token_usage_path: Path | None = None
        self._iter: int | None = None
        self._run_id: str | None = None
        self._run_name: str | None = None

        # --- Setter Safety Protocol state (mirrors LLMBridge.__init__) ---
        self._lock = threading.Lock()
        self._set_at_ts: str | None = None
        self._first_row_run_id_cache: str | None = None
        self._last_logged_iter: int | None = None
        self._last_ts: str | None = None

        # --- Brake-stress hook (Stage 4 / Commit 4.6) ---
        # Captured once at __init__ time; the brake-stress scenario uses a
        # fixed env var across the whole process lifetime. Exact-match on
        # "1" so that "", "0", "true", "yes" all stay off — only the
        # explicit operator-set value triggers the simulated crash.
        self._force_crash: bool = os.environ.get("SIDERIUS_STUB_FORCE_CRASH") == "1"

    # ------------------------------------------------------------------
    # Telemetry: synthetic calls never write per-call rows.
    # ------------------------------------------------------------------
    def _record_usage(self, **_kwargs) -> None:
        """No-op: synthetic responses must not appear in token_usage.jsonl.

        The synth paths below never call ``_record_usage`` directly, so
        this override is defence-in-depth — it guarantees that any future
        code path on ``StubLLMBridge`` (or any inherited helper that
        reaches the writer) cannot leak zero-token rows into a real run's
        audit log. ``emit_marker`` is intentionally left inherited so the
        Stability-Filter-skipped markers continue to flow.
        """
        return

    # ------------------------------------------------------------------
    # Dispatch helpers — one per response type.
    # ------------------------------------------------------------------
    def _synthesise_json(self, label: str) -> dict:
        """Return a JSON-mode synthetic response for ``label``."""
        handler_name = self._SYNTH_HANDLERS_JSON.get(label)
        if handler_name is None:
            raise NotImplementedError(
                f"StubLLMBridge: no JSON synthesiser registered for "
                f"label={label!r}. Known JSON labels: "
                f"{sorted(self._SYNTH_HANDLERS_JSON)}."
            )
        return getattr(self, handler_name)()

    def _synthesise_text(self, label: str) -> str:
        """Return a text-mode synthetic response for ``label``."""
        handler_name = self._SYNTH_HANDLERS_TEXT.get(label)
        if handler_name is None:
            raise NotImplementedError(
                f"StubLLMBridge: no text synthesiser registered for "
                f"label={label!r}. Known text labels: "
                f"{sorted(self._SYNTH_HANDLERS_TEXT)}."
            )
        return getattr(self, handler_name)()

    # ------------------------------------------------------------------
    # Brake-stress hook (Stage 4 / Commit 4.6).
    # ------------------------------------------------------------------
    def _maybe_crash(self, label: str) -> None:
        """Raise ``RuntimeError`` if ``SIDERIUS_STUB_FORCE_CRASH=1`` was set
        at __init__ time. No-op otherwise.

        Called from the top of every entry-point override so a forced
        crash propagates up through the agent layer, out of the workflow,
        into the bare-except handler in ``run_one_iteration.main()`` —
        which calls ``write_manifest(..., crashed=True)`` and exits 1.
        Three such iters in a row trip the consecutive-failure brake.
        """
        if self._force_crash:
            raise RuntimeError(
                f"StubLLMBridge[force_crash]: simulated pipeline crash "
                f"on label={label!r} for brake-stress (Commit 4.6)."
            )

    def _admit_stub_background(self, label: str) -> None:
        """Apply the real background window admission; the stub submits nothing."""
        background = self._stub_background.get(label, self._stub_background["main"])
        if background is not None:
            admit_window(background, model_id=f"{self.model_name}")

    # ------------------------------------------------------------------
    # Entry-point overrides.
    # ------------------------------------------------------------------
    def _chat_json(
        self,
        client: Any,
        model_name: str,
        system_prompt: str,
        user_prompt: str,
        *,
        label: str = LLMBridge._DEFAULT_LABEL,
        provider: str | None = None,
        components: dict[str, int] | None = None,
    ) -> dict:
        """Bypass HTTP; dispatch to the JSON synthesiser registered for ``label``.

        Catches every JSON-mode call: ``generate`` (inherited, calls
        ``self._chat_json``), ``plan`` (inherited, calls ``self.generate``),
        and ``reflect`` (inherited, calls ``self._chat_json`` directly with
        the reflect client/model). The ``client`` / ``model_name`` /
        ``provider`` / ``components`` args are accepted for signature
        parity but ignored — synthesis is purely label-driven.
        """
        self._maybe_crash(label)
        self._admit_stub_background(label)
        if label == self._DEFAULT_LABEL:
            self._warn_default_label("_chat_json")
        return self._synthesise_json(label)

    def generate_text(
        self,
        system_prompt: str,
        user_prompt: str,
        *,
        label: str = LLMBridge._DEFAULT_LABEL,
        components: dict[str, int] | None = None,
    ) -> str:
        """Bypass HTTP; dispatch to the text synthesiser registered for ``label``."""
        self._maybe_crash(label)
        self._admit_stub_background(label)
        if label == self._DEFAULT_LABEL:
            self._warn_default_label("generate_text")
        return self._synthesise_text(label)

    def tool_call(
        self,
        system_prompt: str,
        user_prompt: str,
        tools: list[dict[str, Any]],
        *,
        label: str = LLMBridge._DEFAULT_LABEL,
        components: dict[str, int] | None = None,
    ) -> ToolCallResult:
        """Loud refusal — no production label currently routes through ``tool_call``.

        ``validator.code_review`` was suspected to use ``tool_call`` but
        actually calls ``generate`` (verified at
        ``nodes/ml_code_validator_agent.py:544``). If a future label adds
        a tool-call site, register it on a new ``_SYNTH_HANDLERS_TOOL``
        dispatch table rather than silently returning a sentinel.
        """
        self._maybe_crash(label)
        self._admit_stub_background(label)
        raise NotImplementedError(
            f"StubLLMBridge.tool_call() has no synthesiser for label={label!r}. "
            f"No production label routes through tool_call() today. If a new "
            f"site is added, extend StubLLMBridge with a tool-call dispatch "
            f"table; do not silently return a sentinel ToolCallResult."
        )

    # ==================================================================
    # B2a synthesisers: tuner (2) + interpretation (3)
    # ==================================================================

    def _synth_tuner_planner(self) -> dict:
        """Return an ``ExperimentPlan``-validatable dict with stub hyperparameters.

        Uses ``_synth_stub_model_name(iter, "a")`` for ``model_type`` so the
        slug matches what proposer.proposing / implementor.code will return
        in B2b — the chain's training step then finds
        ``agent_generated/models/{slug}.py`` where the implementor wrote it.

        Keys use the LLM-facing aliases (``model_config`` / ``train_config`` /
        ``loss_config``) — Pydantic's ``populate_by_name=True`` accepts both
        these and the Python field names (``model_cfg`` etc.).
        """
        iter_idx = self._iter if self._iter is not None else 0
        return {
            "model_type": _synth_stub_model_name(iter_idx, "a"),
            "hypothesis": "Stub planner: no-op verdict; the "
            "chain proceeds with default trial mode.",
            "reasoning": "Stub mode — no real planning; minimal viable hyperparameters returned.",
            "model_config": {},
            "train_config": {"epochs": 1, "batch_size": 1, "lr": 1e-3},
            "loss_config": {"loss_type": _bound_stub_semantics().loss_type},
            "is_trial": True,
            "trial_strategy": "snapshot",
            "trial_portion": 0.02,
            "target_files": [],
            "train_portion": 0.1,
            "eval_strategy": "snapshot",
            "eval_portion": 0.02,
            "train_validation_align": True,
        }

    def _synth_tuner_reflector(self) -> dict:
        """Return the four reflector keys consumed by the tuner agent.

        See ``nodes/ml_hyperparameter_tune_agent.py`` ``reflection.get(...)``
        callsites and ``agent/prompts.py`` REFLECTOR_PROMPT output schema.
        """
        return {
            "conclusion": "Stub reflector: neutral verdict — chain continues.",
            "key_factor": "(none — stub mode)",
            "discovery": "(none — stub mode)",
            "memory_update": "Continue with default plan; stub mode in effect.",
        }

    def _synth_interpretation_per_model(self) -> dict:
        """Return all 8 fields specified by ``PER_MODEL_SYSTEM_PROMPT``.

        Every key is required so the Knowledge Accumulator's downstream
        merge/compress paths (``model_knowledge_cache``,
        ``compress_model_summary``) find non-empty values. See
        ``nodes/result_interpretation_agent.py`` PER_MODEL_SYSTEM_PROMPT
        for the full contract.
        """
        return {
            "key_findings": ["Stub: no real findings."],
            "bottlenecks": ["Stub: no real bottlenecks."],
            "best_config_analysis": "Stub: no analysis performed.",
            "score_trend": "Stub: no trend computed.",
            "per_file_analysis": "Stub: no per-file analysis.",
            "data_sensitivity": "Stub: no data-sensitivity analysis.",
            "efficiency_assessment": "Stub: no efficiency analysis.",
            "strategy_assessment": "Stub: no strategy analysis.",
        }

    def _synth_interpretation_synthesis(self) -> dict:
        """Return all 5 fields specified by ``SYNTHESIS_SYSTEM_PROMPT``.

        The synthesis callsite reads only ``key_findings`` / ``bottlenecks`` /
        ``take_home_message``, but the prompt asks for 5 fields; we provide
        the full set so a future consumer that reads the extra two fields
        finds non-empty values.
        """
        return {
            "key_findings": ["Stub: no real cross-model findings."],
            "bottlenecks": ["Stub: no real cross-model bottlenecks."],
            "per_file_comparison": "Stub: no per-file comparison.",
            "efficiency_comparison": "Stub: no efficiency comparison.",
            "take_home_message": "Stub mode — no real synthesis performed.",
        }

    def _synth_interpretation_dedup(self) -> dict:
        """Return ``is_duplicate=False`` so the dedup pass keeps every term.

        See ``DEDUP_SYSTEM_PROMPT`` and the callsite at
        ``nodes/result_interpretation_agent.py:1311`` which reads
        ``is_duplicate`` / ``duplicate_of`` / ``rationale``.
        """
        return {
            "is_duplicate": False,
            "duplicate_of": None,
            "rationale": "Stub: not a duplicate (default verdict).",
        }

    # ==================================================================
    # B2b synthesisers: proposer (5) + implementor (3) + validator (1)
    # ==================================================================
    # The cross-stub model_name contract is: proposer.{legacy_commit,
    # proposing} and tuner.planner (B2a) all derive from
    # ``_synth_stub_model_name(self._iter or 0, "a")``. implementor.code
    # then writes its plugin to ``agent_generated/models/{slug}.py``,
    # and the tuner's planner config targets the same slug. Drift here
    # crashes the chain on ``ImportError`` mid-iter.

    def _synth_proposer_legacy_reasoning(self) -> str:
        """Free-text reasoning for the legacy 2-call proposer path.

        See ``nodes/ml_model_proposal_agent.py:922`` — the caller only
        checks ``len(reasoning)``; any non-empty string suffices.
        """
        return _bound_stub_semantics().proposer_reasoning

    def _synth_proposer_legacy_commit(self) -> dict:
        """``ProposalOutput``-validatable dict for the legacy 2-call commit path.

        See the call at ``nodes/ml_model_proposal_agent.py:955``: the
        agent reads model_name / model_description /
        mathematical_definition / motivation / expert_advice /
        baseline_config / parameter_count_estimate from this dict and
        passes them to ``ProposalOutput.model_validate(...)``.
        """
        iter_idx = self._iter if self._iter is not None else 0
        semantics = _bound_stub_semantics()
        return {
            "model_name": _synth_stub_model_name(iter_idx, "a"),
            "output_type": semantics.output_type,
            "model_description": semantics.model_description,
            "mathematical_definition": semantics.mathematical_definition,
            "motivation": semantics.motivation,
            "expert_advice": _stub_expert_advice_dict(semantics),
            "baseline_config": _stub_baseline_config_dict(semantics),
            "parameter_count_estimate": 4096,
        }

    def _synth_proposer_comparison(self) -> dict:
        """Stage-1 output for the 3-stage pipeline.

        Comparison's dict is read at lines 1273+1278 of the proposer
        for ``proposed_vocab_links`` and ``proposed_vocab_candidates``;
        both default to empty so downstream stages degenerate cleanly.
        The dict is also rendered into causal_reasoning's user prompt
        via ``_render_stage_user_prompt(accumulated)`` — empty-but-
        typed fields render as harmless placeholders.
        """
        return {
            "comparative_analysis": [],
            "sota_model_type": "stub_arch",
            "sota_score": -2.5,
            "sota_mechanism": f"Stub: {_bound_stub_semantics().mechanism}.",
            "proposed_vocab_links": [],
            "proposed_vocab_candidates": [],
        }

    def _synth_proposer_causal_reasoning(self) -> dict:
        """Stage-2 output. ``falsifiable_prediction`` MUST clear the boldness gate.

        ``boldness = abs(predicted - current) / max(abs(current), 1e-6)``.
        With ``current=1.0`` and ``predicted=2.0`` the boldness is
        ``1.0`` — well above the default ``policy.minimum_boldness=0.05``
        floor. The Pydantic ``predicted_value != current_value``
        validator is also satisfied. See ``FalsifiablePrediction`` at
        ``agent/schemas/proposal.py:32`` and the boldness retry at
        ``nodes/ml_model_proposal_agent.py:1194``.
        """
        return {
            "causal_hypothesis": (
                f"Stub: a {_bound_stub_semantics().mechanism} should produce "
                "some signal; the chain's wiring is the real test surface, "
                "not the architecture."
            ),
            "proposed_change": "Stub: no change vs SOTA — stub baseline.",
            "inherited_components": [],
            "falsifiable_prediction": {
                "metric": "denoising_score",
                "current_value": 1.0,
                "predicted_value": 2.0,
                "threshold_for_refutation": 0.5,
                "rationale": "Stub bridge synthetic prediction.",
            },
            "predicted_failure_modes": ["Stub mode: failure modes not predicted."],
            "proposed_vocab_links": [],
            "proposed_vocab_candidates": [],
            "source_refs": [],
        }

    def _synth_proposer_proposing(self) -> dict:
        """Stage-3 / final output. ``ProposalOutput`` contract — same as legacy_commit.

        ``model_name`` from ``_synth_stub_model_name(self._iter or 0, "a")``
        matches both ``tuner.planner`` (B2a) and ``implementor.code``;
        the chain's plugin filename / config target / module import
        all resolve to the same slug.
        """
        iter_idx = self._iter if self._iter is not None else 0
        semantics = _bound_stub_semantics()
        return {
            "model_name": _synth_stub_model_name(iter_idx, "a"),
            "output_type": semantics.output_type,
            "model_description": semantics.model_description,
            "mathematical_definition": semantics.mathematical_definition,
            "motivation": semantics.motivation,
            "expert_advice": _stub_expert_advice_dict(semantics),
            "baseline_config": _stub_baseline_config_dict(semantics),
            "memo_consistency_notes": [],
            "parameter_count_estimate": 4096,
        }

    def _synth_implementor_reasoning(self) -> str:
        """Free-text reasoning for ``implementor.reasoning``.

        See ``nodes/ml_model_implementor.py:755`` — only
        ``len(reasoning)`` is logged; any non-empty string suffices.
        """
        return _bound_stub_semantics().implementor_reasoning

    def _synth_implementor_code(self) -> dict:
        """Build pseudo snippets from the same bound contract as candidate checks."""
        return dict(stub_model_code(bound_stub_contract()))

    def _synth_implementor_repair(self) -> dict:
        """Identical payload to ``implementor.code``.

        Under stub training the validator gate passes on the first
        attempt, so this label is never invoked end-to-end. Registering
        it here means a future code path that triggers the repair loop
        cannot crash with ``NotImplementedError``.
        """
        return self._synth_implementor_code()

    def _synth_validator_code_review(self) -> dict:
        """``LLMCodeReview``-validatable dict that approves the plugin.

        See ``LLMCodeReview`` at ``agent/schemas/validator.py:21``.
        ``passed=True`` lets the smoke chain advance past the
        validator gate into the tuner.
        """
        return {
            "spec_alignment": True,
            "trainability_concerns": [],
            "implementation_issues": [],
            "passed": True,
            "notes": "Stub validator approval.",
        }
