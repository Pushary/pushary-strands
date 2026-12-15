from __future__ import annotations

import json
from collections.abc import AsyncIterator, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any
from unittest.mock import patch

from strands import Agent, tool
from strands.models import Model

from pushary_strands import PusharyApprovals

DEMO_API_KEY = "pk_demo.sk_demo"


@dataclass(frozen=True)
class ToolCall:
    name: str
    input: dict[str, Any]
    tool_use_id: str


@dataclass
class ScriptedModel(Model):
    turns: list[list[ToolCall]]
    final_text: str = "Finished."
    requests: int = field(default=0, init=False)

    def update_config(self, **model_config: Any) -> None:
        return None

    def get_config(self) -> dict[str, Any]:
        return {}

    def structured_output(self, *args: Any, **kwargs: Any) -> Any:
        raise NotImplementedError

    async def stream(self, *args: Any, **kwargs: Any) -> AsyncIterator[Any]:
        turn = self.turns[self.requests] if self.requests < len(self.turns) else []
        self.requests += 1
        yield {"messageStart": {"role": "assistant"}}
        for call in turn:
            yield {"contentBlockStart": {"start": {"toolUse": {"name": call.name, "toolUseId": call.tool_use_id}}}}
            yield {"contentBlockDelta": {"delta": {"toolUse": {"input": json.dumps(call.input)}}}}
            yield {"contentBlockStop": {}}
        if not turn:
            yield {"contentBlockDelta": {"delta": {"text": self.final_text}}}
            yield {"contentBlockStop": {}}
        yield {"messageStop": {"stopReason": "tool_use" if turn else "end_turn"}}




@dataclass
class FakePushary:
    answer: str | None
    status: str = "answered"
    requests: list[tuple[str, str, dict[str, Any]]] = field(default_factory=list)

    def transport(self, method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        body = kwargs.get("body") or {}
        self.requests.append((method, path, body))
        if path == "/authorize":
            return {"verdict": "requires_human"}
        if method == "POST" and path == "/decisions":
            return {"decisionId": "dec_1", "status": "pending", "answered": False, "value": None, "type": body["type"]}
        answered = self.status == "answered"
        return {"decisionId": "dec_1", "status": self.status, "answered": answered, "value": self.answer, "type": "confirm"}

    def asked(self) -> list[dict[str, Any]]:
        return [body for method, path, body in self.requests if method == "POST" and path == "/decisions"]


@contextmanager
def pushary_answering(fake: FakePushary) -> Iterator[FakePushary]:
    with patch("pushary.client.PusharyServer._request", fake.transport):
        yield fake


def refund_agent(executions: list[str], calls: Sequence[ToolCall], approvals: PusharyApprovals) -> Agent:
    @tool
    def issue_refund(order_id: str) -> str:
        """Refund an order."""
        executions.append(order_id)
        return "Refund recorded."

    return Agent(
        model=ScriptedModel(turns=[list(calls)]),
        tools=[issue_refund],
        interventions=[approvals],
        callback_handler=None,
    )


def demo(answer: str) -> None:
    executions: list[str] = []
    with pushary_answering(FakePushary(answer=answer)) as fake:
        approvals = PusharyApprovals(tools=["issue_refund"], external_id="customer_demo", api_key=DEMO_API_KEY)
        agent = refund_agent(executions, [ToolCall("issue_refund", {"order_id": "order_123"}, "call_1")], approvals)
        agent("Refund order_123")
    assert len(fake.asked()) == 1
    assert executions == (["order_123"] if answer == "yes" else [])
    print(f"Simulated phone answer {answer!r}: {len(executions)} refund executions.")


if __name__ == "__main__":
    demo("yes")
    demo("no")
