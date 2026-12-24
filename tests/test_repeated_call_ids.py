from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any

import pytest
from strands import Agent, ToolContext, tool
from strands.hooks import AfterToolCallEvent
from strands.multiagent import GraphBuilder
from strands.types.content import Message

from examples.refund import DEMO_API_KEY, FakePushary, ScriptedModel, ToolCall, pushary_answering, refund_agent
from pushary_strands import PusharyApprovals

REFUND = ToolCall("issue_refund", {"order_id": "order_123"}, "functions.issue_refund:0")
MESSAGES_HAVE_TRACKING_IDS = "tracking_id" in Message.__annotations__


@dataclass
class RememberingPushary(FakePushary):
    stored_answers: dict[str, str | None] = field(default_factory=dict)

    def transport(self, method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        if path == "/authorize":
            return {"verdict": "requires_human"}
        answer = self.stored_answers.setdefault(kwargs["body"]["idempotencyKey"], self.answer)
        return {"decisionId": "dec_1", "status": "answered", "answered": True, "value": answer, "type": "confirm"}

    @property
    def times_asked(self) -> int:
        return len(self.stored_answers)


def refund_approvals() -> PusharyApprovals:
    return PusharyApprovals(tools=["issue_refund"], external_id="customer_1", api_key=DEMO_API_KEY)


def refund_conversation(approvals: PusharyApprovals) -> list[str]:
    executions: list[str] = []
    refund_agent(executions, [REFUND], approvals)("Refund order_123")
    return executions


def test_a_no_in_a_second_conversation_blocks_the_tool() -> None:
    fake = RememberingPushary(answer="yes")
    with pushary_answering(fake):
        approvals = refund_approvals()
        assert refund_conversation(approvals) == ["order_123"]
        fake.answer = "no"
        assert refund_conversation(approvals) == []
    assert fake.times_asked == 2


def test_a_tool_retried_after_a_failure_asks_once() -> None:
    fake = RememberingPushary(answer="yes")
    attempts: list[str] = []

    @tool
    def issue_refund(order_id: str) -> str:
        """Refund an order."""
        attempts.append(order_id)
        if len(attempts) == 1:
            raise ConnectionError("The payment service dropped the connection.")
        return "Refund recorded."

    def retry_the_first_attempt(event: AfterToolCallEvent) -> None:
        event.retry = len(attempts) == 1

    with pushary_answering(fake):
        agent = Agent(
            model=ScriptedModel(turns=[[REFUND]]),
            tools=[issue_refund],
            interventions=[refund_approvals()],
            callback_handler=None,
        )
        agent.hooks.add_callback(AfterToolCallEvent, retry_the_first_attempt)
        agent("Refund order_123")
    assert attempts == ["order_123", "order_123"]
    assert fake.times_asked == 1


@pytest.mark.skipif(not MESSAGES_HAVE_TRACKING_IDS, reason="Strands gives messages a tracking id from 1.47")
def test_a_call_resumed_after_an_interrupt_asks_once() -> None:
    fake = RememberingPushary(answer="yes")
    reasons: list[str] = []

    @tool(context=True)
    def issue_refund(order_id: str, tool_context: ToolContext) -> str:
        """Refund an order."""
        reasons.append(tool_context.interrupt("refund_reason", reason=f"Why refund {order_id}?"))
        return "Refund recorded."

    with pushary_answering(fake):
        agent = Agent(
            model=ScriptedModel(turns=[[REFUND]]),
            tools=[issue_refund],
            interventions=[refund_approvals()],
            callback_handler=None,
        )
        paused = agent("Refund order_123")
        assert paused.stop_reason == "interrupt"
        agent([{"interruptResponse": {"interruptId": each.id, "response": "Damaged"}} for each in paused.interrupts])
    assert reasons == ["Damaged"]
    assert fake.times_asked == 1


def test_two_agents_running_side_by_side_each_get_their_own_question() -> None:
    fake = RememberingPushary(answer="yes")
    started: list[str] = []
    executions: list[str] = []

    @dataclass
    class ModelWaitingForTheOther(ScriptedModel):
        async def stream(self, *args: Any, **kwargs: Any) -> AsyncIterator[Any]:
            started.append("agent")
            while len(started) < 2:
                await asyncio.sleep(0)
            async for event in super().stream(*args, **kwargs):
                yield event

    @tool
    def issue_refund(order_id: str) -> str:
        """Refund an order."""
        executions.append(order_id)
        return "Refund recorded."

    graph = GraphBuilder()
    with pushary_answering(fake):
        for node in ("first", "second"):
            agent = Agent(
                model=ModelWaitingForTheOther(turns=[[REFUND]]),
                tools=[issue_refund],
                interventions=[refund_approvals()],
                callback_handler=None,
            )
            graph.add_node(agent, node)
            graph.set_entry_point(node)
        graph.build()("Refund order_123")
    assert executions == ["order_123", "order_123"]
    assert fake.times_asked == 2
