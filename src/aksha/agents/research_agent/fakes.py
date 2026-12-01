"""The research agent's offline model in agent style: one conversation, the workflow's rules.

A test double, deterministic and offline (``RuleGenerationModel``): the next reply is read
from the request's messages alone, so a resumed or replayed window gets the same reply.
It plays the part a live model plays under the agent controller: one actor, ``main``,
works the whole job in one conversation, in the order the instructions give.

It decides nothing of its own. The workflow Research agent's offline model
(``research.fakes``) already holds every reading and saving rule, one Task at a time; this
model replays those rules inside one conversation, a phase per workflow Task:

1. ``scope``, then ``discover``, then one ``evidence`` phase per company key the saved
   competitors list (in their order), then ``voice``, then ``report``.
2. Each call this model makes carries its phase in its call ID (``evidence[k]~t03-1``),
   so the conversation splits back into phases. For the current phase it builds the
   request the workflow Task would have seen: the person's request, the phase's own calls
   and their results, the person's answers (``scope`` only), and the artifacts the Task
   reads. A save's result names its kind, not its content, so before a phase whose Task
   reads a kind this conversation saved, it calls ``read_artifact`` on that kind (again
   whenever a later save moved it on), and shows the phase what that read returned, as
   stored, computed fields included. Those reads are recorded, so the report may cite them.
3. The workflow rules answer that request (``research.fakes``: its parser, its handler per
   Task and its call builder, private names of that module used on purpose, because this
   double replays them rather than copying them). Their ``finish`` closes the phase: the other
   calls of that turn are made, tagged as closing (``~end``), and the next phase starts on
   the next turn. A closing turn whose calls all succeeded ends its phase for good; one
   whose save was refused is answered again by the same rules, as a veto would be.
4. When every phase is closed, ``finish``; the report's closing turn finishes at once.

The saved outputs are therefore the workflow agent's, made under the agent controller:
the same reads, the same cites, the same checks (``agent.py``).
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from aksha.agents.research import fakes as workflow
from aksha.runtime.api import (
    GenerationRequest,
    GenerationResult,
    Message,
    RuleGenerationModel,
    ToolCall,
)

from .agent import NAME

SHARED = "research"
"""The namespace the workflow rules read their artifacts under (``research.scope``)."""
TAG = "~"
"""Separates a call ID's phase from its turn and position."""
CLOSING = "end"
"""Marks a call made in the turn that closes its phase."""
ANSWERS = "Answers from the person:"
READ = "read_artifact"
"""This agent's read of its own saves (``tools.py``): never shown to the workflow rules."""
READS = "Artifacts this Task reads (current versions):"
WRITES: Mapping[str, tuple[str, ...]] = {
    "scope": ("scope",),
    "discover": ("competitors",),
    "evidence": ("profile",),
    "voice": ("needs",),
    "report": ("matrix", "findings", "tests"),
}
"""The kinds each phase saves, as the workflow Tasks declare them."""
TASK_READS: Mapping[str, tuple[str, ...]] = {
    "scope": (),
    "discover": ("scope",),
    "evidence": ("competitors",),
    "voice": ("scope",),
    "report": ("scope", "competitors", "profile", "needs"),
}
"""The kinds each workflow Task reads, so its phase is shown them (``research.agent``)."""


@dataclass
class Phase:
    """One phase's turns: its calls, their results, and whether a closing turn ended it."""

    instance: str
    turns: list[list[tuple[ToolCall, str | None]]] = field(default_factory=list)

    @property
    def task(self) -> str:
        """The workflow Task the phase replays: ``evidence`` for ``evidence[k]``."""
        return self.instance.partition("[")[0]

    def closed(self) -> bool:
        """Whether its last turn closed it and every call of that turn succeeded."""
        if not self.turns:
            return False
        last = self.turns[-1]
        closing = all(c.call_id.rsplit(TAG, 1)[-1] == CLOSING for c, _ in last)
        return closing and all(_status(text) == "ok" for _, text in last)


def _status(text: str | None) -> str:
    """The status a tool result reports (``ok``, ``error``), or ``missing``."""
    if text is None:
        return "missing"
    try:
        shown = json.loads(text.partition("\n")[0])
    except ValueError:
        return "unreadable"
    return str(shown.get("status", "unreadable")) if isinstance(shown, dict) else "unreadable"


@dataclass
class Conversation:
    """The request's messages, split back into the phases that made each call."""

    request: str = ""
    answers: str = ""
    phases: dict[str, Phase] = field(default_factory=dict)
    timeline: list[tuple[int, ToolCall, str | None]] = field(default_factory=list)
    """Every call with its result, by the turn (from 1) that made it."""

    def phase(self, instance: str) -> Phase:
        """The phase ``instance``, empty when it made no call yet."""
        return self.phases.setdefault(instance, Phase(instance))


def _phase_of(call_id: str) -> str:
    return call_id.split(TAG, 1)[0]


def read_conversation(messages: Sequence[Message]) -> Conversation:
    """``messages`` as a :class:`Conversation` (module doc, point 2)."""
    out = Conversation()
    texts = {m.call_id: m.text for m in messages if m.role == "tool"}
    heads = [m.text or "" for m in messages if m.role == "user"]
    for text in heads:
        if text.startswith(ANSWERS):
            out.answers = text
        elif not out.request:
            out.request = text
    turn = 0
    for m in messages:
        if m.role != "assistant":
            continue
        turn += 1
        by_phase: dict[str, list[tuple[ToolCall, str | None]]] = {}
        for c in m.tool_calls:
            by_phase.setdefault(_phase_of(c.call_id), []).append((c, texts.get(c.call_id)))
            out.timeline.append((turn, c, texts.get(c.call_id)))
        for instance, calls in by_phase.items():
            out.phase(instance).turns.append(calls)
    return out


Slot = tuple[str, str | None]
"""A saved slot by local kind and key: ``("profile", "c01-kelvra-systems")``."""


def saved_at(conversation: Conversation) -> dict[Slot, int]:
    """The turn of each slot's latest successful save in this conversation."""
    out: dict[Slot, int] = {}
    for n, c, text in conversation.timeline:
        if c.name == "save_artifact" and _status(text) == "ok":
            key = c.arguments.get("key")
            out[(str(c.arguments.get("kind")), None if key is None else str(key))] = n
    return out


def read_versions(conversation: Conversation) -> dict[Slot, tuple[int, int, Any]]:
    """Each slot's latest version ``read_artifact`` showed: (turn, version, content).

    The version is the store's, so a slot an earlier run saved first reads as its own
    number; whether a read is still current is decided by turn, never by counting saves.
    """
    out: dict[Slot, tuple[int, int, Any]] = {}
    for n, c, text in conversation.timeline:
        if c.name != READ or _status(text) != "ok" or text is None:
            continue
        data = json.loads(text.partition("\n")[0]).get("data", {})
        for v in data.get("versions", ()):
            slot_id, _, version = str(v["ref"]).rpartition("@v")
            kind, _, key = slot_id.partition("/")
            out[(kind.partition(".")[2], key or None)] = (n, int(version), v["content"])
    return out


def _stale(
    kinds: Sequence[str],
    saved: Mapping[Slot, int],
    shown: Mapping[Slot, tuple[int, int, Any]],
) -> list[str]:
    """The kinds among ``kinds`` saved here since this conversation last read them."""
    return [
        k
        for k in kinds
        if any(s[0] == k and shown.get(s, (0, 0, None))[0] <= at for s, at in saved.items())
    ]


def _read_block(task: str, shown: Mapping[Slot, tuple[int, int, Any]]) -> str:
    """The workflow Task's read block, from what ``read_artifact`` showed (module doc)."""
    parts: list[str] = []
    for kind in TASK_READS[task]:
        for (k, key), (_, n, content) in sorted(shown.items(), key=lambda s: str(s[0][1])):
            if k != kind:
                continue
            ref = f"{NAME}.{kind}" + ("" if key is None else f"/{key}") + f"@v{n}"
            parts.append(f"[artifact {ref}, full]\n{json.dumps(content, sort_keys=True)}")
    return "\n\n".join((READS, *parts)) if parts else ""


def _keys(shown: Mapping[Slot, tuple[int, int, Any]]) -> list[str]:
    """The company keys the competitors list as last read, in their order."""
    found = shown.get(("competitors", None))
    companies = found[2].get("companies", []) if found and isinstance(found[2], dict) else []
    return [str(c["key"]) for c in companies if isinstance(c, Mapping) and c.get("key")]


def _phases(shown: Mapping[Slot, tuple[int, int, Any]]) -> list[str]:
    return ["scope", "discover", *(f"evidence[{k}]" for k in _keys(shown)), "voice", "report"]


def _sub_request(
    run: str, phase: Phase, conversation: Conversation, block: str
) -> GenerationRequest:
    """The request the workflow Task of ``phase`` would have been sent (module doc)."""
    messages: list[Message] = [Message("user", conversation.request)]
    if block:
        messages.insert(0, Message("user", block))
    if phase.task == "scope" and conversation.answers:
        messages.append(Message("user", conversation.answers))
    turns = [[(c, t) for c, t in turn if c.name != READ] for turn in phase.turns]
    turns = [turn for turn in turns if turn]
    for turn in turns:
        messages.append(Message("assistant", tool_calls=tuple(c for c, _ in turn)))
        messages += [Message("tool", text, call_id=c.call_id) for c, text in turn if text]
    step = f"{run}/{phase.instance}/t{len(turns) + 1:02d}"
    return GenerationRequest(step, "generate", tuple(messages))


def _shared_names(seen: workflow.Seen) -> None:
    """The rules read ``research.<kind>``; this agent's slots are ``research_agent.<kind>``."""
    for slot in list(seen.artifacts):
        kind, _, rest = slot.partition(".")
        if kind == NAME:
            seen.artifacts[f"{SHARED}.{rest}"] = seen.artifacts[slot]


class ResearchAgentModel(RuleGenerationModel):
    """The workflow Research rules, replayed phase by phase in one conversation (module doc).

    ``queries`` are web searches the task's world suggests (``research.fakes``).
    """

    def __init__(self, queries: Sequence[str] = ()) -> None:
        """A policy that also searches the web for ``queries``."""
        self.queries = tuple(queries)

    def for_world(self, hints: Mapping[str, Any]) -> ResearchAgentModel:
        """This policy told a world's ``hints`` (its ``queries``), as the composition root asks."""
        return type(self)(tuple(str(q) for q in hints.get("queries", ())))

    def generate(self, request: GenerationRequest) -> GenerationResult:
        """The next calls of the first phase not yet closed, else ``finish``."""
        run = request.step_id.partition("/")[0]
        turn = sum(1 for m in request.messages if m.role == "assistant") + 1
        conversation = read_conversation(request.messages)
        saved = saved_at(conversation)
        shown = read_versions(conversation)

        def reply(instance: str, calls: Sequence[ToolCall], suffix: str = "") -> GenerationResult:
            return GenerationResult(None, tuple(
                ToolCall(_call_id(instance, turn, i, suffix), c.name, dict(c.arguments))
                for i, c in enumerate(calls, start=1)
            ), "tool_calls")  # fmt: skip

        if conversation.phase("discover").closed() and _stale(("competitors",), saved, shown):
            return reply("keys", [ToolCall("", READ, {"kind": "competitors"})])
        for instance in _phases(shown):
            phase = conversation.phase(instance)
            if phase.closed():
                continue
            stale = _stale(TASK_READS[phase.task], saved, shown)
            if stale:  # read what the workflow Task would be shown, as it is now
                return reply(instance, [ToolCall("", READ, {"kind": k}) for k in stale])
            sub = _sub_request(run, phase, conversation, _read_block(phase.task, shown))
            seen = workflow.parse(sub)
            seen.queries = self.queries
            _shared_names(seen)
            if seen.pending:  # a cut window: read the rest before concluding anything
                calls = list(workflow._calls(seen, seen.pending).tool_calls)
            else:
                calls = list(workflow._HANDLERS[phase.task](seen).tool_calls)
            closing = any(c.name == "finish" for c in calls)
            last = instance == "report"
            made = [c for c in calls if c.name != "finish" or last]
            if not made:
                continue  # the rules end this phase with nothing to do (no profile to save)
            return reply(instance, made, CLOSING if closing else "")
        summary = "scope, competitors, profiles, needs and the report saved"
        return GenerationResult(
            None, (ToolCall(_call_id("end", turn, 1, CLOSING), "finish", {"summary": summary}),),
            "tool_calls",
        )  # fmt: skip


def _call_id(instance: str, turn: int, n: int, suffix: str) -> str:
    """``evidence[k]~t03-1``, and ``~end`` after it in a phase's closing turn."""
    head = f"{instance}{TAG}t{turn:02d}-{n}"
    return f"{head}{TAG}{suffix}" if suffix else head


ADAPTERS = {
    **workflow.ADAPTERS,
    "generate": ResearchAgentModel(),
}
"""The ``fake`` run mode's model per alias: the readers are the workflow agent's."""
