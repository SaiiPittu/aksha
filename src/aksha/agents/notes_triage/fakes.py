"""The notes-triage agent's offline model: a rule over the messages it was shown. Synthetic.

A test double, deterministic and offline (``RuleGenerationModel``): the next reply is read
from the request's messages alone, so a resumed or replayed window gets the same reply.
It plays the part a live model would, in the order the instructions give:

1. ``list_inputs``; then ``read_document`` on every note (the inputs under a ``notes``
   folder, else every Markdown input);
2. save the triage: each read note whose front matter names a ``candidate`` code, with its
   title (the note's first ``#`` heading) cited to that heading's unit;
3. ``ask`` which candidate matters most, naming each code and title in plain words;
4. once the person answered with a code: save the priority cited to the answer as a
   statement, and the counsel note on that candidate, its points the note's first
   paragraph under ``Problem`` and under ``Mechanism``, each cited to its unit (an answer
   that names no triaged code is asked again);
5. ``send_counsel_note`` with the saved note and ``counsel-primary``, again while the
   result says the approval is waiting; a save's result names its kind, not its version,
   so the note's ref counts this log's saves of it (``notes_triage.counsel_note@v1``);
6. save the handoff from the send's receipt, then ``finish``.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from aksha.runtime.api import GenerationRequest, GenerationResult, RuleGenerationModel, ToolCall

from .agent import NAME

RECIPIENT = "counsel-primary"
_ANSWER = re.compile(r"Q: (.*?)\nA: (.*?)\n\(cite this answer as statement (EX-\d+)\)", re.S)
_CANDIDATE = re.compile(r"^candidate:\s*['\"]?([A-Za-z0-9-]+)", re.M)
POINT_SECTIONS = ("problem", "mechanism")


@dataclass(frozen=True)
class Shown:
    """One earlier call and what the model was shown of it."""

    call: ToolCall
    status: str
    data: Mapping[str, Any]
    spans: tuple[str, ...]


def _shown(call: ToolCall, text: str) -> Shown:
    """The result's status, data and citation span IDs, as the model was shown them."""
    first, _, rest = text.partition("\n")
    try:
        body = json.loads(first)
    except ValueError:
        body = {}
    body = body if isinstance(body, dict) else {}
    data = body.get("data")
    data = data if isinstance(data, dict) else {}
    status = str(body.get("status", "unreadable"))
    if data.get("status") == "waiting":
        status = "waiting"
    spans: tuple[str, ...] = ()
    if rest.strip():
        try:
            cites = json.loads(rest.strip().splitlines()[-1])
        except ValueError:
            cites = {}
        if isinstance(cites, dict):
            spans = tuple(str(s) for s in cites.get("citation_spans") or ())
    return Shown(call, status, data, spans)


@dataclass(frozen=True)
class Unit:
    """A citable passage of a read: its kind, its exact text and its span ID."""

    kind: str
    text: str
    span: str


def _units(read: Shown) -> list[Unit]:
    """Each unit of a ``read_document`` window, with its text cut from the window's lines."""
    lines = read.data.get("lines") or []
    text = "\n".join(str(line[1]) for line in lines)
    base = int(read.data.get("start", 0))
    out: list[Unit] = []
    for row in read.data.get("units") or []:
        n, kind, start, end = int(row[0]), str(row[1]), int(row[4]), int(row[5])
        if n < len(read.spans):
            out.append(Unit(kind, text[start - base : end - base], read.spans[n]))
    return out


@dataclass(frozen=True)
class Note:
    """One read note: its candidate code, its cited title and its cited points."""

    code: str
    title: Unit
    points: tuple[Unit, ...]

    def cite(self, unit: Unit) -> dict[str, Any]:
        """``unit`` as a cited value: its text, cited by its span with the whole unit quoted."""
        return {"value": unit.text.lstrip("# ").strip(),
                "cite": {"span": unit.span, "quote": unit.text}}  # fmt: skip


def _note(read: Shown) -> Note | None:
    """The candidate a read note is about, or None when its front matter names none."""
    text = "\n".join(str(line[1]) for line in read.data.get("lines") or [])
    found = _CANDIDATE.search(text)
    units = _units(read)
    heads = [u for u in units if u.text.startswith("# ")]
    if found is None or not heads:
        return None
    points: list[Unit] = []
    section = ""
    for u in units:
        if u.text.startswith("#"):
            section = u.text.lstrip("# ").strip().lower()
            continue
        if section in POINT_SECTIONS and section not in {p.kind for p in points}:
            points.append(Unit(section, u.text, u.span))
    return Note(found.group(1), heads[0], tuple(points))


def _call(name: str, turn: int, n: int, **args: object) -> ToolCall:
    return ToolCall(f"call-{name}-{turn}-{n}", name, dict(args))


def _ok(shown: Sequence[Shown], name: str, kind: str | None = None) -> list[Shown]:
    return [s for s in shown if s.call.name == name and s.status == "ok"
            and (kind is None or s.call.arguments.get("kind") == kind)]  # fmt: skip


def _note_refs(listing: Shown) -> list[str]:
    rows = [r for r in listing.data.get("inputs") or [] if isinstance(r, dict)]
    marked = [str(r["ref"]) for r in rows if "notes" in str(r.get("ref", "")).split("/")[:-1]]
    if marked:
        return marked
    return [str(r["ref"]) for r in rows if r.get("format") == "markdown"]


NUMBERS = ("", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten")


def _counted(n: int) -> str:
    """The triaged notes as the question counts them: ``the note``, ``the four notes``."""
    if n == 1:
        return "the note"
    return f"the {NUMBERS[n] if n < len(NUMBERS) else n} notes".replace("the  ", "the ")


def _answer(said: str, codes: Sequence[str]) -> tuple[str, str] | None:
    """The code the person's latest answer names, and the statement to cite it by."""
    found = None
    for m in _ANSWER.finditer(said):
        found = m
    if found is None:
        return None
    words = set(re.findall(r"[A-Za-z0-9-]+", found.group(2).upper()))
    named = [c for c in codes if c.upper() in words]
    return (named[0], found.group(3)) if len(named) == 1 else None


class NotesTriagePolicy(RuleGenerationModel):
    """Read, triage, ask, write the counsel note, send it once approved, finish (module doc)."""

    def generate(self, request: GenerationRequest) -> GenerationResult:
        """The next reply, read from the messages alone."""
        said = "\n".join(m.text or "" for m in request.messages if m.role == "user")
        texts = {m.call_id: m.text or "" for m in request.messages if m.role == "tool"}
        calls = [c for m in request.messages for c in m.tool_calls]
        shown = [_shown(c, texts[c.call_id]) for c in calls if c.call_id in texts]
        turn = sum(1 for m in request.messages if m.role == "assistant") + 1

        def reply(*out: ToolCall) -> GenerationResult:
            return GenerationResult(None, tuple(out), "tool_calls")

        listings = _ok(shown, "list_inputs")
        if not listings:
            return reply(_call("list_inputs", turn, 1))
        reads = {str(s.call.arguments.get("ref")): s for s in _ok(shown, "read_document")}
        unread = [r for r in _note_refs(listings[-1]) if r not in reads]
        if unread:
            return reply(*(_call("read_document", turn, n, ref=r)
                           for n, r in enumerate(unread, start=1)))  # fmt: skip
        notes = {n.code: n for n in (_note(s) for s in reads.values()) if n is not None}
        codes = sorted(notes)
        if not _ok(shown, "save_artifact", "triage"):
            content = {"candidates": [{"code": c, "title": notes[c].cite(notes[c].title)}
                                      for c in codes]}  # fmt: skip
            return reply(_call("save_artifact", turn, 1, kind="triage", content=content))
        answered = _answer(said, codes)
        if answered is None:
            listed = "; ".join(f"{c} ({notes[c].cite(notes[c].title)['value']})" for c in codes)
            question = (f"I've gone through {_counted(len(codes))}: {listed}. Which one "
                        "matters most to you for counsel? I'll write the counsel note on that "
                        "one.")  # fmt: skip
            return reply(_call("ask", turn, 1, question=question))
        code, statement = answered
        note = notes[code]
        priority = {"value": code, "cite": {"statement": statement}}
        if not _ok(shown, "save_artifact", "counsel_note"):
            note_content: dict[str, Any] = {
                "candidate": code,
                "title": note.cite(note.title)["value"],
                "points": [note.cite(p) for p in note.points],
                "priority": priority,
            }
            return reply(
                _call("save_artifact", turn, 1, kind="priority", content={"candidate": priority}),
                _call("save_artifact", turn, 2, kind="counsel_note", content=note_content),
            )
        # A save's result names its kind, not its version: the note's ref counts this
        # log's saves of it, as a model reading its own transcript would.
        ref = f"{NAME}.counsel_note@v{len(_ok(shown, 'save_artifact', 'counsel_note'))}"
        sends = [s for s in shown if s.call.name == "send_counsel_note"]
        if not sends or sends[-1].status == "waiting":
            return reply(_call("send_counsel_note", turn, 1, note=ref, recipient=RECIPIENT))
        if not _ok(shown, "save_artifact", "handoff"):
            last = sends[-1]
            handoff: dict[str, Any] = {
                "note": ref,
                "recipient": RECIPIENT,
                "status": "sent" if last.status == "ok" else "held",
            }
            receipt = last.data.get("receipt")
            if isinstance(receipt, Mapping) and receipt.get("message_id"):
                handoff["message_id"] = str(receipt["message_id"])
            return reply(_call("save_artifact", turn, 1, kind="handoff", content=handoff))
        summary = f"counsel note on {code} sent to {RECIPIENT}"
        return reply(_call("finish", turn, 1, summary=summary))


ADAPTERS = {"generate": NotesTriagePolicy()}
