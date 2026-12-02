"""The patent agent in agent style: milestones instead of a Task tree (ADR-P32 stage 14).

The same work as the workflow Patent agent (``aksha.agents.patent``), under the agent
controller: one actor, ``main``, takes the turns and chooses each step, and the stop gate
checks the milestones when it calls ``finish``. It declares the same artifact kinds,
tools, sources, reads, model aliases and checks as the workflow agent, and the same two
person points: the missing-detail question while extracting, and the choice of which
candidates go to counsel, whose options code builds and whose answer the runtime saves.
The send keeps its approval rule and its outbox key, so a packet is sent once, and only
after a person approved that exact version and recipient. The shipped ``patent`` folder is
not edited (ADR-P32 T12): this folder imports its modules, and the loader hashes that
folder into this agent's definition.

Milestones, as the stop gate checks them (the workflow agent's Tasks, by the same checks):

1. ``portfolio`` (``checks.portfolio_saved``): the candidates and the plan.
2. ``extraction``, one per candidate the portfolio lists (``checks.extraction_saved``).
   Its person point (``ask(point="extraction")``) is the missing-detail question.
3. ``prior_art``, ``comparison`` and ``recommendation``, one per candidate that gets deep
   work (``DEEP``, the workflow deep tier's key filter, ``portfolio.not_deep``): every
   candidate when there are at most eight, else the admitted ones plus the audit sample.
4. ``audit`` (``checks.audit_sample_covered``, this folder's): the supervisor's goal and
   the audit sample's deep work. Above eight candidates ``main`` reads the board
   (``read_board``) and decides with ``commit_round``, whose caps are code's.
5. ``table`` (``checks.table_saved``): one row per recommendation, and the review when
   the candidates were decided.
6. ``selection`` (``chosen_by_person``): its person point (``ask(point="selection")``)
   is the workflow select Task's choice, the same options and the same runtime save.
7. ``forms``, ``packet`` and ``handoff``, one per selected candidate.

``after`` is the workflow's order, and the agent controller enforces it at the save
(ADR-P32 D18): a form filled before the person's selection is saved is refused
``requires_unmet``, and a form, packet or handoff for a candidate the person did not
select is refused ``not_selected``. Not yet built for agent logs, so out of scope here:
invalidation and rebuild after an input changes (stage 10; this agent runs with
``invalidation="off"``, where the workflow Patent rebuilds and puts an approved packet
that moved back to the person), child logs for the per-candidate work and for a supervisor
that reads only the board (stage 9; ``main`` does every candidate's work in its own
conversation, and the board leaves out the spend per candidate), and the pinned block and
rolling summaries that carry one conversation past masking (stage 8; ``CONTEXT`` turns
masking and summaries off).
"""

from __future__ import annotations

from aksha.agents.patent import agent as workflow
from aksha.agents.patent import checks as shared
from aksha.extensions.portfolio import not_deep
from aksha.runtime.api import (
    Agent,
    Budget,
    ContextPolicy,
    DeclaredInterrupt,
    Milestone,
    ToolUse,
    artifact_keys,
    chosen_by_person,
)

from . import checks
from .tools import NAME, SPEC, build_tools

SELECT_CHOICE: DeclaredInterrupt = next(
    t.interrupt for t in workflow.tasks() if t.id == "select" and t.interrupt is not None
)
"""The workflow select Task's choice: options built by code from the table and the
recommendations (``rules.selection_options``), any subset, saved by the runtime
(``rules.selection_from_answer``)."""
MISSING_DETAIL: DeclaredInterrupt = workflow.EXTRACT.interrupt or DeclaredInterrupt(
    "input", "missing detail"
)
"""The workflow extract Task's question for a value a note leaves undecided."""

CANDIDATES = artifact_keys("portfolio", "candidates")
DEEP = artifact_keys("portfolio", "candidates", unless=not_deep(SPEC))
"""The candidates that get deep work: the workflow deep tier's key filter over this
agent's directives and rounds (every candidate at or below eight)."""
SELECTED = artifact_keys("selection", "selected")

CONTEXT = ContextPolicy(
    result_cap_chars=60_000,
    read_cap_chars=60_000,
    read_block_cap_chars=200_000,
    context_limit_chars=8_000_000,
    high_water_chars=7_000_000,
    low_water_chars=6_000_000,
    masking=False,
    summary=None,
)
"""One conversation holds the whole job, so the window is the run's whole transcript.

Masking and summaries are off: a masked result or a summarised turn is gone from the
window, and what carries an agent log past them is stage 8 of ADR-P32. The caps on one
result and one read are the workflow agent's; the window is sized for the twenty-candidate
portfolio, whose whole job is one conversation here."""

PURPOSE = (
    "Runs the workflow counsel-review agent's job as an agent-style sibling (ADR-P32 stage "
    "14), started only by naming it with --agent; until the switch, requests that name no "
    "agent go to the workflow agents."
)
"""The router reads purposes to pick an agent for a request that names none. This one
shares no word a request for counsel review uses with the workflow agent's purpose, so
the router keeps serving the workflow agent until the switch (ADR-P32 stage 16)."""

AGENT = Agent(
    name=NAME,
    controller="agent",
    purpose=PURPOSE,
    instructions="prompts/instructions.md",
    reads=workflow.AGENT.reads,
    artifacts=workflow.AGENT.artifacts,
    tools=(*build_tools(), ToolUse("save_artifact")),
    milestones=(
        Milestone("portfolio", writes=("portfolio",), check=shared.portfolio_saved),
        Milestone(
            "extraction",
            writes=("extraction",),
            check=shared.extraction_saved,
            for_each=CANDIDATES,
            after=("portfolio",),
            asks=MISSING_DETAIL,
        ),
        Milestone(
            "prior_art",
            writes=("prior_art",),
            check=shared.prior_art_saved,
            for_each=DEEP,
            after=("extraction",),
        ),
        Milestone(
            "comparison",
            writes=("comparison",),
            check=shared.comparison_saved,
            for_each=DEEP,
            after=("prior_art",),
        ),
        Milestone(
            "recommendation",
            writes=("recommendation",),
            check=shared.recommendation_follows_rules,
            for_each=DEEP,
            after=("comparison",),
        ),
        Milestone(
            "audit",
            writes=("directive", "round"),
            check=checks.audit_sample_covered,
            after=("extraction",),
        ),
        Milestone("table", writes=("table",), check=shared.table_saved, after=("recommendation",)),
        Milestone(
            "selection",
            writes=("selection",),
            check=chosen_by_person,
            asks=SELECT_CHOICE,
            after=("table",),
        ),
        Milestone(
            "forms",
            writes=("form",),
            check=shared.forms_filled,
            for_each=SELECTED,
            after=("selection",),
        ),
        Milestone(
            "packet",
            writes=("packet",),
            check=shared.packet_saved,
            for_each=SELECTED,
            after=("forms",),
        ),
        Milestone(
            "handoff",
            writes=("handoff",),
            check=shared.handoff_recorded,
            for_each=SELECTED,
            after=("packet",),
        ),
    ),
    model_aliases=workflow.MODEL_ALIASES,
    budget=Budget(model_turns=400, tool_calls=2_000),
    context_policy=CONTEXT,
    sources=workflow.AGENT.sources,
    extensions=("portfolio",),
)
"""The patent agent in agent style (module doc). Synthetic worlds only.

Declarations are here, the one check of its own in ``checks.py``, its tools in
``tools.py`` and the offline rule-based model, a test double, in ``fakes.py``; everything
else is the workflow agent's.
"""
