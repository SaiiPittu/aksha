"""The agent-style toy's fake model: a rule over the request and the results it was shown.

Deterministic and offline (``RuleGenerationModel``): the next reply is read from the
messages alone, so a replay of the same window gets the same reply. Synthetic.

The script, as a model would choose it: ask the person for a tone; then save one line per
note the request lists, the summary covering every line, and ask to publish the summary;
call ``publish`` again while its last result says the approval is waiting; finish once it
says ``ok``. A ``publish`` that came back with an error finishes without publishing.
"""

from __future__ import annotations

import json

from aksha.runtime.api import GenerationRequest, GenerationResult, RuleGenerationModel, ToolCall

NOTES_MARKER = "notes:"


def _call(name: str, turn: int, n: int, **args: object) -> ToolCall:
    return ToolCall(f"call-{name}-{turn}-{n}", name, dict(args))


def _status(text: str) -> str:
    """The ``status`` of a tool result as the model was shown it (its first JSON line)."""
    try:
        shown = json.loads(text.split("\n", 1)[0])
    except ValueError:
        return "unreadable"
    if not isinstance(shown, dict):
        return "unreadable"
    data = shown.get("data")
    if isinstance(data, dict) and data.get("status") == "waiting":
        return "waiting"
    return str(shown.get("status", "unreadable"))


def note_keys(said: str) -> tuple[str, ...]:
    """The note keys the request lists after ``notes:``, in order."""
    for line in said.splitlines():
        at = line.lower().find(NOTES_MARKER)
        if at >= 0:
            rest = line[at + len(NOTES_MARKER) :].replace(",", " ").replace(".", " ")
            return tuple(k for k in rest.split() if k)
    return ()


def line_for(key: str) -> str:
    """The one line the fake writes for note ``key``."""
    return f"note {key} in one line"


def summary_text(keys: tuple[str, ...]) -> str:
    """The summary the fake writes: every line, joined."""
    return "; ".join(line_for(k) for k in keys)


class ToyAgentPolicy(RuleGenerationModel):
    """Ask, save, publish once approved, finish (module doc)."""

    def generate(self, request: GenerationRequest) -> GenerationResult:
        """The next reply, read from the messages alone."""
        said = "\n".join(m.text or "" for m in request.messages if m.role == "user")
        results = {m.call_id: m.text or "" for m in request.messages if m.role == "tool"}
        calls = [c for m in request.messages for c in m.tool_calls]
        turn = sum(1 for m in request.messages if m.role == "assistant") + 1
        if not any(c.name == "ask" for c in calls):
            ask = _call("ask", turn, 1, question="Which tone should the summary take?")
            return GenerationResult(None, (ask,), "tool_calls")
        keys = note_keys(said)
        saved = [
            c
            for c in calls
            if c.name == "save_artifact"
            and c.arguments.get("kind") == "summary"
            and _status(results.get(c.call_id, "")) == "ok"
        ]
        if not saved:
            out = [
                _call("save_artifact", turn, n, kind="line", key=k, content={"line": line_for(k)})
                for n, k in enumerate(keys, start=1)
            ]
            out.append(_call("save_artifact", turn, len(out) + 1, kind="summary",
                             content={"text": summary_text(keys)}))  # fmt: skip
            out.append(_call("publish", turn, len(out) + 1, text=summary_text(keys)))
            return GenerationResult(None, tuple(out), "tool_calls")
        publishes = [c for c in calls if c.name == "publish"]
        last = _status(results.get(publishes[-1].call_id, "")) if publishes else "ok"
        if last == "waiting":
            again = _call("publish", turn, 1, text=summary_text(keys))
            return GenerationResult(None, (again,), "tool_calls")
        summary = "published" if last == "ok" else f"publish failed: {last}"
        return GenerationResult(None, (_call("finish", turn, 1, summary=summary),), "tool_calls")


ADAPTERS = {"generate": ToyAgentPolicy()}
