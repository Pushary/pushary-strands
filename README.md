# pushary-strands

Phone approvals for [Strands Agents](https://strandsagents.com). Your agent asks, a person taps Approve or Deny.

[Published on PyPI](https://pypi.org/project/pushary-strands/) · [Integration guide](https://pushary.com/docs/agents/adapters?utm_source=github&utm_medium=oss-adapter&utm_campaign=pushary-strands&utm_content=readme#strands-agents)

## What happens

1. The agent calls a tool you named, such as `issue_refund`. Before the tool runs, the person gets a push notification on their phone with the tool name and a short view of its arguments.
2. They tap Approve or Deny. Approve runs the tool in the same run. Deny, no answer in time, or any error returns a denial the model can read, and the tool does not run.
3. If they miss the push, Pushary can phone them, read the request out and take the answer by voice. The agent continues with that answer, the same as a tap.

Pushary hosts the phone delivery, the phone call, the decision record and the [audit log](https://pushary.com/docs/agents/audit-log?utm_source=github&utm_medium=oss-adapter&utm_campaign=pushary-strands&utm_content=readme). Your app keeps the Strands run, its sign-in and the tools themselves.

## Install

```sh
pip install pushary-strands
export PUSHARY_API_KEY=pk_xxx.xxx
```

Requires Python 3.10+, Strands Agents 1.44 or later below 2, and the public Pushary SDK 2.17.0 or later below 3. The person who approves installs the free Pushary app ([iPhone](https://apps.apple.com/us/app/pushary/id6785677563), [Android](https://play.google.com/store/apps/details?id=com.pushary.app)).

## Ask your customers before a tool runs

For a product whose agent acts for its own customers. Needs the [Pushary Partner plan](https://pushary.com/partners?utm_source=github&utm_medium=oss-adapter&utm_campaign=pushary-strands&utm_content=readme), from $99 a month. [Connect your first customer](https://pushary.com/sign-up?from=agent&plan=partner&utm_source=github&utm_medium=oss-adapter&utm_campaign=pushary-strands&utm_content=partner-start).

```python
from strands import Agent, tool
from pushary_strands import PusharyApprovals, connect

link = connect(customer.id)  # once per customer: show them this link

@tool
def issue_refund(order_id: str) -> str:
    """Refund an order."""
    return refund_order_once(order_id)

agent = Agent(
    tools=[issue_refund],
    interventions=[PusharyApprovals(tools=["issue_refund"], external_id=customer.id)],
)

agent("Refund order_123")
```

`PusharyApprovals` is a Strands intervention handler, passed in `interventions=`. It runs on the [`BeforeToolCallEvent` hook](https://strandsagents.com/latest/documentation/docs/user-guide/concepts/agents/hooks/), after your own hooks, before every tool call. A tool not in `tools` runs untouched. For a listed tool it asks the person and waits. The tool runs only on an explicit yes. A no, an expired question, a stopped agent, a missing key, a network error or an answer it cannot read all deny the call, and the model reads why.

`connect(external_id)` returns a single-use link. The customer opens it once; it shows your product's name and logo and connects their phone. They never sign up or pay.

### Who is asked comes from your code

`external_id` is fixed when you build the handler, or read from the invocation state your server passes in. It is never read from the model's tool input, so a prompt-injected agent cannot send the approval to someone else.

```python
approvals = PusharyApprovals(
    tools=["issue_refund"],
    external_id=lambda state: state["customer_id"],
)
agent = Agent(tools=[issue_refund], interventions=[approvals])
agent("Refund order_123", invocation_state={"customer_id": customer.id})
```

### Options

| Option | Default | What it does |
| --- | --- | --- |
| `tools` | required | Names of the tools that need a yes. |
| `external_id` | required | The person to ask, or a function of the invocation state. |
| `timeout_seconds` | `55` | How long the run waits. The question expires with the wait, so a late tap cannot approve a call that was already denied. |
| `question` | tool name plus arguments | A function `(tool_name, tool_input) -> str` for the text on the phone. |
| `policy` | `True` | Rules on your site answer first and can allow or deny without paging anyone. `False` always asks a person. |
| `fallback` | none | Also asks a backup person if the customer has not answered, for example `{"team": {"targetKind": "role", "targetRole": "admin"}, "afterSeconds": 300}`. |
| `agent_name`, `require_reachable`, `api_key`, `base_url` | | Passed to the Pushary SDK. |

The Pushary SDK is synchronous, so each wait runs on a worker thread and the Strands event loop keeps running. Tools that need no approval are not slowed down.

Every call gets its own question, even when the model repeats a tool call id from an earlier conversation, as Kimi does with ids like `functions.issue_refund:0`. A call that a hook retries, or that Strands resumes after an interrupt, keeps its answer. If you copy a saved session while a call waits and resume both copies, one answer counts for both. On Strands 1.44 to 1.46 a resumed call asks again.

## Let the model ask a question

`pushary_tool` gives the model an `ask_human` tool for a yes or no, a choice, or a written answer.

```python
from pushary_strands import pushary_tool

agent = Agent(tools=[issue_refund, pushary_tool(customer.id)])
```

The model decides whether to call it, so keep `PusharyApprovals` on any tool that must not run without a yes. `pushary_tool` also accepts a function of the invocation state, and `agent_name`, `timeout_seconds`, `fallback`, `api_key` and `base_url`.

## Approve your own agent

For a developer who wants their own Strands agent to ask them. Works on the Agent, Agent Pro and Team plans. Use the hosted Pushary MCP server, which Strands connects to natively (Strands 1.54 or later):

```python
import os
from strands import Agent
from strands.tools.mcp import MCPClient

pushary = MCPClient(
    url="https://pushary.com/api/mcp/mcp",
    headers={"Authorization": f"Bearer {os.environ['PUSHARY_API_KEY']}"},
)
agent = Agent(tools=[pushary])
```

The agent gets `ask_user`, `wait_for_answer` and the other Pushary tools, and the question reaches the phones connected to your workspace. `PusharyApprovals` and `pushary_tool` ask a customer by `external_id`, which is a Partner plan feature; on other plans they deny every protected call.

## Phone calls

A call is opt-in for each person: they turn calls on and confirm their phone number. Calls ring numbers in Germany, Austria, Switzerland, the United Kingdom, the Netherlands, France, the United States and Canada. They are off in strict data mode and are not part of the student plan. On a Partner plan, calls to your users start after the trial.

Included call minutes:

| Plan | Minutes |
| --- | --- |
| Agent | 10 a month |
| Agent Pro | 20 a month |
| Team | 60 a month |
| Partner Launch | 30 for calls to your customers |
| Partner Growth | 300 for calls to your customers |
| Partner Scale | 1,000 for calls to your customers |

Do not count on a call for a question from your own Strands agent. Pushary rings you about a question only for agents it can identify by name, such as Claude Code, and Strands is not one of them yet. The question waits on your phone. With calls on, you can also [call Pushary](https://pushary.com/docs/agents/phone-calls?utm_source=github&utm_medium=oss-adapter&utm_campaign=pushary-strands&utm_content=readme#when-you-call-pushary) yourself and hear what is waiting.

For your customers, you also turn calls on in the dashboard under Calls, with a verified brand name, and use a full-access key: a key bound to one customer never places a call. A call rings after the delay set there, 120 seconds by default. Outside the customer's calling hours (8 to 21 by default) it waits for the next window if the decision is still open then, and past their daily call limit it does not ring. With about 20 seconds of ringing and up to 3 minutes of talk, raise `timeout_seconds` to 360 or more when you want a call to be possible:

```python
PusharyApprovals(tools=["issue_refund"], external_id=customer.id, timeout_seconds=600)
```

Only yes or no questions of 300 characters or fewer are read out. Keep the arguments of protected tools short, or pass `question=`.

`PusharyApprovals` returns approve or deny, not the call plan. To see whether a call is planned, create the decision with the Pushary SDK:

```python
from pushary import PusharyServer

decision = PusharyServer(api_key=api_key).decisions.create(
    "Refund 240 EUR to order 1182?",
    external_id=customer.id,
    escalate={"call": {"afterSeconds": 120}},
    idempotency_key="refund-1182",
)
decision.get("phoneCall")            # {"status": "planned", "ringsAt": "..."}
decision.get("phoneCallNotPlanned")  # or {"reason": "no_confirmed_number"}, for example
```

## Run without a model or phone

```sh
pip install -e '.[test]'
python examples/refund.py
python -m pytest tests
python -m mypy
```

The example and tests run a real Strands agent with a scripted model and an in-memory Pushary transport. They check approve, deny, timeout, unreadable answers and unprotected tools. They do not test live push delivery or a real call.

To run `PusharyApprovals` or `pushary_tool` against the Pushary API without a phone, set `PUSHARY_API_KEY` to a [sandbox key](https://pushary.com/docs/agents/embed-testing?utm_source=github&utm_medium=oss-adapter&utm_campaign=pushary-strands&utm_content=guide#api-sandbox). Any plan or trial can make one. A simulator answers right away, with yes or the first option, and nobody gets a notification. Leave out the `connect` call: a sandbox key can't connect a customer.

## Links

- [Strands Agents section of the adapters guide](https://pushary.com/docs/agents/adapters?utm_source=github&utm_medium=oss-adapter&utm_campaign=pushary-strands&utm_content=readme#strands-agents).
- [Pricing](https://pushary.com/pricing?utm_source=github&utm_medium=oss-adapter&utm_campaign=pushary-strands&utm_content=readme).
- Other adapters: [Pydantic AI](https://github.com/Pushary/pushary-pydantic-ai), [OpenAI Agents SDK](https://github.com/Pushary/pushary-openai-agents), [LangGraph](https://github.com/Pushary/pushary-langgraph), [CrewAI](https://github.com/Pushary/pushary-crewai).
