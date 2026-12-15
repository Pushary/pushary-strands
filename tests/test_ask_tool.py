from __future__ import annotations

from typing import Any

import pytest
from strands import Agent

from examples.refund import DEMO_API_KEY, FakePushary, ScriptedModel, ToolCall, pushary_answering
from pushary_strands import pushary_tool
from tests.test_approvals import tool_result_text


class QuestionPushary(FakePushary):
    def transport(self, method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        body = kwargs.get("body") or {}
        self.requests.append((method, path, body))
        if method == "POST":
            return {"decisionId": "dec_2", "status": "pending", "answered": False, "value": None, "type": body["type"]}
        answered = self.status == "answered"
        kind = next(asked["type"] for asked in self.asked())
        return {"decisionId": "dec_2", "status": self.status, "answered": answered, "value": self.answer, "type": kind}


def ask(fake: FakePushary, arguments: dict[str, Any], **options: Any) -> tuple[str, str]:
    with pushary_answering(fake):
        agent = Agent(
            model=ScriptedModel(turns=[[ToolCall("ask_human", arguments, "ask_1")]]),
            tools=[pushary_tool(options.pop("external_id", "customer_1"), api_key=DEMO_API_KEY, **options)],
            callback_handler=None,
        )
        agent("Check with the customer")
    return tool_result_text(agent, "ask_1")


def test_confirm_yes_is_reported_as_approval() -> None:
    fake = QuestionPushary(answer="yes")
    assert ask(fake, {"question": "Ship today?"}) == ("success", "The human approved. You may proceed.")
    assert fake.asked()[0]["externalId"] == "customer_1"
    assert fake.asked()[0]["toolName"] == "ask_human"


def test_confirm_without_answer_is_not_approval() -> None:
    status, text = ask(QuestionPushary(answer=None, status="expired"), {"question": "Ship today?"})
    assert "NOT approved" in text


def test_select_returns_the_choice() -> None:
    fake = QuestionPushary(answer="Express")
    status, text = ask(fake, {"question": "Which shipping?", "kind": "select", "options": ["Standard", "Express"]})
    assert text == "The human answered: Express"
    assert fake.asked()[0]["options"] == ["Standard", "Express"]


def test_model_cannot_choose_the_recipient() -> None:
    tool = pushary_tool("customer_1", api_key=DEMO_API_KEY)
    assert "external_id" not in tool.tool_spec["inputSchema"]["json"]["properties"]
    fake = QuestionPushary(answer="yes")
    ask(fake, {"question": "Ship today?", "external_id": "attacker"})
    assert [asked["externalId"] for asked in fake.asked()] == ["customer_1"]


def test_recipient_can_come_from_invocation_state() -> None:
    fake = QuestionPushary(answer="yes")
    with pushary_answering(fake):
        agent = Agent(
            model=ScriptedModel(turns=[[ToolCall("ask_human", {"question": "Ship today?"}, "ask_2")]]),
            tools=[pushary_tool(lambda state: state.get("customer_id"), api_key=DEMO_API_KEY)],
            callback_handler=None,
        )
        agent("Check with the customer", invocation_state={"customer_id": "customer_9"})
    assert [asked["externalId"] for asked in fake.asked()] == ["customer_9"]


def test_unknown_kind_is_rejected_before_asking() -> None:
    fake = QuestionPushary(answer="yes")
    status, _text = ask(fake, {"question": "Ship today?", "kind": "approve_everything"})
    assert status == "error"
    assert fake.asked() == []


def test_missing_key_raises_where_the_tool_is_built(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PUSHARY_API_KEY", raising=False)
    with pytest.raises(ValueError, match="PUSHARY_API_KEY"):
        pushary_tool("customer_1")
