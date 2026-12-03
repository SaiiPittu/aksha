"""The patent agent's offline model in agent style: one conversation, the workflow's rules.

A test double, deterministic and offline (``RuleGenerationModel``): the next reply is read
from the request's messages alone, so a resumed or replayed window gets the same reply.
It plays the part a live model plays under the agent controller: one actor, ``main``,
works the whole job in one conversation, in the order the instructions give.

It decides nothing of its own. The workflow Patent agent's offline model
(``patent.fakes``) already holds every reading and saving rule, one Task at a time; this
model replays those rules inside one conversation, a phase per workflow Task instance:

1. ``scope``; then ``extract[C]`` for every candidate the saved portfolio lists; then the
   deep work, ``prior_art[C]``, ``compare[C]`` and ``recommend[C]`` for every candidate
   that gets it; then ``table`` and ``select``; then ``prepare[C]``, ``packet[C]`` and
   ``send[C]`` for every candidate the person selected.
2. Above eight candidates the deep work follows the board: ``read_board`` shows which
   candidates have deep work and the goal; when the goal is the supervisor's to clear, the
   workflow supervisor's rule (``PatentFake._candidate``) answers the board, and its
   ``commit_round`` is made here. The board is read again once the deep work it named is
   done, so the audit's misses are re-opened as the workflow supervisor re-opens them.
3. Each call this model makes carries its phase in its call ID (``prior_art[C1]~t07-1``),
   so the conversation splits back into phases. For the current phase it builds the
   request the workflow Task would have seen: the person's request, the phase's own calls
   and their results, the person's answers to the questions this phase asked, and the
   artifacts the Task reads. What was saved is not shown again, so before a phase whose
   Task reads a slot this conversation saved since it last read it, it calls
   ``read_artifact`` (one key, or every key of a kind the Task reads whole) and shows the
   phase what that read returned, as stored. Those reads are recorded, so a later save may
   cite them.
4. The workflow rules answer that request (``patent.fakes``: its parser and its handler
   per Task, private names of that module used on purpose, because this double replays them
   rather than copying them). Their ``finish`` closes the phase: the other calls of that
   turn are made, tagged as closing (``~end``), and the next phase starts on the next turn.
   A closing turn whose calls all succeeded ends its phase for good; one whose save was
   refused is answered again by the same rules, as a veto would be. An ``ask`` names its
   person point by the phase: ``extraction`` while extracting, ``selection`` at the table.
5. When every phase is closed, ``finish``.

The saved outputs are therefore the workflow agent's, made under the agent controller:
the same reads, the same quotes, the same checks (``agent.py``).
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from aksha.agents.patent import fakes as workflow
from aksha.agents.patent import fakes_views
from aksha.agents.patent.portfolio import SUPERVISE_ABOVE
from aksha.agents.patent.rules import RESEARCH_KINDS
from aksha.runtime.api import (
    RECITATION,
    GenerationRequest,
    GenerationResult,
    Message,
    RuleGenerationModel,
    ToolCall,
)

from .tools import NAME

SHARED = "patent"
"""The namespace the workflow rules read their artifacts under (``patent.extraction``)."""
TAG = "~"
"""Separates a call ID's phase from its turn and position."""
CLOSING = "end"
"""Marks a call made in the turn that closes its phase."""
ANSWERS = "Answers from the person:"
READ = "read_artifact"
BOARD = "read_board"
OWN = frozenset({READ, BOARD})
"""This agent's own read tools: never shown to the workflow rules as a Task's calls."""
READS = "Artifacts this Task reads (current versions):"
ALL = "*"
"""A read of every key of a kind (the workflow's ``keys="all"``, or an un-keyed kind)."""
TASK_READS: Mapping[str, tuple[tuple[str, bool], ...]] = {
    "scope": (),
    "extract": (("portfolio", False),),
    "prior_art": (("extraction", True), ("portfolio", False)),
    "compare": (("extraction", True), ("prior_art", True)),
    "recommend": (
        ("extraction", True), ("comparison", True), ("portfolio", False),
        *((k, False) for k in RESEARCH_KINDS),
    ),
    "table": (("recommendation", False), ("extraction", False), ("directive", False),
              ("round", False)),
    "select": (("table", False), ("recommendation", False)),
    "prepare": (("extraction", True), ("comparison", True), ("recommendation", True),
                ("prior_art", True), ("portfolio", False)),
    "packet": (("form", False), ("comparison", True), ("recommendation", True),
               ("extraction", True), ("prior_art", True), ("portfolio", False)),
    "send": (("packet", True), ("portfolio", False)),
}  # fmt: skip
"""What each workflow Task reads (``patent.agent``): a kind at the phase's own key
(``True``), or every key of it (``False``), so its phase is shown the same versions."""
POINTS = {"extract": "extraction", "select": "selection"}
"""The person point a phase's ``ask`` names (``agent.AGENT``'s asking milestones)."""
DEEP = ("prior_art", "compare", "recommend")
PER_SELECTED = ("prepare", "packet", "send")
SAVES_OF = {"fill_form": ("form",), "commit_round": ("directive", "round")}
"""The kinds a tool other than ``save_artifact`` saves when it succeeds."""
BOARD_READS = ("portfolio", "extraction", "recommendation", "directive", "round")
"""What the board is computed from: a save of one of these makes a board read stale."""
BY_KEY = frozenset({"extraction", "recommendation"})
"""Per-candidate kinds a Task reads whole: read here one key at a time."""


def _status(text: str | None) -> str:
    """The status a tool result reports (``ok``, ``error``), or ``missing``."""
    if text is None:
        return "missing"
    try:
        shown = json.loads(text.partition("\n")[0])
    except ValueError:
        return "unreadable"
    return str(shown.get("status", "unreadable")) if isinstance(shown, dict) else "unreadable"


def _data(text: str | None) -> dict[str, Any]:
    try:
        shown = json.loads((text or "").partition("\n")[0])
    except ValueError:
        return {}
    data = shown.get("data") if isinstance(shown, dict) else None
    return data if isinstance(data, dict) else {}


@dataclass
class Phase:
    """One phase's turns: its calls, their results, and whether a closing turn ended it."""

    instance: str
    turns: list[list[tuple[ToolCall, str | None]]] = field(default_factory=list)

    @property
    def task(self) -> str:
        """The workflow Task the phase replays: ``prior_art`` for ``prior_art[C1]``."""
        return self.instance.partition("[")[0]

    @property
    def key(self) -> str | None:
        """The candidate the phase works on, or None."""
        found = re.match(r"^[^\[]+\[([^\]]+)\]$", self.instance)
        return found.group(1) if found else None

    def closed(self) -> bool:
        """Whether its last turn closed it and every call of that turn succeeded."""
        if not self.turns:
            return False
        last = self.turns[-1]
        closing = all(c.call_id.rsplit(TAG, 1)[-1] == CLOSING for c, _ in last)
        return closing and all(_status(text) == "ok" for _, text in last)


Slot = tuple[str, str | None]
"""A slot by local kind and key (``("extraction", "C1")``); key ``ALL`` for a whole kind."""


@dataclass
class Conversation:
    """The request's messages, split back into the phases that made each call."""

    request: str = ""
    answers: list[tuple[str, str]] = field(default_factory=list)
    """Every ``(question, answer)`` the person gave, in order."""
    phases: dict[str, Phase] = field(default_factory=dict)
    timeline: list[tuple[int, ToolCall, str | None]] = field(default_factory=list)
    """Every call with its result, by the turn (from 1) that made it."""

    def phase(self, instance: str) -> Phase:
        """The phase ``instance``, empty when it made no call yet."""
        return self.phases.setdefault(instance, Phase(instance))


def _phase_of(call_id: str) -> str:
    return call_id.split(TAG, 1)[0]


def _pairs(text: str) -> list[tuple[str, str]]:
    """The ``Q:``/``A:`` pairs of an answers notice, in order."""
    out: list[tuple[str, str]] = []
    question: str | None = None
    for line in text.splitlines():
        if line.startswith("Q: "):
            question = line[3:]
        elif line.startswith("A: ") and question is not None:
            out.append((question, line[3:]))
            question = None
    return out


def read_conversation(messages: Sequence[Message]) -> Conversation:
    """``messages`` as a :class:`Conversation` (module doc, point 3)."""
    out = Conversation()
    texts = {m.call_id: m.text for m in messages if m.role == "tool"}
    for m in messages:
        text = m.text or ""
        if m.role != "user":
            continue
        if text.startswith(ANSWERS):
            for pair in _pairs(text):
                if pair not in out.answers:
                    out.answers.append(pair)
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


def _local(kind: str) -> str:
    """A full kind name as the rules' tables name it: this agent's by local name."""
    return kind.partition(".")[2] if kind.startswith(f"{NAME}.") else kind


@dataclass
class Knowledge:
    """What the conversation saved and read, by turn (module doc, point 3)."""

    saved_slot: dict[Slot, int] = field(default_factory=dict)
    saved_kind: dict[str, int] = field(default_factory=dict)
    tried: dict[Slot, int] = field(default_factory=dict)
    """The turn of the latest ``read_artifact`` of each slot (or whole kind), shown or not."""
    shown: dict[Slot, tuple[int, str, Any]] = field(default_factory=dict)
    """Each slot's latest version a read showed: (turn, ref, content)."""
    board: tuple[int, str] | None = None
    """The latest board read: (turn, text)."""

    def save(self, turn: int, kind: str, key: str | None, *, slot: bool = True) -> None:
        """Record a save of ``kind`` at ``turn``, and of its slot at ``key`` when ``slot``."""
        self.saved_kind[kind] = max(turn, self.saved_kind.get(kind, 0))
        if slot:
            self.saved_slot[(kind, key)] = turn

    def stale(self, kind: str, key: str | None) -> bool:
        """Whether a phase reading ``(kind, key)`` (``key`` ALL: the whole kind) must read it."""
        whole = self.tried.get((kind, ALL))
        if key == ALL:
            return whole is None or whole <= self.saved_kind.get(kind, 0)
        last = max(self.tried.get((kind, key), 0), whole or 0)
        if not last:
            return True
        saved = self.saved_slot.get((kind, key), self.saved_kind.get(kind, 0))
        return last <= saved

    def board_stale(self) -> bool:
        """Whether something the board is computed from was saved since it was last read."""
        if self.board is None:
            return True
        return any(self.board[0] <= self.saved_kind.get(k, 0) for k in BOARD_READS)


def knowledge(conversation: Conversation) -> Knowledge:
    """Every save, read and board read of ``conversation``, by turn."""
    out = Knowledge()
    for n, c, text in conversation.timeline:
        if c.name == READ:  # tried, whether or not anything was saved there yet
            key = c.arguments.get("key")
            out.tried[(_local(str(c.arguments["kind"])), ALL if key is None else key)] = n
        if _status(text) != "ok":
            continue
        if c.name == "save_artifact":
            key = c.arguments.get("key")
            out.save(n, str(c.arguments.get("kind")), None if key is None else str(key))
        elif c.name in SAVES_OF:  # its slots' keys are the tool's, not the call's
            for kind in SAVES_OF[c.name]:
                out.save(n, kind, None, slot=False)
        elif c.name == "ask" and c.arguments.get("point") == POINTS["select"]:
            out.save(n, "selection", None)  # the runtime saves it from the answer
        elif c.name == READ:
            for v in _data(text).get("versions", ()):
                slot_id, _, _ = str(v["ref"]).rpartition("@v")
                kind, _, rest = slot_id.partition("/")
                out.shown[(_local(kind), rest or None)] = (n, str(v["ref"]), v["content"])
        elif c.name == BOARD:
            out.board = (n, str(_data(text).get("board", "")))
    return out


def _needed(phase: Phase, candidates: Sequence[str] = ()) -> list[Slot]:
    """The slots ``phase``'s workflow Task reads: at its own key, or every key.

    Every key of a per-candidate kind is read one candidate at a time (``BY_KEY``): one
    read of twenty extractions would be cut at the result cap.
    """
    out: list[Slot] = []
    for kind, own in TASK_READS[phase.task]:
        if own:
            out.append((kind, phase.key))
        elif kind in BY_KEY and candidates:
            out += [(kind, c) for c in candidates]
        else:
            out.append((kind, ALL))
    return out


def _read_block(phase: Phase, known: Knowledge) -> str:
    """The workflow Task's read block, from what ``read_artifact`` showed (module doc)."""
    parts: list[str] = []
    for kind, key in [(k, phase.key if own else ALL) for k, own in TASK_READS[phase.task]]:
        for (k, at), (_, ref, content) in sorted(known.shown.items(), key=lambda s: str(s[0])):
            if k == kind and (key == ALL or at == key):
                parts.append(f"[artifact {ref}, full]\n{json.dumps(content, sort_keys=True)}")
    return "\n\n".join((READS, *parts)) if parts else ""


def _sub_request(
    run: str, phase: Phase, conversation: Conversation, block: str, recitation: str = ""
) -> GenerationRequest:
    """The request the workflow Task of ``phase`` would have been sent (module doc)."""
    messages: list[Message] = [Message("user", conversation.request)]
    if block:
        messages.insert(0, Message("user", block))
    if recitation:
        messages.append(Message("user", f"{RECITATION}\n{recitation}"))
    asked = [str(c.arguments.get("question", "")) for turn in phase.turns for c, _ in turn
             if c.name == "ask"]  # fmt: skip
    mine = [(q, a) for q, a in conversation.answers if q in asked]
    if mine:
        lines = [f"Q: {q}\nA: {a}" for q, a in mine]
        messages.append(Message("user", "\n".join((ANSWERS, *lines))))
    turns = [[(c, t) for c, t in turn if c.name not in OWN] for turn in phase.turns]
    turns = [turn for turn in turns if turn]
    for turn in turns:
        messages.append(Message("assistant", tool_calls=tuple(c for c, _ in turn)))
        messages += [Message("tool", text, call_id=c.call_id) for c, text in turn if text]
    step = f"{run}/{phase.instance}/t{len(turns) + 1:02d}"
    return GenerationRequest(step, "generate", tuple(messages))


def _shared_names(ctx: workflow.Context) -> None:
    """The rules read ``patent.<kind>``; this agent's slots are ``patent_agent.<kind>``."""
    for slot in list(ctx.reads):
        kind, _, rest = slot.partition(".")
        if kind == NAME:
            ctx.reads[f"{SHARED}.{rest}"] = ctx.reads[slot]


def rules_reply(rules: workflow.PatentFake, request: GenerationRequest) -> GenerationResult:
    """The workflow model's reply to ``request``: ``PatentFake.generate``, this namespace's.

    The same loop as ``PatentFake.generate`` (a rule that asks for a view of the inputs
    reads them first and works the view out in the same turn), over a parse whose reads
    are also named in the workflow agent's namespace.
    """
    ctx = workflow.parse(request)
    _shared_names(ctx)
    handler = getattr(rules, f"_{ctx.task}", None)
    if handler is None:
        return GenerationResult(None, (ToolCall("x", "finish", {}),), "tool_calls")
    world = None
    for _ in range(12):
        result: GenerationResult = handler(ctx)
        wanted = [c for c in result.tool_calls if c.name in fakes_views.VIEWS]
        if not wanted:
            return result
        linked = [str(c.arguments["path"]) for c in wanted if c.name == "read_linked"]
        needed = fakes_views.reads_needed(ctx.results, ctx.task, ctx.key, linked)
        if needed:
            return GenerationResult(None, tuple(
                ToolCall(f"call-{n}-{i}", n, a) for i, (n, a) in enumerate(needed, 1)
            ), "tool_calls")  # fmt: skip
        if world is None or linked:
            world = fakes_views.world_of(ctx.results, fakes_views.readers(), ctx.task)
        for c in wanted:
            query = fakes_views.listing_query(ctx.results, ctx.task)
            got = fakes_views.view(world, c.name, c.arguments, query)
            ctx.results.append((c.name, dict(c.arguments), got))
        done = {(n, json.dumps(a, sort_keys=True)) for n, a, _ in ctx.results}
        rest = [
            c for c in result.tool_calls
            if c.name not in fakes_views.VIEWS
            and (c.name, json.dumps(dict(c.arguments), sort_keys=True)) not in done
        ]  # fmt: skip
        if rest:
            return GenerationResult(None, tuple(rest), "tool_calls")
    return GenerationResult(None, (ToolCall("x", "finish", {}),), "tool_calls")


def _board_rows(text: str) -> list[dict[str, Any]]:
    return [json.loads(line) for line in text.splitlines() if line.startswith("{")]


def _goal(text: str) -> str:
    return next((line[5:] for line in text.splitlines() if line.startswith("GOAL ")), "")


class PatentAgentModel(RuleGenerationModel):
    """The workflow Patent rules, replayed phase by phase in one conversation (module doc)."""

    def __init__(self) -> None:
        """The workflow agent's rule model, whose handlers answer each phase."""
        self.rules = workflow.PatentFake()

    def generate(self, request: GenerationRequest) -> GenerationResult:
        """The next calls of the first phase not yet closed, else ``finish``."""
        run = request.step_id.partition("/")[0]
        turn = sum(1 for m in request.messages if m.role == "assistant") + 1
        conversation = read_conversation(request.messages)
        known = knowledge(conversation)

        def reply(instance: str, calls: Sequence[ToolCall], suffix: str = "") -> GenerationResult:
            return GenerationResult(None, tuple(
                ToolCall(_call_id(instance, turn, i, suffix), c.name, dict(c.arguments))
                for i, c in enumerate(calls, start=1)
            ), "tool_calls")  # fmt: skip

        def read(instance: str, slots: Sequence[Slot]) -> GenerationResult:
            calls = [ToolCall("", READ, {"kind": k} if key == ALL else {"kind": k, "key": key})
                     for k, key in slots]  # fmt: skip
            return reply(instance, calls)

        candidates: list[str] = []

        def work(instance: str) -> GenerationResult | None:
            """The phase's next reply, or None when it is closed or has nothing to do."""
            phase = conversation.phase(instance)
            if phase.closed():
                return None
            stale = [s for s in _needed(phase, candidates) if known.stale(*s)]
            if stale:  # read what the workflow Task would be shown, as it is now
                return read(instance, stale)
            sub = _sub_request(run, phase, conversation, _read_block(phase, known))
            calls = list(rules_reply(self.rules, sub).tool_calls)
            closing = any(c.name == "finish" for c in calls)
            made = [_pointed(c, phase.task) for c in calls if c.name != "finish"]
            if not made:
                return None  # the rules end this phase with nothing to do
            return reply(instance, made, CLOSING if closing else "")

        def first(instances: Sequence[str]) -> GenerationResult | None:
            for instance in instances:
                found = work(instance)
                if found is not None:
                    return found
            return None

        found = work("scope")
        if found is not None:
            return found
        if known.stale("portfolio", ALL):
            return read("keys", [("portfolio", ALL)])
        portfolio = known.shown.get(("portfolio", None))
        candidates += [str(c) for c in (portfolio[2] if portfolio else {}).get("candidates", ())]
        found = first([f"extract[{c}]" for c in candidates])
        if found is not None:
            return found
        if len(candidates) > SUPERVISE_ABOVE:
            deep = self._deep_from_board(known, conversation)
            if isinstance(deep, GenerationResult):
                return reply(*self._tagged(deep))
        else:
            deep = candidates
        found = first([f"{t}[{c}]" for c in deep for t in DEEP])
        if found is not None:
            return found
        found = first(["table"])
        if found is not None:
            return found
        table = known.shown.get(("table", None))
        rows = list((table[2] if table else {}).get("rows", ()))
        asked = any(c.name == "ask" for t in conversation.phase("select").turns for c, _ in t)
        if table is not None and not rows and not asked:
            # Nothing to choose: ask anyway, so the runtime records the empty choice.
            question = (f"Nothing made the cut this time {workflow.table_mark(table[1])}, so "
                        "there's no candidate to prepare for counsel. I'll record that and "
                        "stop here.")  # fmt: skip
            return reply("select", [ToolCall("", "ask", {"question": question,
                                                         "point": POINTS["select"]})])  # fmt: skip
        found = first(["select"])
        if found is not None:
            return found
        if known.stale("selection", ALL):
            return read("selected", [("selection", ALL)])
        chosen = known.shown.get(("selection", None))
        selected = [str(c) for c in (chosen[2] if chosen else {}).get("selected", ())]
        found = first([f"{t}[{c}]" for c in selected for t in PER_SELECTED])
        if found is not None:
            return found
        summary = "portfolio, extractions, deep work, table, selection and packets saved"
        return GenerationResult(
            None, (ToolCall(_call_id("end", turn, 1, CLOSING), "finish", {"summary": summary}),),
            "tool_calls",
        )  # fmt: skip

    def _deep_from_board(
        self, known: Knowledge, conversation: Conversation
    ) -> list[str] | GenerationResult:
        """The candidates with deep work, by the board; or the board read or commit to make.

        The board is read when none was read yet, or when it is stale and the deep work it
        named is all done. A fresh board whose goal is the supervisor's to clear is answered
        by the workflow supervisor's rule; its ``commit_round`` is made.
        """
        if known.board is None:
            return GenerationResult(None, (ToolCall("board", BOARD, {}),), "tool_calls")
        text = known.board[1]
        deep = sorted(str(r["key"]) for r in _board_rows(text) if r.get("tier") == "deep")
        open_work = any(not conversation.phase(f"{t}[{c}]").closed() for c in deep for t in DEEP)
        if known.board_stale():
            if open_work:
                return deep
            return GenerationResult(None, (ToolCall("board", BOARD, {}),), "tool_calls")
        if _goal(text).startswith("[supervisor]"):
            sub = _sub_request("R", Phase("candidate"), Conversation(conversation.request),
                               "", recitation=text)  # fmt: skip
            calls = [c for c in rules_reply(self.rules, sub).tool_calls if c.name != "finish"]
            return GenerationResult(None, tuple(calls), "tool_calls")
        return deep

    @staticmethod
    def _tagged(result: GenerationResult) -> tuple[str, Sequence[ToolCall]]:
        """A board read under ``board``, a commit under ``candidate``."""
        instance = "board" if any(c.name == BOARD for c in result.tool_calls) else "candidate"
        return instance, result.tool_calls


def _pointed(call: ToolCall, task: str) -> ToolCall:
    """An ``ask`` names the person point of its phase (module doc, point 4)."""
    if call.name != "ask" or task not in POINTS:
        return call
    return ToolCall(call.call_id, call.name, {**call.arguments, "point": POINTS[task]})


def _call_id(instance: str, turn: int, n: int, suffix: str) -> str:
    """``prior_art[C1]~t07-1``, and ``~end`` after it in a phase's closing turn."""
    head = f"{instance}{TAG}t{turn:02d}-{n}"
    return f"{head}{TAG}{suffix}" if suffix else head


ADAPTERS = {
    **workflow.ADAPTERS,
    "generate": PatentAgentModel(),
}
"""The ``fake`` run mode's model per alias: the readers are the workflow agent's."""
