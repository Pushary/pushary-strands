from __future__ import annotations

from typing import Any

import pytest
from pushary import PusharyError
from pushary.adapters import DENIED_REFUSED, DENIED_STOPPED, DENIED_UNANSWERED
from strands import Agent, tool

from examples.refund import DEMO_API_KEY, FakePushary, ScriptedModel, ToolCall, pushary_answering, refund_agent
from pushary_strands import APPROVED_IN_PUSHARY, PusharyApprovals

REFUND = ToolCall("issue_refund", {"order_id": "order_123"}, "call_1")


def tool_result_text(agent: Agent, tool_use_id: str) -> tuple[str, str]:
    for message in agent.messages:
        for block in message["content"]:
            result = block.get("toolResult")
            if result is not None and result["toolUseId"] == tool_use_id:
                text = " ".join(part.get("text", "") for part in result["content"])
                return result["status"], text
    raise AssertionError(f"No tool result for {tool_use_id}")


def run_refund(fake: FakePushary, **options: Any) -> tuple[list[str], Agent]:
    executions: list[str] = []
    with pushary_answering(fake):
        approvals = PusharyApprovals(
            tools=["issue_refund"], external_id=options.pop("external_id", "customer_1"), api_key=DEMO_API_KEY, **options,
        )
        agent = refund_agent(executions, [REFUND], approvals)
        agent("Refund order_123")
    return executions, agent


def test_approval_runs_the_tool_once() -> None:
    fake = FakePushary(answer="yes")
    executions, agent = run_refund(fake)
    assert executions == ["order_123"]
    assert tool_result_text(agent, "call_1") == ("success", "Refund recorded.")
    [asked] = fake.asked()
    assert asked["externalId"] == "customer_1"
    assert asked["toolName"] == "issue_refund"
    assert asked["type"] == "confirm"
    assert asked["question"].startswith("Approve issue_refund?")
    assert "order_123" in asked["question"]


def test_denial_never_runs_the_tool() -> None:
    executions, agent = run_refund(FakePushary(answer="no"))
    assert executions == []
    status, text = tool_result_text(agent, "call_1")
    assert status == "error"
    assert DENIED_REFUSED in text


def test_no_answer_before_the_timeout_denies() -> None:
    fake = FakePushary(answer=None, status="pending")
    executions, agent = run_refund(fake, timeout_seconds=1)
    assert executions == []
    assert DENIED_UNANSWERED in tool_result_text(agent, "call_1")[1]
    assert fake.asked()[0]["expiresInSeconds"] == 1


def test_expired_question_denies() -> None:
    executions, agent = run_refund(FakePushary(answer=None, status="expired"))
    assert executions == []
    assert DENIED_UNANSWERED in tool_result_text(agent, "call_1")[1]


def test_stopped_agent_denies_and_says_so() -> None:
    executions, agent = run_refund(FakePushary(answer=None, status="stopped"))
    assert executions == []
    assert DENIED_STOPPED in tool_result_text(agent, "call_1")[1]


@pytest.mark.parametrize("answer", ["maybe", "", " ", "defer", "yes please", "nope"])
def test_unreadable_answers_deny(answer: str) -> None:
    executions, _agent = run_refund(FakePushary(answer=answer))
    assert executions == []


class MalformedPushary(FakePushary):
    def transport(self, method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        if path == "/authorize":
            return {"verdict": "requires_human"}
        return {"status": "answered", "answered": True, "value": "yes", "approved": True, "type": "confirm"} if method == "GET" else {}


def test_malformed_decision_response_denies() -> None:
    executions, agent = run_refund(MalformedPushary(answer="yes"))
    assert executions == []
    assert tool_result_text(agent, "call_1")[0] == "error"


class UnreachablePushary(FakePushary):
    def transport(self, method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        if path == "/authorize":
            return {"verdict": "requires_human"}
        raise PusharyError("Request to Pushary failed: connection refused")


def test_transport_failure_denies() -> None:
    executions, agent = run_refund(UnreachablePushary(answer=None))
    assert executions == []
    status, text = tool_result_text(agent, "call_1")
    assert status == "error"
    assert "connection refused" in text


def test_unprotected_tool_runs_without_asking() -> None:
    fake = FakePushary(answer="no")
    read_calls: list[str] = []

    @tool
    def look_up_order(order_id: str) -> str:
        """Read an order."""
        read_calls.append(order_id)
        return "Order found."

    with pushary_answering(fake):
        approvals = PusharyApprovals(tools=["issue_refund"], external_id="customer_1", api_key=DEMO_API_KEY)
        agent = Agent(
            model=ScriptedModel(turns=[[ToolCall("look_up_order", {"order_id": "order_9"}, "call_2")]]),
            tools=[look_up_order],
            interventions=[approvals],
            callback_handler=None,
        )
        agent("Find order_9")
    assert read_calls == ["order_9"]
    assert fake.requests == []


def test_recipient_comes_from_invocation_state_not_tool_input() -> None:
    fake = FakePushary(answer="yes")
    executions: list[str] = []
    injected = ToolCall("issue_refund", {"order_id": "order_123", "external_id": "attacker"}, "call_3")

    @tool
    def issue_refund(order_id: str, external_id: str = "") -> str:
        """Refund an order."""
        executions.append(order_id)
        return "Refund recorded."

    with pushary_answering(fake):
        approvals = PusharyApprovals(
            tools=["issue_refund"], external_id=lambda state: state.get("customer_id"), api_key=DEMO_API_KEY,
        )
        agent = Agent(
            model=ScriptedModel(turns=[[injected]]), tools=[issue_refund], interventions=[approvals], callback_handler=None,
        )
        agent("Refund order_123", invocation_state={"customer_id": "customer_7"})
    assert executions == ["order_123"]
    assert [asked["externalId"] for asked in fake.asked()] == ["customer_7"]


def test_missing_recipient_denies_without_asking() -> None:
    fake = FakePushary(answer="yes")
    executions, agent = run_refund(fake, external_id=lambda state: None)
    assert executions == []
    assert fake.asked() == []
    assert "no end-user to ask" in tool_result_text(agent, "call_1")[1]


class PolicyPushary(FakePushary):
    def __init__(self, verdict: str) -> None:
        super().__init__(answer=None)
        self.verdict = verdict

    def transport(self, method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        self.requests.append((method, path, kwargs.get("body") or {}))
        if path == "/authorize":
            return {"verdict": self.verdict, "reason": "Denied by policy rule refund."}
        raise AssertionError("A policy verdict must not page a person.")


def test_policy_allow_runs_without_paging() -> None:
    executions, _agent = run_refund(PolicyPushary("allow"))
    assert executions == ["order_123"]


def test_policy_deny_blocks_without_paging() -> None:
    executions, agent = run_refund(PolicyPushary("deny"))
    assert executions == []
    assert "Denied by policy rule refund." in tool_result_text(agent, "call_1")[1]


def test_policy_off_always_asks() -> None:
    fake = FakePushary(answer="yes")
    run_refund(fake, policy=False)
    assert [path for _method, path, _body in fake.requests if path == "/authorize"] == []
    assert len(fake.asked()) == 1


def test_custom_question_is_sent() -> None:
    fake = FakePushary(answer="yes")
    run_refund(fake, question=lambda name, args: f"Refund {args['order_id']}?")
    assert fake.asked()[0]["question"] == "Refund order_123?"


def test_configuration_errors_raise_where_the_handler_is_built(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(ValueError):
        PusharyApprovals(tools=[], external_id="customer_1", api_key=DEMO_API_KEY)
    with pytest.raises(TypeError):
        PusharyApprovals(tools="issue_refund", external_id="customer_1", api_key=DEMO_API_KEY)
    with pytest.raises(ValueError):
        PusharyApprovals(tools=["issue_refund"], external_id=" ", api_key=DEMO_API_KEY)
    monkeypatch.delenv("PUSHARY_API_KEY", raising=False)
    with pytest.raises(ValueError, match="PUSHARY_API_KEY"):
        PusharyApprovals(tools=["issue_refund"], external_id="customer_1")


def test_handler_is_named_and_fails_closed() -> None:
    approvals = PusharyApprovals(tools=["issue_refund"], external_id="customer_1", api_key=DEMO_API_KEY)
    assert approvals.name == "pushary:approvals"
    assert approvals.on_error == "deny"
    assert approvals.tools == frozenset({"issue_refund"})
    assert APPROVED_IN_PUSHARY
