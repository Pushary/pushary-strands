# Changelog

## 0.1.2

Security: an earlier yes can no longer approve a new tool call that arrives with the same id. Some models repeat tool call ids. Kimi names a call `functions.issue_refund:0` or `issue_refund:0`, so a second conversation can bring back the same id for the same action. Pushary then returned the stored answer: nobody was asked, and after a yes the tool ran. If your agent uses such a model, upgrade now.

- Affected: `PusharyApprovals` in 0.1.1. It told conversations apart by the agent's `agent_id`, which is `default` unless you set one. The person, the tool and the input had to match. A stored answer lasts as long as the decision is kept on Partner Launch, Growth and Scale, and 24 hours on other plans.
- Not affected: agents that only use OpenAI, Anthropic or Google models. Those give every call a unique id.
- Every call now gets its own question. A call that a hook retries, or that Strands resumes after an interrupt, still keeps its answer. If you copy a saved session while a call waits and resume both copies, one answer counts for both.
- On Strands 1.44 to 1.46, a call resumed after an interrupt now asks again, because those versions give messages no id. Strands 1.47 or later keeps the answer.
