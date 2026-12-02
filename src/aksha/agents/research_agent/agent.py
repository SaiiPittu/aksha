"""The research agent in agent style: milestones instead of a Task tree (ADR-P32 stage 13).

The same work as the workflow Research agent (``aksha.agents.research``), under the agent
controller: one actor, ``main``, takes the turns and chooses each step, and the stop gate
checks the milestones when it calls ``finish``. It declares the same artifact kinds,
relations, tools, sources, model aliases and completion check as the workflow agent, and
reuses its check functions, so the saved outputs mean the same thing under either
controller. The shipped ``research`` folder is not edited (ADR-P32 T12): this folder
imports its modules, and the loader hashes that folder into this agent's definition.

Milestones, as the stop gate checks them (the workflow agent's Tasks, by the same checks):

1. ``scope`` (``checks.scope_done``): the plan, the boundary, the dimensions and themes,
   the segment and geography with their basis. Its person point is the scope question.
2. ``competitors`` (``checks.discover_done``, this folder's version): one record per
   company, merged only with a relation and its excerpt; an empty comparison accounts for
   every record the log read that no step classified as a kind that does not sell (T8).
3. ``profiles``, one per company key the competitors list (``checks.profile_done``).
4. ``needs`` (``checks.needs_done``): the review sample and one need per scope theme.
5. ``report`` (``checks.report_done``), the finalizer: the matrix, findings and tests.

``after`` is the workflow's order, and the agent controller enforces it at the save
(ADR-P32 D18): a profile saved before the competitors list is met, or the report before
every profile and the needs, is refused ``requires_unmet``. Not yet built for agent logs,
so out of scope here: invalidation and rebuild after an input changes (stage 10; this
agent runs with ``invalidation="off"``, where the workflow Research rebuilds), child logs
for the per-company work (stage 9; the profiles are saved by ``main`` itself), the pinned
block and rolling summaries that carry one conversation past masking (stage 8; ``CONTEXT``
turns masking and summaries off), and ``on_item_blocked="partial"`` (the gate checks every
company: a company with no profile fails the gate instead of leaving an explicit unknown).
"""

from __future__ import annotations

from aksha.agents.research import agent as workflow
from aksha.agents.research import checks as shared
from aksha.agents.research import tools as shared_tools
from aksha.runtime.api import (
    Agent,
    Budget,
    ContextPolicy,
    DeclaredInterrupt,
    Milestone,
    ToolUse,
    artifact_keys,
    fetch_url_tool,
    input_tools,
    todo_tool,
    web_search_tool,
)

from . import checks, tools

NAME = "research_agent"

TOOLS = (
    web_search_tool(NAME),
    fetch_url_tool(NAME, shared_tools.READING),
    *input_tools(NAME, shared_tools.READING),
    todo_tool(NAME),
    tools.read_artifact_tool(NAME),
)
"""The workflow agent's tools, declared under this agent's name (the same shared input,
web and plan tools over the same reading, ``research.tools.READING``), and
``read_artifact``: what a workflow Task is shown as its declared reads, ``main`` reads
itself (``tools.py``)."""

CONTEXT = ContextPolicy(
    result_cap_chars=24_000,
    read_cap_chars=24_000,
    read_block_cap_chars=80_000,
    context_limit_chars=1_000_000,
    high_water_chars=900_000,
    low_water_chars=800_000,
    masking=False,
    summary=None,
)
"""One conversation holds the whole job, so the window is the run's whole transcript.

Masking and summaries are off: a masked result or a summarised turn is gone from the
window, and recitation, the pinned block and rolling summaries that carry an agent log
past them are stage 8 of ADR-P32, not built yet. The caps on one result and one read are
the workflow agent's."""

PURPOSE = (
    "Runs the workflow research agent's job as an agent-style sibling (ADR-P32 stage 13), "
    "started by name with --agent research_agent; until the switch, requests that name no "
    "agent go to the workflow research agent."
)
"""The router reads purposes to pick an agent for a request that names none. This one
shares no word a research request uses with the workflow agent's purpose, so the router
keeps serving the workflow agent until the switch (ADR-P32 stage 16)."""

AGENT = Agent(
    name=NAME,
    controller="agent",
    purpose=PURPOSE,
    instructions="prompts/instructions.md",
    reads=workflow.AGENT.reads,
    artifacts=workflow.AGENT.artifacts,
    relations=workflow.AGENT.relations,
    tools=(*TOOLS, ToolUse("save_artifact")),
    milestones=(
        Milestone(
            "scope",
            writes=("scope",),
            check=shared.scope_done,
            asks=DeclaredInterrupt("input", "question"),
        ),
        Milestone(
            "competitors", writes=("competitors",), check=checks.discover_done, after=("scope",)
        ),
        Milestone(
            "profiles",
            writes=("profile",),
            check=shared.profile_done,
            for_each=artifact_keys("competitors", "companies"),
            after=("competitors",),
        ),
        Milestone("needs", writes=("needs",), check=shared.needs_done, after=("scope",)),
        Milestone(
            "report",
            writes=("matrix", "findings", "tests"),
            check=shared.report_done,
            after=("profiles", "needs"),
            finalizer=True,
        ),
    ),
    completion=(shared.outputs_exist,),
    model_aliases=workflow.MODEL_ALIASES,
    budget=Budget(model_turns=90, tool_calls=140, active_ms=600_000),
    context_policy=CONTEXT,
    sources=workflow.AGENT.sources,
)
"""The research agent in agent style (module doc). Synthetic worlds only.

Declarations are here, the one check of its own in ``checks.py`` and the offline
rule-based model, a test double, in ``fakes.py``; everything else is the workflow agent's.
"""
