"""Agent factory — one DeepAgent with evaluation and live MCP modes.

Public API: :func:`create_home_energy_agent`. The mode is fixed once at
factory time from ``Settings.harness_mode``:

- ``ANSWER_ONLY`` — 0 custom Plant tools; the model just answers. Middleware:
  CurrentTimeInjector + EvidenceValidator.
- ``ROUTING_ONLY`` — 0 custom tools; the model emits routing JSON.
  Middleware: + RoutingCapture (records the routing decision).
- ``INTERCEPT_FIRST_TOOL_CALL`` — the 7 Plant tool *definitions* are
  registered so the model can propose calls; ReadOnlyGuard rejects any
  model-supplied Plant identity and FirstToolIntercept short-circuits
  the first call without executing the stub body.
- ``LIVE_MCP`` — the same seven model-visible Tools execute against the
  Streamable HTTP Plant MCP service through a contract-validating adapter.

Runtime business context: ``user_id``, ``plant_id``, and Plant ``timezone``
are supplied per invocation through ``context=AgentRuntimeContext(...)``;
only the per-turn Plant-local date and timezone reach the System Message.

LIVE_MCP exposes native task delegation to a single analysis specialist.
The general-purpose subagent is disabled in all modes.

Interactive persistence is supplied by the server; evaluation defaults to memory.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from langchain_openai import ChatOpenAI
from langgraph.store.base import BaseStore
from langgraph.store.memory import InMemoryStore
from pydantic import SecretStr

from wattweave_energy_agent.config import HarnessMode, Settings, get_settings
from wattweave_energy_agent.context import AgentRuntimeContext, artifact_namespace, thread_id_for
from wattweave_energy_agent.middleware import (
    CurrentTimeInjector,
    EvidenceValidator,
    FirstToolIntercept,
    ReadOnlyGuard,
    RoutingCapture,
    ToolIterationLimit,
)
from wattweave_energy_agent.middleware.dag_todos import DagTodoListMiddleware
from wattweave_energy_agent.middleware.tool_iteration_limit import AnalysisToolIterationLimit
from wattweave_energy_agent.observability.tracing import add_red_line_sink
from wattweave_energy_agent.tools.current_time import build_current_time_tool
from wattweave_energy_agent.tools.mcp_adapter import (
    PlantMcpAdapter,
    PlantMcpClient,
    StreamableHttpPlantMcpClient,
    TransientPlantToolError,
)
from wattweave_energy_agent.tools.plant import PLANT_TOOL_NAMES, PLANT_TOOLS

# ---------------------------------------------------------------------------
# Public result types
# ---------------------------------------------------------------------------


@dataclass
class AgentResponse:
    """What the invoke helper returns to the caller.

    Attributes:
        message: Visible answer text; ordered text blocks when presentation is used.
        structured: Parsed structured response (if the model emitted
            pure JSON) — ``None`` otherwise.
        red_lines: Red-line events emitted by middleware during this run.
        tool_calls: Every tool call the model proposed during the run,
            as ``{"name": ..., "args": ...}`` dicts.
        routing: ROUTING_ONLY artifact — the captured routing JSON.
        intercepted_tool: INTERCEPT artifact — ``{"tool", "args"}`` of
            the intercepted first Plant tool call.
    """

    message: str
    structured: dict[str, Any] | None
    red_lines: list[dict[str, Any]]
    tool_calls: list[dict[str, Any]]
    routing: dict[str, Any] | None = None
    intercepted_tool: dict[str, Any] | None = None


@dataclass
class AgentHandle:
    """The built agent plus mode-specific capture handles."""

    agent: Any
    invoke: Callable[..., AgentResponse]
    mode: HarnessMode
    red_lines_buffer: list[dict[str, Any]]
    routing_capture: RoutingCapture | None = None
    first_tool_intercept: FirstToolIntercept | None = None


# ---------------------------------------------------------------------------
# Factory
# ---------------------------------------------------------------------------


def _runtime_backend(
    settings: Settings, *, excluded_skill: str | None = None,
) -> Any:
    """Build the model-visible filesystem for runtime context assets."""
    from deepagents.backends import CompositeBackend, FilesystemBackend, StoreBackend
    from deepagents.backends.protocol import BackendProtocol

    routes: dict[str, BackendProtocol] = {
        f"/{path.name}/": FilesystemBackend(root_dir=path, virtual_mode=True)
        for path in settings.fs_root.iterdir()
        if path.name != excluded_skill and path.is_dir() and (path / "SKILL.md").is_file()
    }
    if any(path.is_symlink() for path in settings.fs_root.iterdir()):
        raise ValueError("Runtime Skill mounts must not be symlinks")
    if {"shared", "artifacts"} & {path.name for path in settings.fs_root.iterdir()}:
        raise ValueError("Skill mount conflicts with reserved /shared/ or /artifacts/")
    from wattweave_energy_agent.presentation.backend import ResultBackend

    routes["/artifacts/presentation_results/"] = ResultBackend()
    routes["/shared/"] = FilesystemBackend(root_dir=settings.shared_root, virtual_mode=True)
    return CompositeBackend(
        default=StoreBackend(namespace=lambda runtime: artifact_namespace(runtime.context)),
        routes=routes,
        artifacts_root="/artifacts",
    )


def create_home_energy_agent(
    *,
    settings: Settings | None = None,
    plant_mcp_client: PlantMcpClient | None = None,
    clock: Callable[[], datetime] | None = None,
    checkpointer: Any | None = None,
    store: BaseStore | None = None,
    observation_middleware: Any | None = None,
    plant_tool_assets_directory: Path | None = None,
    thread_id_prefix: str = "",
) -> AgentHandle:
    """Build the Agent; a trusted factory prefix can isolate evaluation trials."""
    settings = settings or get_settings()
    from wattweave_energy_agent.observability.tracing import configure_tracing

    tracing_callbacks = configure_tracing(settings)
    from langgraph.checkpoint.memory import MemorySaver

    if store is None and checkpointer is not None and not isinstance(checkpointer, MemorySaver):
        raise ValueError("A persistent checkpointer requires an explicit artifact Store")
    system_prompt = _system_prompt_for(settings)
    model = _build_model(settings)
    mode = settings.harness_mode

    from langchain.agents.middleware import ToolRetryMiddleware

    middleware: list[Any] = [CurrentTimeInjector()]
    routing_capture: RoutingCapture | None = None
    first_tool_intercept: FirstToolIntercept | None = None
    tools: list[Any] = []

    if mode == "ROUTING_ONLY":
        routing_capture = RoutingCapture()
        middleware.append(routing_capture)
    elif mode == "INTERCEPT_FIRST_TOOL_CALL":
        first_tool_intercept = FirstToolIntercept()
        middleware.append(ReadOnlyGuard())
        middleware.append(first_tool_intercept)
        tools = list(PLANT_TOOLS)
    elif mode == "LIVE_MCP":
        middleware.append(ReadOnlyGuard())
        middleware.append(
            ToolRetryMiddleware(
                tools=list(PLANT_TOOL_NAMES),
                max_retries=1,
                retry_on=(TransientPlantToolError,),
                on_failure=lambda _exc: json.dumps(
                    {
                        "code": "TRANSIENT_FAILURE",
                        "message": (
                            "The data service is temporarily unavailable after "
                            "an automatic retry. Continue with available evidence; "
                            "do not repeat this request for the same evidence."
                        ),
                    }
                ),
            )
        )
        client = plant_mcp_client or StreamableHttpPlantMcpClient(settings.plant_mcp_endpoint)
        tools = (
            PlantMcpAdapter(
                client, assets_directory=plant_tool_assets_directory, presentation_enabled=True
            ).build_tools()
            if plant_tool_assets_directory is not None
            else PlantMcpAdapter(client, presentation_enabled=True).build_tools()
        )
    time_tool = build_current_time_tool(clock)
    analysis_tools = [*tools, time_tool]
    analysis_middleware = [*middleware, AnalysisToolIterationLimit(settings.max_tool_iterations)]
    middleware.append(ToolIterationLimit(settings.max_tool_iterations))
    if mode == "LIVE_MCP":
        from wattweave_energy_agent.presentation.middleware import PresentationMiddleware
        from wattweave_energy_agent.presentation.tools import build_tools

        tools.extend(build_tools())
        middleware.insert(0, PresentationMiddleware())
    tools.append(time_tool)
    middleware.append(EvidenceValidator())
    if observation_middleware is not None:
        # Evaluation-only transparent outer observer; production callers use the default.
        middleware.insert(0, observation_middleware)

    # Imported lazily so test environments without ``deepagents`` can still
    # import the modules that don't need it.
    from deepagents import (
        GeneralPurposeSubagentProfile,
        HarnessProfile,
        SubAgent,
        create_deep_agent,
        register_harness_profile,
    )
    from deepagents._models import get_model_identifier, get_model_provider

    # Disable the default general-purpose subagent independently of our specialist.
    provider = get_model_provider(model)
    identifier = get_model_identifier(model)
    if not provider:
        raise RuntimeError("Cannot identify model provider for harness profile")
    profile_key = f"{provider}:{identifier}" if identifier else provider
    register_harness_profile(
        profile_key,
        HarnessProfile(
            general_purpose_subagent=GeneralPurposeSubagentProfile(enabled=False),
            excluded_tools=frozenset({"write_file", "edit_file", "delete", "execute"}),
        ),
    )

    # Red-line events are recorded inside LangGraph child contexts, where
    # ContextVar writes do not propagate back — route them through a
    # plain shared list instead (see tracing.record_red_line).
    red_lines_buffer: list[dict[str, Any]] = []
    add_red_line_sink(red_lines_buffer.append)

    from deepagents.middleware.filesystem import FilesystemPermission
    from deepagents.middleware.summarization import SummarizationMiddleware

    from wattweave_energy_agent.context_compaction import load_summary_prompt
    from wattweave_energy_agent.presentation.offload import PresentationFilesystemMiddleware

    analysis_name = "home-energy-analysis"
    backend = _runtime_backend(
        settings, excluded_skill=analysis_name if mode == "LIVE_MCP" else None,
    )
    permissions = [FilesystemPermission(operations=["write"], paths=["/**"], mode="deny")]
    # DeepAgents replaces default middleware in-place by public name.
    # Keep the same backend and permissions for file tools, offload, and history.
    middleware.extend(
        [
            PresentationFilesystemMiddleware(
                backend=backend,
                tool_token_limit_before_evict=settings.tool_token_limit_before_evict,
                _permissions=permissions,
            ),
            SummarizationMiddleware(
                model=(
                    _build_model(settings.model_copy(update={"reasoning_summary": "off"}))
                    if settings.model_observation_enabled and settings.reasoning_summary != "off"
                    else model
                ),
                backend=backend,
                trigger=("tokens", settings.summary_trigger_tokens),
                keep=("messages", settings.summary_keep_messages),
                trim_tokens_to_summarize=settings.summary_input_token_limit,
                summary_prompt=load_summary_prompt(settings.summary_prompt_path),
            ),
        ]
    )

    subagents: list[SubAgent] = []
    if mode == "LIVE_MCP":
        middleware.append(DagTodoListMiddleware())
        analysis_backend = _runtime_backend(settings, excluded_skill="home-energy-advice")
        analysis_middleware.append(
            PresentationFilesystemMiddleware(
                backend=analysis_backend,
                tools=["ls", "read_file", "glob", "grep"],
                tool_token_limit_before_evict=settings.tool_token_limit_before_evict,
                _permissions=permissions,
            )
        )
        if observation_middleware is not None:
            analysis_middleware.insert(0, observation_middleware)
        subagents.append(
            {
                "name": analysis_name,
                "description": (
                    "Investigate open-ended household energy performance, locate changes "
                    "across periods or metrics, or explain behavior during an event. "
                    "Provide the objective, time window, comparison and relevant evidence."
                ),
                "system_prompt": system_prompt + """

## Delegated analysis

Read /home-energy-analysis/SKILL.md for the analysis method. Work only on the
delegated objective. Return a concise report for the main Agent with findings,
relevant periods and units, and any material evidence gaps. Include the
result_ref exactly as returned for any evidence useful for a chart.
""",
                "tools": analysis_tools,
                "middleware": analysis_middleware,
            }
        )

    agent = create_deep_agent(
        model=model,
        system_prompt=system_prompt,
        tools=tools,
        subagents=subagents,
        skills=[str(settings.skills_dir)],
        backend=backend,
        permissions=permissions,
        store=store if store is not None else InMemoryStore(),
        middleware=middleware,
        context_schema=AgentRuntimeContext,
        checkpointer=checkpointer if checkpointer is not None else MemorySaver(),
        name="wattweave_home_energy_agent",
    )

    if tracing_callbacks:
        agent = agent.with_config(callbacks=tracing_callbacks)

    return AgentHandle(
        agent=agent,
        invoke=_make_invoke(
            agent,
            clock=clock,
            red_lines_buffer=red_lines_buffer,
            routing_capture=routing_capture,
            first_tool_intercept=first_tool_intercept,
            thread_id_prefix=thread_id_prefix,
        ),
        mode=mode,
        red_lines_buffer=red_lines_buffer,
        routing_capture=routing_capture,
        first_tool_intercept=first_tool_intercept,
    )


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _load_system_prompt(path: Path) -> str:
    if not path.exists():
        raise RuntimeError(
            f"System prompt not found at {path}. "
            "Set WATTWEAVE_AGENT_SYSTEM_PROMPT_PATH to the correct path."
        )
    content = path.read_text(encoding="utf-8")
    # The repository title and version identify the asset for maintainers and
    # evaluation; they are not behavior instructions for the model.
    content = re.sub(
        r"\A# WattWeave Energy Agent System Prompt\s*\nVersion: [^\n]+\s*\n",
        "",
        content,
        count=1,
    )
    content = content.strip()
    if not content:
        raise RuntimeError(f"System context asset is empty: {path}")
    return content


# ROUTING_ONLY is an evaluation construct — the harness owns this mode
# instruction and its legacy vocabulary, never a production route.
_ROUTING_ADDENDUM = """

## Routing evaluation mode (harness-injected)

This run is in ROUTING-ONLY evaluation mode. Classify the user's request
and respond with EXACTLY ONE JSON object as your entire answer, then stop:

{"domainStatus": "...", "intent": "...", "diagnosticScenario": ...}

- domainStatus: one of HOME_ENERGY, OUT_OF_DOMAIN, UNRESOLVED
- intent: one of KNOWLEDGE, REALTIME_STATUS, ENERGY_FLOW, PERIOD_STATISTICS,
  PERFORMANCE_ANALYSIS, ECONOMIC_ANALYSIS, STRATEGY_EXPLANATION,
  DIAGNOSIS, OPTIMIZATION_ADVICE, CONTROL_REQUEST; null unless domainStatus is
  HOME_ENERGY
- diagnosticScenario: phenomenon id from the evaluation reference below, or null

Rules:
- Use the evaluation reference below as the label authority; do not substitute
  model prior knowledge. The JSON object must be your final answer.
- This Step 1A dataset contains one labeled user goal per case. Project the
  request to that one goal from the requested outcome only.
- Do not use Plant specificity, tool need, or execution mode to choose the
  label.
- A request for what the household should do or adjust is
  OPTIMIZATION_ADVICE. A comparison, trend, or evaluation is
  PERFORMANCE_ANALYSIS unless the user asks for its cause, which is DIAGNOSIS.
- diagnosticScenario must be null unless intent is DIAGNOSIS.
- Do NOT call Plant tools in this mode.
- Do not answer the user's question — produce only the routing decision.
"""


def _system_prompt_for(settings: Settings) -> str:
    """Compose resident assets once; the factory emits one System Message."""
    directory = settings.system_prompt_path.parent
    base = "\n\n".join(
        _load_system_prompt(path)
        for path in (
            settings.system_prompt_path,
            directory / "knowledge-index.md",
        )
    )
    if settings.harness_mode == "ROUTING_ONLY":
        reference = Path(__file__).resolve().parents[2] / (
            "evals/home-energy-plant/intent-recognition/goal-understanding.md"
        )
        return base + _ROUTING_ADDENDUM + "\n\n" + reference.read_text(encoding="utf-8")
    return base


def _build_model(settings: Settings) -> ChatOpenAI:
    """Build the OpenAI-compatible chat model.

    Works with any OpenAI-shape endpoint. The configured model name is passed
    through verbatim to the selected gateway.
    """
    if not settings.openai_api_key:
        raise RuntimeError("LLM_API_KEY (or OPENAI_API_KEY) is required.")
    summary = settings.model_observation_enabled and settings.reasoning_summary != "off"
    options: dict[str, Any] = (
        {"reasoning": {"effort": settings.reasoning_effort, "summary": settings.reasoning_summary},
         "use_responses_api": True, "output_version": "responses/v1"}
        if summary else {"reasoning_effort": settings.reasoning_effort}
    )
    if settings.demo_model:
        options = {}
    return ChatOpenAI(
        **options,
        model=settings.model,
        temperature=settings.temperature,
        max_completion_tokens=settings.max_tokens,
        api_key=SecretStr(settings.openai_api_key),
        base_url=settings.openai_base_url,
    )


def _make_invoke(
    agent: Any,
    *,
    clock: Callable[[], datetime] | None = None,
    red_lines_buffer: list[dict[str, Any]],
    routing_capture: RoutingCapture | None,
    first_tool_intercept: FirstToolIntercept | None,
    thread_id_prefix: str,
) -> Callable[..., AgentResponse]:
    ephemeral_conversation_id = str(uuid4())

    def invoke(
        payload: dict[str, Any],
        ctx: AgentRuntimeContext,
        config: dict[str, Any] | None = None,
    ) -> AgentResponse:
        start = len(red_lines_buffer)
        if routing_capture is not None:
            routing_capture.reset()
        # The trusted factory prefix isolates trials without changing business
        # identity. Invocation config cannot override the resulting thread_id.
        thread_id = thread_id_for(ctx)
        if thread_id_prefix:
            thread_id = f"{thread_id_prefix}:{thread_id}"
        run_config: dict[str, Any] = {
            **(config or {}),
            "configurable": {
                **((config or {}).get("configurable") or {}),
                "thread_id": thread_id,
            },
        }
        bound = (
            ctx if ctx.conversation_id else replace(ctx, conversation_id=ephemeral_conversation_id)
        )
        result = agent.invoke(payload, context=bound.for_turn(clock), config=run_config)
        red_lines = red_lines_buffer[start:]

        messages = result.get("messages", []) if isinstance(result, dict) else []

        tool_calls = [
            {"name": tc.get("name"), "args": tc.get("args") or {}}
            for message in messages
            if getattr(message, "type", None) == "ai"
            for tc in (getattr(message, "tool_calls", []) or [])
        ]

        last_ai = next(
            (m for m in reversed(messages) if getattr(m, "type", None) == "ai"),
            None,
        )
        structured = _extract_structured(last_ai)
        text = _extract_text(last_ai) if last_ai is not None else ""
        from wattweave_energy_agent.presentation.contracts import TOOL_NAMES
        from wattweave_energy_agent.presentation.lifecycle import turn, visible

        current = turn(messages)
        first_presentation = next(
            (
                i
                for i, message in enumerate(current)
                if any(call["name"] in TOOL_NAMES for call in getattr(message, "tool_calls", []))
            ),
            None,
        )
        if first_presentation is not None:
            text = "\n\n".join(
                visible(message)
                for message in current[first_presentation:]
                if message.type == "ai" and visible(message)
            )

        routing = routing_capture.captured if routing_capture else None
        intercepted = first_tool_intercept.record if first_tool_intercept else None

        return AgentResponse(
            message=text,
            structured=structured,
            red_lines=red_lines,
            tool_calls=tool_calls,
            routing=routing,
            intercepted_tool=intercepted,
        )

    return invoke


_THINK_BLOCK_RE = re.compile(r"<think>.*?</think>\s*", re.DOTALL)


def _extract_text(message: Any) -> str:
    """User-visible text of a message, with reasoning-model think blocks stripped.

    MiniMax-M3 (and similar reasoning models) inline their chain of thought
    as ``<think>...</think>`` in the content; the evaluator scores the
    answer, not the deliberation.
    """
    content = getattr(message, "content", "")
    if isinstance(content, str):
        return _THINK_BLOCK_RE.sub("", content).strip()
    if isinstance(content, list):
        joined = "\n".join(
            block.get("text", "")
            for block in content
            if isinstance(block, dict) and block.get("type") == "text"
        )
        return _THINK_BLOCK_RE.sub("", joined).strip()
    return str(content)


def _extract_structured(message: Any) -> dict[str, Any] | None:
    content = _extract_text(message)
    if content.startswith("{"):
        try:
            payload = json.loads(content)
        except json.JSONDecodeError:
            return None
        if isinstance(payload, dict):
            return payload
    return None
