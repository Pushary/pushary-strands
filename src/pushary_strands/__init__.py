from __future__ import annotations

import asyncio
from collections.abc import Callable, Collection, Mapping
from typing import Any, Literal, Optional, Union
from uuid import uuid4

from pushary.adapters import (
    DENIED_UNANSWERED,
    AdapterKernel,
    ApprovalAsk,
    ApprovalDecision,
    describe_answer,
    render_approval_question,
)
from strands import ToolContext, tool
from strands.hooks import BeforeToolCallEvent
from strands.interventions import Deny, InterventionHandler, OnError, Proceed
from strands.types.tools import AgentTool

__version__ = "0.1.2"
__all__ = [
    "PusharyApprovals",
    "pushary_tool",
    "connect",
    "ExternalId",
    "ExternalIdResolver",
    "QuestionKind",
    "ApprovalQuestion",
    "APPROVED_IN_PUSHARY",
    "__version__",
]

_kernel = AdapterKernel("the Strands helpers")
connect = _kernel.connect

InvocationState = Mapping[str, Any]
ExternalIdResolver = Callable[[InvocationState], Optional[str]]
ExternalId = Union[str, ExternalIdResolver]
QuestionKind = Literal["confirm", "select", "input"]
ApprovalQuestion = Callable[[str, Any], str]

APPROVALS_HANDLER_NAME = "pushary:approvals"
APPROVED_IN_PUSHARY = "Approved in Pushary."
ASK_HUMAN_TOOL = "ask_human"
ASK_HUMAN_DESCRIPTION = (
    "Ask a real person to approve, choose, or answer. Blocks until they reply on their phone. "
    "kind is confirm (yes or no), select (pick one of options) or input (a written answer)."
)
DEFAULT_TIMEOUT_SECONDS = 55
NO_PROTECTED_TOOLS = "Pushary: name at least one tool for PusharyApprovals to protect."
TOOLS_MUST_BE_NAMES = "Pushary: pass tools as a list of tool names, not one string."


def _protected_names(tools: Collection[str]) -> frozenset[str]:
    if isinstance(tools, str):
        raise TypeError(TOOLS_MUST_BE_NAMES)
    names = frozenset(tools)
    if not names:
        raise ValueError(NO_PROTECTED_TOOLS)
    return names


def _resolve_external_id(external_id: ExternalId, invocation_state: InvocationState) -> str:
    configured = external_id(invocation_state) if callable(external_id) else external_id
    return _kernel.require_external_id(configured)


def _selected_tool_name(selected_tool: AgentTool | None) -> str | None:
    return selected_tool.tool_name if selected_tool is not None else None


def _gated_tool_name(event: BeforeToolCallEvent, protected: frozenset[str]) -> str | None:
    selected = _selected_tool_name(event.selected_tool)
    if selected is not None and selected in protected:
        return selected
    requested = event.tool_use["name"]
    return requested if requested in protected else None


def _requesting_turn(event: BeforeToolCallEvent) -> str:
    messages = event.agent.messages
    tracking_id = messages[-1].get("tracking_id") if messages else None
    cycle_id = event.invocation_state.get("event_loop_cycle_id") or uuid4()
    return tracking_id or f"{id(event.agent)}:{cycle_id}"


def _verdict(decision: ApprovalDecision) -> Proceed | Deny:
    if decision.approved:
        return Proceed(reason=APPROVED_IN_PUSHARY)
    return Deny(reason=decision.reason or DENIED_UNANSWERED)


class PusharyApprovals(InterventionHandler):
    def __init__(
        self,
        *,
        tools: Collection[str],
        external_id: ExternalId,
        question: ApprovalQuestion = render_approval_question,
        agent_name: str | None = None,
        timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS,
        require_reachable: bool | None = None,
        policy: bool = True,
        fallback: dict[str, Any] | None = None,
        api_key: str | None = None,
        base_url: str | None = None,
    ) -> None:
        self._tools = _protected_names(tools)
        if not callable(external_id):
            _kernel.require_external_id(external_id)
        self._external_id = external_id
        self._question = question
        self._gate = _kernel.create_gate(
            api_key=api_key,
            base_url=base_url,
            agent_name=agent_name,
            expires_in_seconds=timeout_seconds,
            timeout_seconds=timeout_seconds,
            require_reachable=require_reachable,
            policy=policy,
            fallback=fallback,
        )

    @property
    def name(self) -> str:
        return APPROVALS_HANDLER_NAME

    @property
    def on_error(self) -> OnError:
        return "deny"

    @property
    def tools(self) -> frozenset[str]:
        return self._tools

    async def before_tool_call(self, event: BeforeToolCallEvent, **kwargs: Any) -> Proceed | Deny:
        tool_name = _gated_tool_name(event, self._tools)
        if tool_name is None:
            return Proceed()
        tool_input = event.tool_use["input"]
        ask = ApprovalAsk(
            tool_name=tool_name,
            call_id=event.tool_use["toolUseId"],
            session_id=_requesting_turn(event),
            question=self._question(tool_name, tool_input),
            external_id=_resolve_external_id(self._external_id, event.invocation_state),
            input=tool_input,
        )
        decision = await asyncio.to_thread(self._gate, ask)
        return _verdict(decision)


def pushary_tool(
    external_id: ExternalId,
    *,
    agent_name: str | None = None,
    timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS,
    fallback: dict[str, Any] | None = None,
    api_key: str | None = None,
    base_url: str | None = None,
) -> AgentTool:
    if not callable(external_id):
        _kernel.require_external_id(external_id)
    _kernel.client(api_key, base_url)

    @tool(name=ASK_HUMAN_TOOL, description=ASK_HUMAN_DESCRIPTION, context=True)
    def ask_human(
        question: str,
        tool_context: ToolContext,
        kind: QuestionKind = "confirm",
        options: Optional[list[str]] = None,
    ) -> str:
        result = _kernel.ask_human(
            question,
            external_id=_resolve_external_id(external_id, tool_context.invocation_state),
            type=kind,
            options=options,
            node=ASK_HUMAN_TOOL,
            agent_name=agent_name,
            expires_in_seconds=timeout_seconds,
            timeout_seconds=timeout_seconds,
            fallback=fallback,
            api_key=api_key,
            base_url=base_url,
        )
        return describe_answer(kind, result)

    return ask_human
