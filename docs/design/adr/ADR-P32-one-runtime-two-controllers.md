# ADR-P32: One runtime, two controllers (lean: the runtime keeps every guarantee and is written once; a controller only decides a log's next step, writes nothing, and comes in two kinds, `workflow` and `agent`, named by the agent definition with `workflow` as the permanent default)

*Intermediate design as of 1 Dec 2026. Status: Proposed. This is a design record, not a description of shipped code: only stages 1 to 3, a first cut of stage 7 (with the pinned block of stage 8, amended 2 Dec 2026), the Research part of stage 13, the Patent part of stage 14 and the per-input read generation of T5 (from stage 10, amended 2 Dec 2026) are built, as "Amendments from the build" records. The Research agent and the Patent agent named below are example agents for Stillroom, a fictional hardware venture; the toy agent is the test agent under `tests/fixtures/agents/toy/`. Decision numbers refer to the [decisions log](../04-decisions-log.md); ADR-PNN IDs name the primitives listed in the [catalogue](../03-primitives.md). File paths are under `src/aksha/runtime/` unless they start with `src/aksha/` or `tests/`; they were read at commit `0ba2f2f`, and line numbers are left out because they move.*

What each guarantee means under each controller, and the status of every part, is summarised for readers in [docs/architecture/controllers.md](../../architecture/controllers.md); the example agent under the agent controller is `src/aksha/agents/notes_triage/`.

## Status

Proposed, 1 Dec 2026. This record is stage 0 of the staged plan below. It writes down the design for running every agent under either of two controllers on one runtime, and the twelve open decisions T1 to T12 that go with it. None of T1 to T12 is answered by the maintainer yet: each carries the recommended answer, marked "recommended default, pending owner review", and the build follows that answer until the maintainer decides otherwise. No decisions-log entry covers this record. T1 must be answered before this record is accepted, and T6 before stage 4. Stages 1 to 3, a first cut of stage 7, the Research part of stage 13 and the Patent part of stage 14 are built; "Amendments from the build" records each.

## Terms

| Word | Meaning here |
|---|---|
| Log | One conversation's append-only record: an agent's, a subagent's or a workflow's. |
| Log tree | A root log and its child logs, linked by recorded spawn and return events. |
| Wake | One run of a log, from a message or a source change until it pauses. A wake is a run. |
| Actor | Whoever takes the next model turn: `main`, a Task instance such as `compare[C1]`, or a child such as `sub_t41_c02`. |
| Controller | What decides a log's next step. A definition names one: `workflow` or `agent`. |
| Kernel | The runtime loop around the controller: holds, decide, check, record, run one step. |
| Milestone | A named output with a code check. Both styles declare them. |
| Person point | A named place where an actor may ask the person: a question or a choice. |
| Sealed | A child log that has returned. Nothing is appended to it again. |

## Context: what breaks without it

Aksha runs its example agents as Task trees walked by a scheduler: code decides the next step. The maintainer wants the same runtime to run a free agent, where the model decides the next step, with the same guarantees, and wants Research and Patent to run as agents. Some agent authors want a fixed sequence; others want the model to choose.

| Without it | What happens | ADR affected |
|---|---|---|
| Two engines, one per style | They drift: one gets the approval rule right and the other quietly does not; one resumes to the same bytes and the other asks the model again | ADR-P15, ADR-P16, ADR-P02 |
| An agent that writes its own events | A swapped decider can skip the policy gate, the outbox or the stop gate, because the guarantee lives in the code it replaced | ADR-P11, ADR-P03, ADR-P16 |
| A decider that reads the clock or a random value | A resume or an audit computes a different next step from the same log prefix | ADR-P02, ADR-P22 |
| An agent with an empty Task tree on today's kernel | Tree readers see nothing: the finalization reserve is empty, a partial wake ends with no unknowns (against ADR-P24 D6), and the choice binding lets the model save a choice kind itself | ADR-P14, ADR-P24, ADR-P17 |

## Decision

### The idea

1. **D1, two parts, one pluggable.** The runtime is everything that makes a step trustworthy: the log tree, the policy gate, approvals, the outbox, artifacts and citations, invalidation, the stop gate and its checks, budgets, recording and crash-safe resume. It is written once. The controller decides a log's next step, and nothing else. It never writes to the log.
2. **D2, two controllers.** `workflow` is the current Task tree and scheduler, unchanged in behaviour. `agent` is the model deciding turn by turn: it calls tools, spawns subagents, asks the person at a declared point, and calls `finish`. There is no third `hybrid` value. A workflow whose nodes are agents is the workflow controller; an agent that wants a fixed sequence for one part runs a workflow as a tool (`run_workflow`).
3. **D3, every write comes from the kernel.** The kernel takes the controller's answer, checks it, records it and runs the one step it allows. Swapping the controller cannot weaken a guarantee, because no arrow into the log starts at a controller.

```mermaid
flowchart TD
    L[(Log tree: facts only)] --> V[Projection of one log]
    V --> C{Controller}
    C -->|workflow: walks the declared Tasks| D[Next step]
    C -->|agent: reads the recorded model reply| D
    D --> K[Kernel: holds, stop gate, policy gate, limits]
    K -->|record the decision| L
    K --> X[One durable step: model turn, tool call, child]
    X -->|record the result| L
```

Caption: the controller reads a projection and proposes; only the kernel writes, so both controllers pass through the same checks.

4. **D4, the seam already exists.** The scheduler is reached only through the stop-policy stack (`stop_policy/stack.py`, `stop_policy/core.py`), and every stack level reads data only: `StopView` holds no store, clock, model or randomness (`stop_policy/types.py`). The driver never picks work itself (`loop/drive.py`). The controller seam is a narrowing of that stack, not a new layer.
5. **D5, both controllers write the same events into the same log tree.** A subagent, a workflow node and a workflow started by an agent are the same thing to the tree: a child log.

### The controller interface

6. **D6, eleven methods, internal in version 1.** The controller answers who decides the next step, what one actor may do, what that actor sees, and what it does at a wake. Authors pick a controller by name in the definition and never implement one; the protocol stays internal in version 1. The shapes are in "Interface" below.

| Method | Workflow controller | Agent controller |
|---|---|---|
| `levels` | The current `RunPolicy` and `TaskPolicy`, unchanged | `AgentRunPolicy` pushes `main`; `LogPolicy` runs the stop gate on `finish` |
| `task` | The actor's declared `Task` | A `Task` built from the definition, the loaded tools and the milestones |
| `writer` | `WriterId(agent, task_path, key)`, as now | The milestone that saves the kind, so a child saving a kind writes the same slot as `main` |
| `check_view` | `TaskView`, as now | `MilestoneView` |
| `approval_view` | `TaskView` over the tree, or the raw log with no actor, as now | The same `MilestoneView` the request was signed with |
| `answer_kinds` | `tasks/choices.answer_kinds(tree)`, as now | The union of the milestones' `asks` save kinds |
| `declared_choice` | The Task's interrupt at that point | The milestone's `asks` at that point |
| `ending` | Blockers and unknowns from `run_state`, as now | Unmet required milestones as unknowns; blocked items as blockers |
| `frame` | Read block, Task brief, key and rebuild notices | Latest summary, the tail across wakes, the pinned block |
| `on_wake` | Re-enter the stale writers' nodes, resume or fresh | One notice turn, with the stale inputs masked |

7. **D7, shared code stays shared.** What is the same for both controllers is a module function, not a controller method: `finalization.reserve_for(definition.milestones, allowed)` (the reserve over finalizer milestones), `contract_table(definition)` (one table printed from the milestones) and `child_result(log)` (a returned child's outcome and saved refs).
8. **D8, `Task` is the scope.** Everything the gate and the registry read from a speaker is a `Task` value: layer 3 refuses a tool outside `task_tools(task)`, which reads only `task.tools` and `task.interrupt` (`policy/gate.py`, `policy/permissions.py`), and `Task` is a frozen dataclass that nothing forces to live in a tree (`tasks/types.py`). So the agent controller hands the runtime a real `Task` per actor, and the gate's layers, the outbox and the store are not edited. A separate `Scope` type is added the first time a field cannot fit on `Task`.
9. **D9, the choice binding goes through the controller.** Today the `answer_only` refusal, the writable-kind filter, the answer save and the options builder all read the Task tree (`loop/calls.py`, `loop/turn.py`, `loop/answers.py`, `tasks/choices.py`). On an empty tree the set of answer kinds is empty, so a model could save a choice kind itself and satisfy an order rule that rests on it. All four sites call `controller.answer_kinds` and `controller.declared_choice` instead.
10. **D10, one actor may have more than one person point.** `Task.interrupt` holds one declaration, but Patent as an agent gives `main` two: extraction asks for a missing detail, and selection is a choice with options and saves. `Task` gains `interrupts: tuple[NamedInterrupt, ...]`; the workflow loader fills it with one entry named after the Task, so the workflow controller sees the same single point as now. `ask` takes a `point` argument, required when the actor has more than one, the gate refuses a point the `Task` does not declare, and `interrupt.raised` records the point name (T10).

### The kernel changes at seven sites

11. **D11, the kernel's order is unchanged.** `evaluate_stop` keeps its order: holds first, then the generic candidate kinds (fault, overflow, malformed reply, resumed turn, pending person input), then `judge`, then limits, then one transaction with `stop.decided` last (`stop_policy/evaluation.py`). Seven sites change:
    1. `derive_stack` calls `controller.levels` instead of building `RunPolicy` and calling `task_group` (`stop_policy/stack.py`).
    2. The PUSH branch reads the group and the enter-or-re-enter answer from `controller.levels` instead of `task_group` and `run_state` (`stop_policy/evaluation.py`).
    3. The DONE and FAIL pop finds the actor's level by an `actor` marker that `TaskPolicy` and `LogPolicy` both set, not by `isinstance(p, TaskPolicy)`.
    4. **The recorded decision wins.** `commit_stop_decision` suppresses `AlreadyRecorded` and returns a bool without comparing the two decisions, and `_advance` acts on its in-memory decision (`stop_policy/commit.py`, `loop/drive.py`). It returns the recorded decision instead, and the kernel always acts on it. It raises `decision_mismatch` only when the two decisions read the same prefix (`seq_read` equal) and still differ, which is a purity bug. A losing pass that read a later prefix, for example after a person's answer committed between the two passes, legitimately decides differently and must not raise.
    5. `held_back` takes `finalization.reserve_for(milestones, ...)` instead of reading the tree for finalizers (`finalization/reserve.py`), so an agent with an empty tree keeps its reserve.
    6. `_ending` takes `controller.ending(view, run)` instead of `run_state` and `unknowns_at_end`, so a partial agent wake still ends with explicit unknowns (ADR-P24 D6).
    7. The turn number recorded with CONTINUE counts across the log under the agent controller, not only within one run (`budgets/limits.py`), so two wakes on one log never share a step key.
12. **D12, one decision vocabulary.** The existing verdicts cover every decision either controller makes. The agent controller parses the model's reserved calls into these same decisions, so the kernel has one code path for spawning, asking and finishing, whoever chose it.

| Decision | Verdict | Workflow controller | Agent controller |
|---|---|---|---|
| Turn | CONTINUE with an actor | A leaf Task instance takes a turn | `main` or a child takes a turn |
| Spawn | PUSH, or a spawn hold | Enter a Task instance; later, open a node's child log | The model called `spawn_subagent` or `run_workflow` |
| Wait | HOLD | A person, an approval, a budget grant | The same, or children not yet returned |
| Ask | HOLD on an interrupt | A declared choice or question | The model called `ask` with a point |
| Finish | the `finish` candidate | The scheduler says the tree is done | The model called `finish` |
| Pause | STOP `open` | Never | A text-only reply in a wake the person started |
| End | STOP with an outcome | complete, partial, blocked, failed | The same |

13. **D13, the purity rule.** A controller reads only the log and the definition. It imports nothing from `storage/`, `models/`, adapters, `time`, `random` or `uuid`, and an architecture test enforces it, as `tests/architecture/` already does for world data. Time reaches a controller only as recorded facts such as `timer.fired`. Model output reaches it only as recorded step results: the model is the one nondeterministic call, recorded once and replayed. So the same log prefix gives the same decision on every process, every resume and every audit.

### Guarantees in each mode

14. **D14, the kernel keeps every guarantee; the controller changes only what it hands over.** Every row below is runtime code both controllers pass through. "Same code" means no branch on the controller kind.

| Guarantee | Same code? | What the agent controller hands it |
|---|---|---|
| 1. Policy gate | Yes | The synthesised `Task` |
| 2. Approvals | Yes, via `approval_view` | The view it signed with |
| 3. Person's choices | Yes, from stage 7 | Milestone `asks`, by point name |
| 4. Order rules | Yes, for `order` | Declared `order` rules only |
| 5. Outbox | Yes | Nothing new |
| 6. Citations | Yes, from stage 4 | Spans keyed by log |
| 7. Invalidation | The plan, yes; reopening is per controller | A log-grouped wake with stale inputs masked |
| 8. Checks and stop gate | Same check functions | `MilestoneView`, owner-wide slots |
| 9. Finalization reserve | Yes, via `reserve_for` | Finalizer milestones |
| 10. Headless | Yes | The log's first-wake value |
| 11. Provenance | Yes | `origin` on every call |
| 12. Resume | Yes | One open run per log |
| 13. Replay | Yes | Log-wide turn numbers |
| 14. Budgets | Yes | Per wake; children spend from it |

The detail behind the rows:

1. Policy gate. Layer 3 reads the synthesised `Task`. `tool_search` changes what the model sees, never what the gate allows. New tools (`spawn_subagent`, `run_workflow`, `tool_search`) are registered only in agent-controller definitions, because the definition hash includes the tool registry's hash; stages 6 and 9 prove the workflow definitions' hashes are unchanged.
2. Approvals. A signature binds the exact action, recipient and target versions (ADR-P17). The body is rebuilt in three places, each with its own view: the request, edit and handoff, and the outbox worker's delivery re-check. All three call `controller.approval_view`. The shared suite includes an approval rule whose `facts` reads the view, verified at request, edit, handoff and delivery under both controllers.
3. Person's choices. Code builds the options, the runtime saves the answer, and a tool save of a choice kind is refused `answer_only`. Under the agent controller the choice sits on a milestone's `asks`, and `ask` names the point (D9, D10).
4. Order rules. Under the workflow controller the scheduler enforces `needs`, plus declared `order` rules. Under the agent controller only declared `order` rules apply, as policy-gate refusals; approval before a send is the approval route.
5. Outbox. The entry commits with the decision and sends exactly once (ADR-P03). Effects are never offered to a child.
6. Citations. Shown spans are keyed by run and instance today, and by log key from stage 4, so a citation of a span shown in wake 1 passes in wake 3.
7. Invalidation. The plan reads recorded reads and writer keys, not the tree (ADR-P05). Each stale writer maps to the log that saved it; if that log is sealed, the nearest unsealed ancestor is woken instead, once, and never while a person's stop holds it (T4). For an agent log, the rebuild run is that wake. Two rules are new: a per-input read generation, so a version saved in the notice turn does not still list the stale version read in an earlier wake (T5), and stale-read rules, so a redo cannot rest on stale content still in the window.
8. Checks and stop gate. Under the workflow controller each Task's `done` runs on its instance. Under the agent controller every required milestone runs on `finish`, freshness first; three refusals end the wake partial or blocked, never complete. The check functions are the same, reading a `MilestoneView` whose `latest` spans the owner's slots.
9. Finalization reserve. Held for finalizer Tasks or `finalizer=True` milestones by the shared `reserve_for`. At the reserve the offered tools stay the same, and the gate refuses spending from it (`reserve_held`), except a finalizer milestone's save and `finish`.
10. Headless. Fixed at the run's start under the workflow controller. Under the agent controller it is fixed on the log's first wake and copied to every wake and child; a different value is refused `headless_mismatch`.
11. Provenance. Every tool call's `step.started` records where it came from: `model` with the reply step, `code` with the decision, or `person` with the command. Text that code builds, such as a node's request or a rebuild brief, is recorded `origin: code`. Only a person's command counts as an approval or an answer.
12. Resume. The recorded decision is read back and recorded steps return their results (ADR-P02). Under the agent controller a definition change ends only the wake, and the log stays wakeable. At most one run is open per log, so a resume never finds two writers.
13. Replay. Model steps are answered by step key, and a request whose hash differs is refused `replay_mismatch` (ADR-P22). Turn numbers count across the log under the agent controller. The audit added in stage 5 does two things: the purity architecture test, and re-deriving each recorded stop decision from its log prefix. Under the agent controller this checks the harness, not the model: the model's choices are recorded inputs.
14. Budgets. Per run under the workflow controller, with children as instances of the run. Per wake under the agent controller; children spend from the root's wake; there is no lifetime ceiling.

### The definition names its controller

15. **D15, one definition format, one contract.** An author writes one definition. It names a controller and declares the same contract either way: what the agent produces, which check decides each output is done, where the person is asked, and which orders code enforces. Only the workflow style adds how each step runs. The contract part of a Task gets a name, `Milestone` (see "Interface"). Workflow milestones are derived from the Tasks, with `finalizer` carried over.
16. **D16, the `controller` field defaults to `workflow`, permanently.** The default never changes; it is a definition setting, not a migration flag. Research and Patent set `controller="agent"` explicitly when they switch. The resolved controller is added to the definition hash when it is not `workflow`, as the hash already does for resolved settings no file of the agent shows (`definitions/hashing.py`), and `run.started` records it. So a log never resumes under a different controller: `resume_refusal` compares the hashes, and a definition that does not set the field cannot change controller silently.

| `Agent` field | Workflow | Agent |
|---|---|---|
| `controller` | `"workflow"`, the permanent default | `"agent"`, set explicitly |
| `tasks` | the tree, unchanged | empty |
| `milestones` | derived from the Tasks | declared |
| `order` | optional extra tool-level orders | the only enforced orders |
| `pins` | unused | kinds shown in the pinned block |
| `subagents` | unused | optional `max_children`, `max_parallel`, `max_depth` |
| `workflows` | optional | workflows this agent may run as tools |

17. **D17, what never goes in the contract.** Approval points live on the tool (`ApprovalRule` and an outbox effect on the tool spec), and citation rules live on the artifact kind. The runtime already owns both.
18. **D18, an enforced order is a policy-gate refusal named by tool.** For example `Requires(tool="fill_form", saved="patent.selection", key_in="/selected", refusal="not_selected")`. The rule is only as strong as the choice binding under it: it holds because a tool cannot save a choice kind (D9).
19. **D19, one contract table per definition.** The loader prints one table per definition, whatever the controller, through `contract_table(definition)`, generalising today's state table: milestone, writes, after, for each, check (its name and docstring's first line), person point, and enforced ("scheduler", the `order` rule, or "free"). Plus one lifecycle table shared by every log: working; waiting for an answer, a choice or an approval; open, complete, partial, blocked or failed. "Next action" is the scheduler's next pick under the workflow controller and the model's latest plan under the agent controller. `aksha status` lists unmet, stale or unvalidated required milestones as a set, labelled status, never as the next action; the harness never picks the next step under the agent controller, and `after` is documentation only there.

Worked example, toy numbers. The toy agent summarises three notes, one `line` per note and then one `summary`. Its workflow definition has a `collect` Task per note and a `summarise` Task that needs `collect`; the derived milestones are `collect` (writes `line`, for each note, check `line_saved`) and `summarise` (writes `summary`, after `collect`, check `summary_saved`). An agent-style toy would declare the same two milestones, with `summarise` marked `finalizer=True`. Under the workflow controller the scheduler enters `collect[n1]` to `collect[n3]` and then `summarise`. Under the agent controller the model saves three lines and calls `finish` after turn 4 without a summary. The stop gate runs both checks on `finish`, `summary_saved` fails, and the kernel records CONTINUE for turn 5. With a 6-turn budget and 1 turn held for the finalizer, any call in turn 5 other than saving `summary` or `finish` is refused `reserve_held`. If the model still does not save it, the wake ends partial with `summarise` as an explicit unknown, never complete.

## Alternatives considered

| Option | What it is | For | Against | Verdict |
|---|---|---|---|---|
| A. Two engines, one per style | A workflow engine and a separate agent loop | Each is simple on its own | Every guarantee is written twice and drifts | Rejected |
| B. A `hybrid` controller value | A third kind that mixes code and model decisions | One name for a mixed agent | A third set of rules; composition (a workflow of agents, an agent running a workflow) already covers it | Rejected |
| C. Controllers implement the guarantees | Each controller calls the gate, the outbox and the store itself | Flexible | Swapping the controller can drop a guarantee; the shared suite cannot prove a controller it does not own | Rejected |
| D. A public controller protocol in version 1 | Authors write their own controllers | Extensible | Purity and the guarantee suite would have to hold for code the project does not see | Deferred; internal in version 1 |
| E. A separate `Scope` type for an actor now | A new type instead of `Task` | Room to grow | Every field it needs fits on `Task` today | Deferred until a field does not fit (T10) |
| F. The controller seam on the stop-policy stack, the kernel writing everything (lean) | D1 to D19 | Reuses an existing pure seam; one guarantee suite proves both controllers | Seven kernel sites change; the definition format grows | Chosen |

## Interface

```python
# aksha/runtime/controllers/ports.py (proposal; design only; names are placeholders)
class Controller(Protocol):
    kind: ClassVar[Literal["workflow", "agent"]]   # recorded on each wake's run.started

    # Who decides: the stop-policy levels whose judge() picks the next step
    def levels(self, view: StopView, actor: InstanceRef | None) -> Levels: ...

    # What one actor may do, and what its checks and approvals read
    def task(self, actor: InstanceRef) -> Task: ...
    def writer(self, actor: InstanceRef, kind: str) -> WriterId: ...
    def check_view(self, log: LogView, actor: InstanceRef) -> TaskView | MilestoneView: ...
    def approval_view(self, log: LogView, run: str | None, actor: str | None) -> Any: ...

    # The person's choices: kinds only the runtime saves, and where they are declared
    def answer_kinds(self) -> frozenset[str]: ...
    def declared_choice(self, actor: InstanceRef, point: str) -> DeclaredInterrupt | None: ...

    # How a partial or blocked wake ends
    def ending(self, view: StopView, run: str) -> Ending: ...

    # What it sees, and its duty at a wake
    def frame(self, log: LogView, actor: InstanceRef, turn: int) -> Frame: ...
    def on_wake(self, log: LogView, cause: WakeCause) -> WakePlan: ...


# aksha/runtime/definitions/types.py (proposal; design only)
@dataclass(frozen=True)
class Milestone:
    name: str                              # also the slot owner for writer()
    writes: tuple[str, ...]                # kinds this milestone saves
    check: Check                           # the current done= function, unchanged
    for_each: KeySource | None = None      # one check per key, like Task.per
    after: tuple[str, ...] = ()            # documented order; enforced only by workflow
    asks: DeclaredInterrupt | None = None  # a person point named after the milestone
    on_item_blocked: Literal["block", "partial"] = "block"
    finalizer: bool = False                # the budget reserve is held for it
    required: bool = True
```

`levels` returns the root level, the actor's group and the enter-or-next answer for a child in one value. `Frame` is the head messages, the turns shown, the pinned block and the reads the rendering showed.

## Staged plan

Each stage is one pull request, and every stage keeps main green: the full suite passes, and until stage 16 the Research and Patent recordings and transcripts are byte-identical, because their shipped folders are not edited. Estimates are working days for one engineer with coding agents, including tests and review.

| Stage | What lands | Proof it must show | Days |
|---|---|---|---|
| 0 | This ADR | The maintainer's review, with T1 answered | 1 |
| 1 | Protocol; `WorkflowController` over the current policies; the three stack sites; the recorded decision wins | Whole suite unchanged, no transcript diff; a forced race on the same prefix acts on the recorded decision; a race on a later prefix does not raise | 2 |
| 2 | `task`, `writer`, `check_view`, `reserve_for`, `frame` through the controller | Byte-identical requests in every transcript test | 2.5 |
| 3 | Definition format: `Milestone`, the new fields, derived milestones, the contract table, the controller in the hash when not `workflow` | README tables identical for the current agents; definition hashes unchanged | 2 |
| 4 | Log key: an optional `log` on `run.started` (T6 answered); `log_key`; four readers by it | Workflow suites unchanged and no reader called with a set `log`; a save in wake 2 carries a wake-1 read | 2 |
| 5 | Determinism: architecture test on the controllers; re-derive each recorded stop decision in CI | Every golden fixture re-derives; a seeded clock read in a controller fails | 1 |
| 6 | Artifact tools with recorded reads; `tool_search` | A read shows in lineage; the gate never widens; a replay loads the same tools; workflow definition hashes unchanged | 2.5 |
| 7 | Agent controller, one wake, on the toy: policies, synthesised `Task`, named interrupts, milestones, stop gate, `MilestoneView`, `open`, `reserve_held`, `ending`, order rules, choice binding, `approval_view`, tree readers mapped | No wake ends complete with a check failing; `not_selected` refusals; a model save of a choice kind refused `answer_only`; an approval rule whose `facts` reads the view verifies at request, edit, handoff and delivery; a sentinel tree that raises on every attribute is never touched; every check passes a `MilestoneView` conformance test | 6.5 |
| 8 | Wakes: the router stamps `log`, one open run per log, log-wide turns, replay over a log, headless per log, rolling summaries, the pinned block | A mid-turn crash resumes to the same bytes; two wakes on one log give distinct step keys and replay answers each once; a 300-turn fake log compacts three times; a definition change ends only the wake | 5 |
| 9 | Child logs for subagents: spawn hold, `child.*` events, sealing, `abandoned`, provenance, limits, cycle and asking rules | A kill during spawn or return leaves one child and one return; a fan-out with no limit ends on budget; workflow definition hashes unchanged | 5.5 |
| 10 | Invalidation: the rebuild run as the agent's wake, grouped and keyed per log; nearest unsealed log; per-input read generation; stale-input masking; `stale_input_unread` | A crash between change and wake wakes once; a redo is not born stale; a redo that does not re-read the changed input is refused; a message sent during a stale wake opens no second run; an attended log still routes a send to approval | 4.5 |
| 11 | Shared guarantee suite under both controllers, the toy green under both | Suite green twice | 2 |
| 12 | Narrowed lineage, if the maintainer decides for it | Amended-answer and new-hit eval cases | 1.5 |
| 13 | `agents/research_agent/` beside the unchanged Research (T8, T12) | Research and scripted eval sets pass under the agent definition; the shipped Research hash unchanged | 4.5 |
| 14 | `agents/patent_agent/` beside the unchanged Patent | Patent and portfolio eval sets pass; the shipped Patent hash unchanged. Built but dark, in part (see its amendment): the Patent set passes and the shipped hash is unchanged; the portfolio set's `board_only` check waits for stage 9 | 7 |
| 15 | Per-log hash chain, schema 3 (T1) | Each log verifies alone; a version 2 store refused `schema_mismatch` | 2.5 |
| 16 | Switch which definition the router serves, re-record, regenerate fixtures once | `make demo`; every eval set reported; decision re-derivation green; the workflow Research and Patent scripted eval sets still pass in CI under the workflow controller | 2.5 |
| 17 | Workflow nodes as child logs (T9) | Task suites pass with each node a child log | 4 |
| 18 | `run_workflow`, `workflows=`, nesting defaults | An example workflow run by an agent gives one child log and one result | 2 |

Stages 0 to 16, the path to switching Research and Patent, are about 54.5 working days; stage 12 drops out if narrowed lineage is not chosen. Composition, stages 17 and 18, adds about 6 days and hangs off stage 11, not off the switch path.

```mermaid
flowchart LR
    S0[0 ADR] --> S1[1 Seam]
    S1 --> S2[2 Scope and frame]
    S2 --> S3[3 Definition]
    S3 --> S4[4 Log key]
    S4 --> S5[5 Re-derive]
    S4 --> S6[6 Artifact tools]
    S5 --> S7[7 Agent on toy]
    S6 --> S7
    S7 --> S8[8 Wakes]
    S8 --> S9[9 Child logs]
    S8 --> S10[10 Invalidation]
    S9 --> S11[11 Shared suite]
    S10 --> S11
    S11 --> S12[12 Lineage]
    S12 --> S13[13 Research agent]
    S13 --> S14[14 Patent agent]
    S14 --> S15[15 Chain]
    S15 --> S16[16 Switch]
    S11 --> S17[17 Nodes as logs]
    S17 --> S18[18 run_workflow]
```

Caption: stages 1 to 5 change no behaviour and make the current workflow runs re-derivable from their logs, so they are worth landing even if everything after slips; a dark agent controller runs end to end on the toy after stage 7.

How main stays green:

1. The definition hash covers every file in the agent folder, so stages 13 and 14 add the agent definitions beside the unchanged workflow ones, and stage 16 swaps which one the router serves. New tools are registered only for agent definitions, so the shipped definitions' tool hashes do not move either.
2. The agent controller runs only for the toy, the test agents under `tests/` and the two sibling folders until stage 16.
3. The per-log chain lands in stage 15, right before the switch, so golden fixtures are regenerated once, in stage 16. If stage 15 alone forces a regeneration, stages 15 and 16 merge.
4. From stage 5 the decision re-derivation runs in CI; from stage 11 the shared guarantee suite runs under both controllers.
5. The workflow controller keeps `(run, instance)` and rebuild runs until stage 17.
6. After stage 16 the workflow Research and Patent definitions stay in the repository, and their scripted eval sets keep running in CI under the workflow controller.

## Open decisions T1 to T12

None of these is answered by the maintainer. Each answer below is the **recommended default, pending owner review**; the build follows it until the maintainer decides.

| # | Decision | Answer (recommended default, pending owner review) |
|---|---|---|
| T1 | A hash chain per log is wanted. May it land late, in stage 15 just before the switch, rather than first? Needed before this ADR is accepted. | Yes, land it in stage 15: no controller needs it to work, and landing it first regenerates every fixture before any behaviour exists to test. Recommended default, pending owner review. |
| T2 | Children are their own logs but run inside the parent's wake: their spend is the wake's, recovery resumes them with it, and open children return `abandoned` when it ends. | Yes: it keeps child logs and gets budget and recovery right with no new code. Recommended default, pending owner review. |
| T3 | Seal a child log when it returns; redoing its work is a new child, `#2`, that may continue from the sealed one. | Yes: closed logs verify once, and lineage cuts at a new log for free. Recommended default, pending owner review. |
| T4 | A stale writer wakes the nearest unsealed log, or always the root. | The nearest unsealed log: finer than the root, and still safe because a sealed child is never woken. Recommended default, pending owner review. |
| T5 | Add the per-input read generation and the stale-read rules in stage 10, even while narrowed lineage is undecided. | Yes: without them an agent's redo is stale the moment it is saved, or rests on stale content in its window. Recommended default, pending owner review. |
| T6 | Event shapes: wake and pause as fields on `run.started` and `run.ended` (with `open`), and `child.*` events instead of `subagent.*`. Needed before stage 4. | Yes, while nothing is built. Recommended default, pending owner review. |
| T7 | Asking flows down from the top: a `run_workflow` child may ask the person only if the calling definition allows it, and a subagent may call `run_workflow` only if its definition allows it. | Yes, both off by default. Recommended default, pending owner review. |
| T8 | Rewrite Research's empty-comparison check to count only selling pages, in the agent-style folder only. | Yes, in stage 13. Recommended default, pending owner review. |
| T9 | Workflow nodes become child logs in stage 17, off the switch path; until then the workflow controller keeps `(run, instance)` and rebuild runs. | Yes. Recommended default, pending owner review. |
| T10 | Two person points on one actor: named interrupts on `Task` and a `point` argument to `ask`, or a separate `Scope` type now. | Named interrupts on `Task`: the field fits, and the workflow loader fills one entry, so nothing changes for workflows. Recommended default, pending owner review. |
| T11 | A person's message during a stale wake: refuse it `lane_required`, as for a busy session, or queue it as person input into that wake. | Refuse it in version 1: it reuses an existing refusal, and queuing can come later without changing events. Recommended default, pending owner review. |
| T12 | Agent-style Research and Patent in sibling folders until the switch, or edit the shipped folders and regenerate their fixtures in stages 13 and 14. | Sibling folders: main stays byte-identical until stage 16, and the workflow versions remain as real definitions for CI. Recommended default, pending owner review. Note, 1 Dec 2026: patent list_keys landed before the switch in #138 (review diff fix); fixtures regenerated once there (the patent definition-hash pin; no recording or transcript changed). |

Not decisions, because they are fixes or follow from choices already made: the recorded decision winning on a dedup hit, the reserve for finalizer milestones, the tree-reader map, the choice binding through the controller, one approval view at every site, one open run per log, log-wide turn numbers, the permanent `workflow` default, provenance on every call, the cycle refusal, no `hybrid` controller value, and the protocol staying internal in version 1.

## Risks

| Risk | What contains it |
|---|---|
| Stages 13 and 14 overrun: large fakes, and live runs expose prompt problems | They come last; stages 1 to 11 are useful to the workflow controller alone |
| An agent path reaches a tree reader nobody mapped | The sentinel tree that raises on every attribute, added in stage 7 |
| A check reads a `MilestoneView` attribute it lacks and passes vacuously | The `MilestoneView` conformance test in stage 7 (not in the first cut: see the stage 7 amendment) |
| A reader of run outcomes breaks on `open` | Stage 7 lists every outcome reader (the terminal interface, the evals) and tests each |
| Two writers on one log | One open run per log as a kernel invariant, and a message-during-stale-wake test in stage 10 |
| The two controllers drift in what they enforce | The guarantees live in the kernel; the shared suite runs under both from stage 11 |
| Workflow mode rots after the switch | The workflow Research and Patent eval sets keep running in CI |
| A runaway fan-out with no runtime cap | The wake budget, definition-declared limits, and an eval case that exhausts the budget |
| Children are interleaved, not truly parallel, because the store has one writer | Correct now; true parallel appends wait for a store that allows them |

## Amendments from the build (1 Dec 2026): stages 1 and 2

Stages 1 and 2 are built and change no behaviour, with one exception: when two passes race the same walk, the driver now acts on the recorded decision, not on its own (site 4). The existing suite is the proof of byte-identity: it passes unchanged, and no golden transcript, recording or fixture file is in the change. Under the stage rules above, T1 to T12 are still the recommended defaults, pending owner review; neither stage depends on any of them. What was built, and where the code differs from the text above:

| Item | Built | Tests |
|---|---|---|
| The protocol | `controllers/ports.py`: `Controller` with `kind`, `tree`, `levels`, `task`, `writer`, `check_view`, `answer_kinds`, `finalizers`, `ending`, `turns_used` and `frame`. `approval_view`, `declared_choice` and `on_wake` are not on it yet; they arrive with the agent controller (stage 7 onward), which is their first second implementation | `test_controller_seam.py` |
| The workflow controller | `controllers/workflow.py`: each method answers with the function the kernel called by name before (`RunPolicy`, `task_group`, `run_state`, `WriterId(agent, task_path, key)`, `TaskView`, `answer_kinds(tree)`, `finalizer_paths`, `unknowns_at_end`, `turns_used`, the workflow frame). `controllers/resolve.py`: a `StopView` or `LoopSetup` that names no controller gets the workflow controller over its own tree, the permanent default | `test_the_workflow_controller_decides_exactly_what_no_controller_decides`, `test_the_loop_asks_the_controller_and_sends_the_same_bytes` |
| Sites 1 and 2 | `levels(view, run, actor, pushed=False)`: the run is passed explicitly, and `pushed=True` asks for the enter-or-next answer (`Levels.entering`), so the scheduler's status is only computed for a pushed child | `test_every_stop_site_asks_the_controller`, `test_the_pushed_level_and_its_entry_are_the_controllers` |
| Site 3 | `TaskPolicy.actor`, a class marker; the pop finds the first level that sets it | the whole stop-policy suite, unchanged |
| Site 4 | `commit_stop_decision` keeps its contract (True when this pass recorded, False when another did), which the loop-writer guard and the existing restart tests pin. On False the driver calls `recorded_decision(view, decision)` and acts on what it returns: the recorded `stop.decided` for that walk, the same decision when it matches, `decision_mismatch` when it differs over the same `seq_read`. When no record holds the walk (another fact of the transaction was already recorded, such as `run.ended`), nothing of the decision was recorded and the driver acts on it, as before. When the winner differs, the driver does not map its verdict but reads its next point from the log (`control_point`): the winner need not be an evaluation, since recovery's resume record (`cause: resume`, no instance, no `seq_read`) and a stop request's ending write `stop.decided` with the same walk numbering. New failure mode: two processes whose setups differ (another stop policy, limit or context policy) and race the same prefix are refused `decision_mismatch`, a hard error where the old code silently acted on its own decision; a restart resumes from the recorded decision | `test_recorded_decision.py`: a race on the same prefix acts on the recorded decision once, a race on a later prefix acts on the winner without raising, a forged second decision on the same prefix is refused, a resume record winning the walk does not end the drive, a CONTINUE winner on another prefix sends the driver to its turn, and a recorded CONTINUE reads back as the decision it records |
| Site 5 | The reserve is shared code over the finalizers a controller names: `reserve_of(count, allowed)` and `held_back_for(view, finalizers, run, meter)`, called at evaluation's first step, in `summary_refusal` and at the gate in `loop/calls.py`. `reserve_for(milestones, ...)` as written above waits for milestones (stage 3); until then the controller names its finalizers (`Controller.finalizers`) | `test_the_stop_evaluation_holds_the_reserve_for_the_controllers_finalizers` and `test_the_gate_reads_the_meter_with_the_controllers_reserve_held_back` (`test_controller_loop.py`): a planted finalizer on a tree with none holds a turn back at each site |
| Site 6 | `Controller.ending(view, run)` returns `Ending(blockers, unknowns)`; `run.ended` carries each only when it is not empty, as before | `test_the_ending_is_the_controllers` |
| Site 7 | `Controller.turns_used(log, run, instance)`; the workflow controller counts within the run, as before. The log-wide count is the agent controller's (stage 8). The driver's resumed-turn fallbacks in `loop/drive.py` still call `budgets.limits.turns_used` directly and stay run-scoped until stage 8 (`turns_in_log`) | `test_the_turn_number_counts_on_the_controllers_turns` |
| Stage 2 | `LoopSetup.controller` and `LoopSetup.control()`; `LoopSetup.task`, the save's slot owner, the runtime-only kinds, the gate's reserve, the choice options and the answer save's view go through the controller. `Controller.frame` returns a `Frame` (`context/assembly.py`): the `user` head up to the key notice, the resumed session and its notice, the recorded summary and the entry's turns, and the reads they showed. The runtime keeps the `system` messages, the person's answers, the steers, masking, the change notice, the recitation and the size check. The summary step's own turn selection in `context/prepare.py` is unchanged until rolling summaries for agent logs (stage 8). Not yet routed: the recheck timers' scope in `loop/calls.py` still takes the setup's agent name (`WriterId(agent, task_path, key)`, of which only the agent is read), and `_dispatched`'s `writes`, `_own_key` and `listed_key_refusal` read `Controller.tree`; both move with the agent controller (stage 7) | `test_the_loop_asks_the_controller_and_sends_the_same_bytes`, every transcript and replay test, unchanged; planted answers in `test_the_save_records_the_slot_owner_the_controller_names`, `test_the_options_are_built_from_the_view_the_controller_gives` and `test_the_answer_is_saved_from_the_view_the_controller_gives` |


## Amendments from the build (1 Dec 2026): stage 3

Stage 3 is built and changes no behaviour for a workflow definition. T1 to T12 are still the recommended defaults, pending owner review; this stage follows T10 (named interrupts on `Task`, so a milestone's `asks` is the same `DeclaredInterrupt`) and T12 (the shipped Research and Patent folders are not edited), recommended default, pending owner review. What was built, and where the code differs from the text above:

| Item | Built | Tests |
|---|---|---|
| `Milestone` | `definitions/types.py`, with every field the interface above lists (`name`, `writes`, `check`, `for_each`, `after`, `asks`, `on_item_blocked`, `finalizer`, `required`), so later stages add no field and no API bump of their own. Exported from `api.py` | `test_controller_definitions.py` |
| `Agent.controller`, `Agent.milestones` | Trailing fields, `controller="workflow"` and `milestones=()` by default. `order`, `pins`, `subagents` and `workflows` are not added yet: each arrives with the stage that gives it a meaning (7, 8, 9 and 18) | the API snapshot |
| The hash | `definition_hash(..., controller=)` adds the controller to the material only when it is not `workflow`; the loader and `with_context_policy` pass it. `run.started` does not record the controller yet: no agent-controller run exists before stage 7, which adds the field with the `log` key | `test_the_controller_enters_the_hash_only_when_it_is_not_workflow`, `test_an_agent_definition_never_resumes_under_the_workflow_controller` |
| The loader | `definitions/milestone_checks.py`, called by `validate_agent` after the completion checks: `controller_unknown`; a workflow definition declares no milestones (`milestones_derived`); an agent definition declares no Tasks (`agent_tasks_declared`) and at least one milestone (`milestones_missing`). Each milestone checks saved outputs: it names at least one kind in `writes` (`milestone_without_output`), each declared or contributed (`write_kind_unknown`), and no kind has two owners (`kind_written_twice`); plus `check_not_callable`, `per_not_key_source`, `per_kind_unknown`, `asks_invalid`, `answer_save_not_written`, `on_item_blocked_unknown`, `name_invalid`, `duplicate_milestone`, `after_unknown`, `after_cycle` | `test_the_loader_refuses_milestones_that_do_not_check_saved_outputs` (one case per code), `test_a_milestone_may_save_a_persons_choice_as_a_kind_it_writes`, `test_the_loader_refuses_an_agent_folder_whose_milestone_names_no_output` |
| Derived milestones and the contract table | `definitions/contract.py`: `milestones_of(agent)` (declared, or one per Task with a check, its key inherited from the nearest keyed ancestor, `needs` as `after`, the interrupt as `asks`, `finalizer` carried over), `contract_table(loaded)` and `LIFECYCLE_TABLE`. A tool's approval shows on an agent milestone when the tool declares a kind the milestone saves in `reads_kinds` or `writes_kinds`, each resolved against the tool's declarer as the registry checks do. `tasks.tree.state_table` is not edited | `test_the_state_table_is_the_one_main_printed`, `test_a_workflow_contract_is_derived_from_its_tasks`, `test_an_agent_contract_lists_its_declared_milestones`, `test_an_agent_contract_names_the_approval_on_a_tool_over_a_milestone_kind` |
| Not runnable yet | `session_agent` in `app.py` refuses a definition that names the agent controller, `controller_unbuilt`, until stage 7 (lifted, see the second stage 7 amendment below); it would otherwise run under the workflow controller over an empty tree and end having done nothing. `load_session_agents` binds every configured definition at once, so one agent-controller folder in the configured paths stops the whole runtime from starting: it fails closed, as every other bind refusal does | `test_app_controller.py` |
| Fixture | `tests/fixtures/agents/toy_agent/`, the toy in the agent style, as in the worked example under D19 | loads with no refusal |

Where the text above is wrong. "Definition hashes unchanged" cannot hold literally at this stage: the new fields change the extension API surface, so `API_VERSION` moves from 3.3 to 3.4, and the version string is part of every definition hash (as at every earlier minor bump). Every other input of the hash is unchanged: the test recomputes each shipped definition's hash with the version string `3.3` and matches the value main loaded, pinned for Research, Patent and the toy. Stages 6 and 9 meet the same limit if they add API names.

Open for stage 14: Patent's `audit` milestone above writes nothing. Under the rule built here it must name the kinds its check reads, so either `audit` names `prior_art` and `comparison` with an owner other than their own milestones, which `kind_written_twice` refuses, or `Milestone` gains a `reads` field. Decide it with stage 14.


## Amendments from the build (1 Dec 2026): stage 7, first cut

A first cut of stage 7 is built: the agent controller runs one wake of one log on the agent-style toy, through the same kernel as the workflow controller. It lands before stages 4 to 6 and takes from them only what it strictly needs: from stage 5 the purity architecture test and the re-derivation of recorded decisions; from stages 4 and 6 nothing, because one wake is one run, so the run-scoped readers (lineage, answers, spans shown, turns shown) already read the whole log, and the toy needs no artifact tools. No event shape changes: `run.started` gains no `log` or `controller` field (the definition hash already carries the controller, stage 3), and no `open` outcome is added, so T6 is not needed yet. T1 to T12 are still the recommended defaults, pending owner review; this cut follows T10 only as far as one person point per actor (recommended default, pending owner review) and T12 (the shipped folders are not edited; recommended default, pending owner review). Workflow-mode behaviour does not change: every new controller method is answered by the workflow controller with the call the kernel made before, and the full suite, its transcripts and fixtures pass unchanged.

| Item | Built | Tests |
|---|---|---|
| The agent controller | `controllers/agent.py`: `AgentController(agent)`. `levels` gives `AgentRunPolicy` for the run and `LogPolicy` (plus an open interrupt's policy) for the one actor, `main`. `task` is one synthesised `Task`: every listed tool, every milestone's kinds, the one person point, and the stop gate as its check. `writer` names the milestone that writes the kind (`WriterId(agent, milestone, key)`). `check_view` and `approval_view` are a `MilestoneView`. `answer_kinds` are the kinds the milestones' person points save; `finalizers` the finalizer milestones; `ending` names `main` when it ended blocked and each unmet required milestone as an `unverified` unknown | `tests/integration/test_agent_controller.py` |
| The stop gate | A `finish` runs every required milestone's check (once per key of a `for_each` milestone) and the agent's completion checks on what is saved now, and records one `completion_check.evaluated{task: main, check: stop_gate}`. All pass: `main` is DONE. Any fails: a veto naming each failing item; the `max_finish_vetoes`-th is FAIL (`stop_veto_limit`) and the wake ends `blocked`. A check that raises is FAIL at once. The root runs the gate again before it ends a wake `complete`, so a wrong DONE below it cannot end a wake complete. A text-only reply is a `finish`, as under the workflow controller | `test_a_finish_with_a_failing_milestone_is_vetoed_and_never_ends_complete`, `test_the_root_runs_the_gate_again_before_it_ends_a_wake_complete`, `test_a_check_that_raises_fails_main_at_once`, `test_text_only_replies_are_finishes_and_hit_the_same_gate`; every run in the file is held to "complete only when the gate passes" |
| The choice binding | A model `save_artifact` of a kind a person point saves is refused `answer_only` through `controller.answer_kinds`; the runtime saves it from the answer through the same path as under the workflow controller | `test_a_model_save_of_a_choice_kind_is_refused_answer_only` |
| Approvals | The approval request builds its body from `controller.approval_view`; the approval is bound to the exact arguments, and other arguments raise a second request and send nothing. The toy's approval facts read the saved summary through that view, and the test bench builds the outbox worker's delivery re-check through the same view (the session does not yet, so it still refuses `controller_unbuilt`; lifted, see the second stage 7 amendment below) | `test_an_approval_waits_and_is_bound_to_the_exact_arguments`, `test_the_approval_facts_read_the_controllers_approval_view` |
| The generic turn rules | `LogPolicy` and the workflow's `TaskPolicy` call the same `stop_policy.core.leaf_verdict` (a person's pending follow-up or steer holds a finish back before any check, then fault, overflow, malformed, resume) and `finish_veto_limit` (the stop-veto limit, which does not count a finish held for a person's input); each passes its own finish rule, the stop gate or the Task's completion check | `test_a_finish_with_a_persons_input_pending_takes_another_turn_and_is_no_veto`, and the workflow suites unchanged |
| Resume | Recovery resumes an agent run through the same driver: a kill after the outside system landed a send resumes by key and never sends twice; a kill inside a model step resumes to the same artifacts and the same send | `test_a_crash_inside_the_effect_resumes_without_sending_twice`, `test_a_crash_inside_a_model_step_resumes_to_the_same_result` |
| Re-derivation (from stage 5) | `loop/rederive.py`: `rederive_decisions(setup, run)` narrows the log to each evaluated decision's `seq_read`, reads the candidate from the log alone (`control_point`), evaluates it again and compares the record as canonical JSON | `test_replay_rederives_every_recorded_decision`, `test_rederivation_catches_a_controller_that_decides_differently` |
| Purity (from stage 5) | `tests/architecture/rules.py` `controller_impurities`: no clock, randomness or I/O module, no store, model, adapter, interface or composition-root import (type-only imports included), no clock or I/O call in `runtime/controllers/` | `tests/architecture/test_controller_purity.py`, with planted imports and calls caught |
| Tree readers | New controller methods, each the workflow controller's former call: `full_kind` (`tree.kind`), `key_source`, `listed_key_refusal` (over a shared `tasks.keys.fanout_key_refusal`), `declared_reads` (`declared_versions`), `approval_view`, `offer_bound` (evaluation's loop bound). The turn's writable kinds, the save's kinds, own-key and listed-key refusals, the choice options' reads, the answer save's reads and the approval request read through them. An agent's `LoopSetup.tree` and `StopView.tree` hold `NO_TREE`, whose every attribute read raises `TreeTouched`; the controller keeps a private one-node scope tree holding `main`'s Task, which only its check views read, because the completion checks and the choice functions take a `TaskView` today | `test_the_sentinel_tree_raises_on_every_read`, `test_a_save_that_lists_keys_badly_is_refused_key_invalid` (the listed-key refusal over a milestone whose `for_each` is an artifact), the toy's full run, and the existing workflow suites unchanged |
| Fixture | `tests/fixtures/agents/toy_agent/`: three milestones (`lines` per note, `summary` as finalizer, `tone` with a person's choice the runtime saves), an approval-gated `publish` through the outbox, checks over saved outputs only, and `fakes.py`, a deterministic rule-based fake model, so the toy runs offline | `tests/support/agent_bench.py` |

Where the code differs from the text above. The design keeps the `CompiledTree` out of an agent run entirely; this cut keeps the sentinel in the setup and the stop view but builds a one-node scope tree inside the controller for its check views, until `MilestoneView` and the choice functions stop taking a `TaskView`. The `reserve_held` refusal at the gate is not built: the reserve is held back in the meter for the finalizer milestones, so the budget interrupt fires with the reserve unspent, as under the workflow controller. `milestone_chosen_by_person` is not built: the toy's `tone` check reads the saved version's origin. Order rules (D18) are not built: there are no `not_selected` refusals, a milestone's `after` is not enforced, and the toy declares no `Requires`; they remain stage 7 work for a later cut. The `MilestoneView` conformance test from the staged plan is not built, and `MilestoneView` has no `reads()` and no `saved_in_subtree` (design 4.3), so the Risks-table mitigation for "a check reads a `MilestoneView` attribute it lacks and passes vacuously" is still pending: today the view raises `AttributeError` for the tree questions it lacks, which fails a check closed, but a check that reads through `getattr` with a default is not caught. It remains stage 7 work for a later cut. D9's `controller.declared_choice` is not built: the answer save and the options builder still read `Task.interrupt` of the synthesised `main` Task, which holds the one person point (T10).

Limits of this cut, stated in `controllers/agent.py`: one wake and one log, with `main` the only actor (wakes, `turns_in_log`, rolling summaries and the pinned block are stage 8); no child logs (stage 9); no invalidation for agent logs, so a definition that opts in is refused `invalidation_unbuilt` and the gate checks no freshness (stage 10); one person point per actor, so two milestones that ask are refused `points_unbuilt` (T10); agent-wide stop-policy opt-ins are refused `stop_policies_unbuilt`; `on_item_blocked` and a key source's `unless` are not applied, so every key is checked; and the session and the composition root still refuse an agent-controller definition `controller_unbuilt`, because approval edits, handoffs and the outbox worker's delivery re-check do not yet build their view through the controller (lifted, see the amendment below).


## Amendments from the build (1 Dec 2026): stage 7, the session binding and an example agent

The first cut of stage 7 ran the agent controller only in the kernel and its test bench; the session and the composition root refused an agent-controller definition `controller_unbuilt`. That refusal is lifted, and one shipped agent runs under the agent controller. T1 to T12 are still the recommended defaults, pending owner review; this change follows T10 (one person point per actor) and T12 (the shipped Research and Patent folders are not edited), recommended default, pending owner review. Workflow definitions are bound and run exactly as before: every new session path is taken only for a definition whose controller is not `workflow`.

| Item | Built | Tests |
|---|---|---|
| The binding | `aksha.app.session_agent` builds an `AgentController` over the agent as the mode limits it (live limits, the turn factor) and puts it on `SessionAgent.controller`; the bound tree is the controller's (`NO_TREE`). A definition the cut cannot run is refused before any store opens with the controller's own code (`points_unbuilt`, `invalidation_unbuilt`, `stop_policies_unbuilt`) as a `BindRefused` | `tests/unit/test_app_controller.py` |
| The session reads no Task tree for it | `SessionAgent.task_tree` is the tree under the workflow controller and None otherwise. The answer command, the steer command's instance check and the review rejection take it (None, as for an agent they do not know). A steer aimed at one instance of an agent-controller run is refused `controller_unbuilt` with a receipt; a steer to the run, with no instance, is queued (that `main` reads it before its next model call is not tested in this cut). The capability record lists an agent-controller definition's person points from its milestones' `asks` | `test_the_capability_record_lists_the_agents_person_point`, `test_a_steer_at_one_instance_is_refused_and_a_steer_to_the_run_is_queued` |
| Approval views (D6 `approval_view`) | `SessionAgent.approval_view_of(run, instance)`: under the workflow controller the `TaskView` of the approval's instance, or the raw log, as before; otherwise the controller's `approval_view` for that actor. Edits and handoffs build their tools from it, and the outbox worker's delivery re-check uses it for a run of a non-workflow agent (a workflow run keeps its raw-log view) | `test_an_edit_asks_again_with_facts_read_through_the_controllers_view`; `test_the_example_runs_from_the_cli_to_one_approved_delivery`, whose approval facts read `view.latest`, which a raw log view lacks |
| Not supported yet | `Finalize` of a budget interrupt reads the Task tree (`finalize_facts`): for an agent-controller run the session refuses it `controller_unbuilt` with a receipt. So is a steer aimed at one instance (above) | `test_finalize_is_refused_for_an_agent_controller_run` |
| The example agent | `src/aksha/agents/notes_triage/`: four milestones (`triage`, each title cited; `priority`, an `input` question saved by the model cited to the answer as a statement; `counsel_note`, every point cited, the finalizer; `handoff`), the shared input tools, and `send_counsel_note`, an approval-gated effect on `counsel_mail` whose facts read the counsel note through the approval view. `fakes.py` is its deterministic offline model. It is loaded from the default agent path, so the router now offers three agents | `tests/integration/test_notes_triage_agent.py`; `examples/agent-controller-conversation.md`, generated by `scripts/generate_examples.py --only agent-controller` |

Where the code differs from the text above. The person point of the example is an `input` question, not a `choice`: the answer-save plan (`tasks/choices.py`) records an empty choice, with nothing asked, when a declared choice's options are empty at the start of the actor's turn, and the candidates exist only after the model has read the notes. The priority is therefore saved by the model with a statement cite. The save path verifies only that the cited statement exists, was shown to `main` and is not superseded, which proves the person was asked and answered; the `priority` milestone's check then reads the cited span from the log and fails unless it answers this run's `priority candidate` question and names exactly the saved code, of the triaged codes. A `save_artifact` result names the kind and key, not the version, so the model names the note it sends by counting its own saves (`notes_triage.counsel_note@v1`); a wrong version is refused `stale_target`. The `handoff` milestone's check reads past the model's saved handoff too: it fails unless the log holds an `outbox.completed` for a `send_counsel_note` entry of this run whose request names the current counsel note, so a handoff saved without a delivery, or naming a version that was never delivered, fails the stop gate. Both checks read recorded facts (an answer, a delivery), never which steps the model took, so they keep D15's rule. Tests: `test_a_priority_the_cited_answer_does_not_name_fails_the_gate`, `test_a_priority_cited_to_another_question_fails_the_gate`, `test_a_handoff_with_no_delivery_fails_the_gate`.

## Amendments from the build (1 Dec 2026): stage 13, Research in agent style

`src/aksha/agents/research_agent/` is built beside the unchanged `research` folder, ahead of stages 4 to 6 and 8 to 12, taking from them only what one wake of Research needs. T1 to T12 are still the recommended defaults, pending owner review; this stage follows T8 (the empty-comparison check rewritten in the agent-style folder only) and T12 (sibling folders; the shipped Research folder, its hash and its fixtures are not edited), recommended default, pending owner review. The shipped Research definition hash is unchanged (`test_the_shipped_definitions_hash_as_before_the_controller_field`).

| Item | Built | Tests |
|---|---|---|
| A sibling imports the workflow agent's modules | Section 7.3 left open whether the loader accepts an import from a sibling agent folder. It refused one (`import_outside_api`), and moving the shared checks out of `research/` would move its hash, against T12. So the loader now allows an agent to import another agent's package (`aksha.agents.<name>`) when that package is an agent folder that imports no other agent (`agent_import_chained` otherwise), and hashes its files and pins into the importing definition (`LoadedDefinition.shared`, `SharedAgent`; entered into the hash only when there is some, so every earlier hash is unchanged). The dependency rule in `tests/architecture/rules.py` and REVIEWING.md's invariant 2 say the same. A world's offline-model hints for an agent fall back to those of the agent it builds on (`aksha.app.agent_hints`) | `test_an_agent_may_import_another_agents_package_and_hashes_its_files`, `test_a_definition_that_imports_no_agent_hashes_as_before`, `test_an_import_of_no_agent_folder_stays_refused`, `test_an_agent_that_builds_on_another_agent_cannot_be_built_on`, `test_the_definition_hashes_the_workflow_folder_it_builds_on` |
| The definition | Five milestones over the workflow checks, as section 7.3 lists them; `scope` holds the one person point. `research_agent.checks.discover_done` (T8) leaves out of the records read only those a reading step classified as a kind that does not sell (it recorded the `doc_kind` decision or a non-selling schema such as `feedback_items` beside the record, and no step recorded `page_facts` or `price_table` for it). It fails closed: a record read without a recorded kind decision, such as a page fetched without `extract`, still counts and must be listed or excluded, as in the workflow check. It reads the actor from the view's `instance` explicitly | `tests/agents/research_agent/test_checks.py` |
| Reading its own saves | Section 4.3 has milestone checks read the owner's current slots; the save path is stricter: an artifact cite must name a version this actor read. A workflow Task's declared reads are those reads; `main` declares none, and the general artifact tools are stage 6. So the agent declares its own read tool, `read_artifact`, over `ToolContext.artifacts` (ADR-P09 D3), returning each version it shows as a recorded read. Nothing in the runtime changes | `test_every_artifact_cite_rests_on_a_read_artifact_read_before_it` |
| The context policy | One conversation holds the whole job. Masking drops old results from the window (the replayed rules, like a model without recitation, then lose what they read), so the definition turns masking and summaries off until stage 8 builds the pinned block and rolling summaries | the conversation test below |
| Routing | The router picks by purpose; two identical purposes would raise a route question for every research request. The agent's purpose names how to start it by name and shares no word a research request uses, so the router keeps serving the workflow agent until stage 16 | `test_a_request_that_names_no_agent_is_never_routed_to_it` |
| The offline model | `research_agent/fakes.py` replays the workflow agent's offline rules phase by phase in one conversation, each call tagged with its phase in its call ID, and reads the artifacts a workflow Task would be shown through `read_artifact`. For the example request its outputs equal the workflow agent's, span IDs aside, and the Research eval set passes under it case for case | `test_its_outputs_are_the_workflow_agents_for_the_same_conversation`, `test_the_research_eval_set_passes_under_the_agent_style_definition`; `examples/research-agent-conversation.md`, generated by `scripts/generate_examples.py --only research-agent` |

Where the code differs from section 7.3. `profiles` declares no `on_item_blocked="partial"`: the agent controller does not apply it yet, so a company with no profile fails the stop gate instead of leaving an explicit unknown, and the definition does not claim otherwise. `subagents=Subagents(max_depth=1)` and `pins=` are not declared: child logs (stage 9) and the pinned block (stage 8) are not built. The agent runs with `invalidation="off"`, which the agent controller requires until stage 10, where the workflow Research rebuilds.

## Amendments from the build (1 Dec 2026): stage 14, Patent in agent style

`src/aksha/agents/patent_agent/` is built beside the unchanged `patent` folder, ahead of stages 4 to 6 and 8 to 12, taking from them only what one wake of Patent needs. T1 to T12 are still the recommended defaults, pending owner review; this stage follows T10 (named person points on one actor) and T12 (sibling folders; the shipped Patent folder, its hash and its fixtures are not edited), recommended default, pending owner review. The shipped Patent, Research, `notes_triage` and `research_agent` definition hashes are unchanged.

| Item | Built | Tests |
|---|---|---|
| Named person points (D10, T10) | Every milestone that asks is a person point named after it. With one, nothing changes: `main`'s `Task.interrupt` is that point and `ask` keeps its schema. With more than one, the registry gives that agent an `ask` whose required `point` is one of the asking milestones (`tools.loader_added.loader_added_decls`, so no other definition's tools hash moves), `loop/calls._asked` raises at the point `controller.declared_choice(actor, point)` names (`point_unknown` when none), and `interrupt.raised` records `point`. `main`'s `Task.interrupt` is the point that saves a choice (or the first), so the answer save and the options builder read it as before; two points that each save a choice are refused `points_unbuilt` | `tests/integration/test_agent_person_points.py` |
| The choice check | `chosen_by_person` compares the saved choice's writer with `view.owner(kind)`: a `TaskView`'s own Task path, as before, and under the agent controller the milestone that owns the kind (`MilestoneView.owner`). The Patent definition uses `chosen_by_person` for `selection` | `test_chosen_by_person_passes_as_a_milestone_check` |
| An empty choice | `tasks.choices.answer_save_plan` records an empty choice only when `view.empty_choice_due()`: always for a `TaskView`, and under the agent controller only once `main` asked at the point and was answered `nothing_to_choose`. `main` takes every turn from the first, so options empty at a turn may only mean the table they are built from is not saved yet | `test_an_empty_choice_is_recorded_only_after_main_asked` |
| A key source's `unless` | The stop gate leaves out of a `for_each` milestone the keys whose `unless` check passes on their view, as `tasks.status.instance_keys` does for a fan-out (a raise keeps the key). The deep-tier milestones run over the candidates with the workflow deep tier's filter, `portfolio.not_deep` | `test_a_key_sources_unless_leaves_keys_out_of_the_stop_gate` |
| The session's delivery re-check | The outbox's authority took each approval tool's definition hash by tool name across every loaded agent, so with `patent` and `patent_agent` both declaring `send_packet`, an approved workflow send was refused `definition_changed`. It now takes the tools and the hash of the agent whose run the entry belongs to | `test_its_outputs_are_the_workflow_agents_for_the_same_conversation` (the workflow run beside `patent_agent` ends complete) |
| The definition | Eleven milestones over the workflow checks, as section 7.4 lists them, with the workflow select Task's interrupt as the `selection` point and the extract Task's as the `extraction` point. `audit` is `patent_agent.checks.audit_sample_covered`: the portfolio kit's goal, then the audit sample's prior art and comparison saved. Above eight candidates `main` reads `read_board` (the kit's board over saved artifacts; the two columns that read the Task tree become whether the extraction and the recommendation are saved, and the spend per candidate is left out) and decides with `commit_round` under this agent's name, with the workflow spec's caps, sample and seed. `read_artifact` reads its own saves and the research outputs the recommendation cites | `test_the_definition_hashes_the_workflow_folder_it_builds_on`, `test_every_artifact_cite_rests_on_a_read_artifact_read_before_it` |
| The offline model and the evals | `patent_agent/fakes.py` replays the workflow agent's offline rules phase by phase in one conversation, reading what each workflow Task would be shown through `read_artifact` (a per-candidate kind read whole is read one key at a time, under the result cap). For the example request its outputs equal the workflow agent's, span IDs and namespace aside, and the Patent eval set passes under it case for case. The eval adapter `patent_agent` maps the portfolio outputs onto `main`: its deciding turns (those that read the board or commit a round), its turns by the tier of the next save, and the kit's goal on the log as each turn read it | `test_its_outputs_are_the_workflow_agents_for_the_same_conversation`, `test_the_patent_eval_set_passes_under_the_agent_style_definition`, `test_the_portfolio_set_under_it_fails_only_the_board_only_check`; `examples/patent-agent-conversation.md`, generated by `scripts/generate_examples.py --only patent-agent` |

Where the code differs from D10 and section 7.4. `Task` gains no `interrupts` field: `Task` is part of the extension API surface, adding a field bumps `API_VERSION`, and the API version is in every definition hash, so the shipped hashes would move against T12. The points live on the milestones, `controller.declared_choice` names them, and `main`'s one `Task.interrupt` holds the point that saves; the workflow controller answers `declared_choice` with the Task's one interrupt. `milestone_chosen_by_person` is not a new name for the same reason: `chosen_by_person` reads the owner through the view. `ADMITTED` is not a new key source: the workflow deep tier's `unless` filter over the candidates gives the same keys (admitted plus the audit sample above eight candidates, every candidate at or below). The order rule `Requires(tool="fill_form", saved="patent.selection")` (D18) is not built: `after` is documentation only, so a model could fill a form before the selection; the selection itself is still saved only by the runtime, and the send still needs a person's approval of the exact packet. `subagents=` and `pins=` are not declared: child logs (stage 9) and the pinned block (stage 8) are not built, and the agent runs with `invalidation="off"`, where the workflow Patent rebuilds.

The proof row 14 names is met for the Patent set and the shipped hash, not for the portfolio set. On the twenty-candidate world three of its four checks pass (the audit catches the planted wrong drop, the tiers save turns, the goal holds); `portfolio.board_only` fails, as `test_the_portfolio_set_under_it_fails_only_the_board_only_check` pins. The check measures a supervisor that reads only the board, and under one actor the turns that decide are `main`'s, offered every tool and holding every document it read. It needs the supervisor, or the per-candidate work, in a child log of its own: stage 9.

## Amendments from the build (2 Dec 2026): agent mode on real models

Live runs of `research_agent` and `patent_agent` on `gpt-6.2-sol` (1 Dec 2026) both ended `blocked` within minutes. After a person answered a question, the model answered the person in plain text, up to three times in a row. The first cut of stage 7 read a text-only reply as a `finish` (`loop/classify.py` classifies a reply with no tool calls `final_answer`), the stop gate refused each as incomplete, and the `max_finish_vetoes`-th refusal ended `main` FAIL. Research had found all five competitors and ended with 9 checklist items unmet after 11 turns; Patent ended with 22 unmet after 8 turns. The veto limit was ending runs whose model never asked to stop. This amendment changes the agent controller only; the workflow controller's behaviour, records and transcripts and every workflow definition hash are unchanged. It takes part of stage 8 (the pinned block) ahead of the rest, within one wake, and departs from "Pause" in the table of kernel sites: a text-only reply does not end the wake `open` here, because one wake is one run in this cut and an `open` outcome needs the wake events of T6.

| Item | Built | Tests |
|---|---|---|
| A reply is a message | The turn end is classified as before (`final_answer`, candidate `finish`), so the recorded candidate is unchanged. `LogPolicy` reads whether the turn called `finish` (`controllers.agent.finish_called`, from the turn's call steps). A text-only reply runs no gate and records no `completion_check.evaluated`; it is a CONTINUE with code `reply` (`stop_policy.core.REPLY`), recorded as `stop.decided{reply: true}` (a new optional field), which `budgets.records.is_veto` does not count. Its reason is the nudge: the reply was shown to the person, it does not end the work, then the to-do list. The session thread shows the reply's text from the model step, as it shows any reply. Only an explicit `finish` reaches the stop gate | `test_text_only_replies_are_messages_and_the_run_still_completes`, `test_a_reply_is_no_veto_so_explicit_finishes_keep_their_own_limit` |
| The to-do list | `AgentController.todo`: the unmet milestones (with "k of n keys met" for a `for_each` milestone) and the next item, the first unmet one whose milestone's `after` is met (a suggestion only; `after` still refuses nothing). A refused `finish`'s reason is this list; `context.notices.continue_reason` shows a veto as before ("The runtime did not accept your finish: ...") and a reply's nudge as recorded | `test_a_refused_finish_returns_the_todo_list` |
| The pinned block | `AgentController.checklist`: every gate item met or unmet with its check's first line, per key where `for_each` applies, and the next item, capped at 6,000 characters of item lines. `Frame.pinned` carries it; context assembly places it after the turns and the recitations and before the refused-finish reason, so masking and summaries never drop it. It is the stop gate run on the log as it stood before the turn's model step, so a resumed turn rebuilds the same bytes and replay re-derives it. The workflow frame pins nothing | `test_the_checklist_is_pinned_in_every_turn_and_rederives_from_the_log`, `test_masking_never_drops_the_checklist`, `test_a_resumed_turn_rebuilds_the_same_checklist` |
| The no-progress limit | `LogPolicy.limit` applies the stop-veto limit to explicit finishes only, then `AgentController.no_progress` to any CONTINUE after `main`'s turn: it counts `main`'s model turns since the last progress fact (a save, an ask or approval request, a person's answer, input or grant, a delivered effect, or new evidence: a tool read of an input no tool read before in the run, or passages minted or first shown to `main`, `controllers.agent.idle_turns`) and, at `no_progress_turns` (default 12) or more, compares each gate item's met or unmet state before the last `no_progress_turns` of them with the state now. Unchanged, it ends `main` as a limit ends a leaf (ADR-P16 S5): the gate is recorded `on: limit`, `main` is DONE when it passes and FAIL otherwise, with the limit `no_progress` on the decision. The evaluation's in-flight pop mark carries the limit, so the root's `blocked` reason names it (`blocked: main (no_progress); unmet: ...`). `no_progress_turns` is an `AgentController` setting, not a definition field: a new field on `Agent` or `Limits` moves `API_VERSION` and with it every definition hash. The run budget still bounds every run | `test_the_no_progress_limit_ends_a_model_that_only_talks`, `test_the_no_progress_limit_counts_tool_turns_that_change_nothing`, `test_a_save_that_changes_no_milestone_still_starts_the_count_again`, `test_a_milestone_that_turns_met_on_its_own_starts_the_window_again`, `test_the_no_progress_limit_is_a_controller_setting`, `test_the_no_progress_limit_ends_a_finished_job_complete`, `test_a_long_stretch_of_new_reads_is_progress`, `test_reading_the_same_record_again_is_no_progress` |
| The agents' instructions | `notes_triage`, `research_agent` and `patent_agent` say they work on their own, that the person sees their messages but a reply does not end the work, and that they call `finish` only when the checklist is met. This moves those three definition hashes, not the workflow ones | the agent suites, unchanged |

The limit's size and what counts as progress come from the recorded traces on the same model. Under the workflow controller, the live Patent run of 28 Nov 2026 (`examples/live/patent-2026-11-28/events.jsonl`) went up to eleven model turns in one Task without a save (reads, a failed fill being corrected, searches); counting new evidence as progress, its longest stretch is three turns. and the 1 Dec Research run went five tool turns without a save while it searched and fetched competitors' pages. One actor holds the whole job here, so such stretches add up across items. A turn that brings new evidence is therefore progress, and only turns that bring nothing new (text replies, failed or repeated calls, re-reads) count; twelve of those in a row end `main`.

Each new guard was seen failing once on a planted violation: a text-only reply sent to the gate, the checklist left out of the tail, a veto whose reason is the gate message only, the no-progress limit turned off, a reply counted as a veto, progress facts ignored, new reads not counted as progress, and the state comparison removed.

## Amendments from the build (2 Dec 2026): the per-input read generation, ahead of stage 10

A live run of `research_agent` on `gpt-6.2-sol` (2 Dec 2026) saved its competitors list, read it with `read_artifact`, saved it again (`v2`) and read `v2`. Every later save was refused `read_invalidated`, naming the `v1` read that `v2` had replaced, eight times, although the model had read `v2` and said so in its replies. Under the agent controller one actor, `main`, holds every read of the run, so a version read early stayed in the lineage of every later save. Under the workflow controller each Task instance holds its own reads, so it never showed there. This is the part of T5 that does not wait for stage 10: reads have a generation per input. The rest of T5 (a stale wake starting a new generation for the inputs its plan names), the stale-read rules and `stale_input_unread` remain stage 10.

| Item | Built | Tests |
|---|---|---|
| The read generation | `artifacts.lineage.read_generation`: an instance's read of an artifact version is superseded by its later read of a newer version of the same artifact, whole or at the same path (a read at one path covers that path only). A later read of an older version supersedes nothing, and record, query and statement reads are never superseded (they wait for source versions, ADR-P05). `lineage_reads` applies it to the instance's recorded reads in log order, then the step's pending reads; it is a pure function of the log, so a resumed or replayed save re-derives it | `test_read_generation_supersedes_only_by_a_later_read_of_a_newer_version` |
| The save builds on it | `ArtifactStore.save` takes its lineage, the currency check (ADR-P04 check 4), the evidence for citations and the relation checks from `lineage_reads`. Only the latest version read of each artifact is checked, so a save is refused `read_invalidated` only when that read is stale: the artifact was replaced and the instance has not read the replacement. A save by the instance itself is not a read: an instance that saved `v2` must still read it before a dependent save. The `read.recorded` facts are unchanged; both reads stay recorded. A primary input whose read a newer one superseded is refused `read_invalidated` at `/primary_inputs/i` | `test_reading_the_newer_version_supersedes_the_older_read`, `test_a_primary_input_whose_read_was_superseded_is_refused`, `test_reading_the_new_version_supersedes_the_old_read_and_the_save_succeeds`, `test_a_save_that_never_read_the_new_version_is_still_refused` |
| The refusal says what to do | `read_invalidated` now reads `<read> was read, and <current> has replaced it: read the current version, <current>, then save again`. It names the version, not a tool: the runtime names no agent's tool, and a workflow Task reads through its context | `test_a_replaced_read_says_which_version_to_read`, `test_a_save_that_never_read_the_new_version_is_still_refused` |
| Both controllers | The rule is in the save path, with no branch on the controller kind. A workflow Task instance reads two versions of one artifact only if it is shown both, which no shipped workflow run does: the workflow controller's behaviour, records and transcripts and every definition hash are unchanged (the Research, Patent, portfolio, memory, invalidation, rebuild and record-replay suites pass unchanged) | the workflow suites, unchanged |

ADR-P04 D6 says a save records every read, never a subset; it now says every read of the current generation, as the rebuild re-entry already cut a generation (ADR-P05 D7). The superseded read stays a recorded fact, so nothing the instance read is lost from the log; it is only no longer what the save builds on. Each new guard was seen failing once on a planted violation: the generation turned off (the save after re-reading `v2` is refused again, and the superseded primary input is refused at the currency check instead), and the currency check turned off (the save that never re-read `v2` succeeds).

## Amendments from the build (2 Dec 2026): order rules (D18)

Under the agent controller a milestone's `after` was documentation only, so a model could save a milestone's output before what it depends on: `patent_agent` could fill a form for a candidate before the person's selection was saved, and only the stop gate at `finish` would catch it, after the work was done on the wrong basis. This amendment builds D18 in its smallest general form. It changes the agent controller only: the workflow controller answers the new question with None, so the workflow controller's behaviour, records and transcripts and every workflow definition hash are unchanged.

| Item | Built | Tests |
|---|---|---|
| The question | `Controller.order_refusal(log, actor, kind, key)`: `(code, pointer, message)` when `actor` may not save full kind `kind` at `key` yet, else None. The save path (`loop/calls._dispatched`) asks it for each save a tool asks for, after the choice binding (`answer_only`) and the own-key rule and before the store saves, and never for the runtime's save of a person's answer or of an empty choice (a save request with `answer` set, `loop/answers.save_from_answer`); a refusal is the error the model reads and nothing the step asked for commits. Every save of one call is checked against the log before that call, so a prerequisite and the item after it saved in one call are refused `requires_unmet` (stricter, never a bypass). The workflow controller returns None: its scheduler enters a Task only once its `needs` are met | `test_a_save_before_its_after_is_met_is_refused_and_succeeds_once_it_is` |
| `requires_unmet` | A save of a kind a milestone writes is refused while a required milestone its `after` names has an unmet item (`AgentController.blocked_by`): the item at the save's key when both milestones run `for_each` and the prerequisite has an item there (`packet[C1]` waits for `forms[C1]` only), else every item (`forms[C1]` waits for `selection`; `table` waits for every `recommendation`). The save's item key is its key up to the first `~`, the runtime's form-key convention (`forms.tools.form_key`: a filled form of `C1` is saved at `C1~<form>`). A prerequisite the gate does not check (optional, or every key left out by `unless`) never blocks. The message names the milestone item, what it waits for, the first unmet item's check line, and what to do (`forms[C1] comes after selection, not met yet: ... Meet selection first, then save form again.`) at `/kind` | `test_a_save_before_its_after_is_met_is_refused_and_succeeds_once_it_is`, `test_a_form_waits_for_the_selection_and_only_a_selected_candidate_gets_one` |
| `not_selected` | A save of a `for_each` milestone's kind is refused when its keys are the list a person point saves (the key source's kind is one of `controller.answer_kinds()`) and the save's item key is not on that list, or nothing is chosen yet; at `/key`. Once a choice is saved, `not_selected` is checked before `requires_unmet`, since no order being met lets an unchosen key through; before any choice, `requires_unmet` comes first. It holds because no tool can save the choice kind (D9) | `test_a_save_for_a_key_the_person_did_not_choose_is_refused_not_selected` |
| Pure and replayable | Both refusals are computed from the log before the save, through the same stop-gate items the checklist reads, so a resumed or replayed step re-derives them and every recorded decision re-derives | `test_the_order_refusals_are_a_pure_function_of_the_log_and_replay_rederives` |
| The pinned checklist | An unmet item an order blocks ends with `[blocked by order: after <items>]` (at most three named, the rest counted). The next item is the first unmet item no order blocks, per key, instead of the first whose milestone's `after` is wholly met | `test_the_checklist_marks_the_item_an_order_blocks`, `test_the_checklist_is_pinned_in_every_turn_and_rederives_from_the_log` |
| The contract table | The Enforced column reads `order` for an agent milestone with an `after` (its saves wait for it) and `free` otherwise; workflow tables still read `scheduler` | `test_an_agent_contract_lists_its_declared_milestones` |

Where the code differs from D18 and from section 7.1 of the design:

1. The rule is derived from `after`, not declared as `Requires(tool=..., saved=..., key_in=...)`. Every shipped agent-style definition already states its order in `after`, and the loader already refuses an unknown name or a cycle there (stage 3). A declared rule would add an `order` field to `Agent`, which moves `API_VERSION` and with it every definition hash, workflow ones included (T12). D19's "`after` is documentation only" under the agent controller no longer holds; the harness still never picks the next step.
2. The refusal is at the save, by kind, not at the policy gate, by tool. The gate decides on a proposed call's name and arguments (ADR-P11), and which kind and key a call saves is known only from the body's save requests; a tool such as `save_artifact` saves any kind. A gate rule by tool name would also put tool names into an order the runtime enforces. The save path is where `answer_only` and the listed-keys refusal already sit.
3. Asking at a person point is not refused by order: D18 names saves only, and the runtime's own save of a person's answer, or of an empty choice, is never refused by order either (`calls._dispatched` asks `order_refusal` only when the save request carries no answer), so an answer given before the point's `after` is met is saved and the run carries on (`test_the_runtime_saves_an_answer_its_milestones_after_does_not_allow_yet`, `test_the_runtime_records_an_empty_choice_its_milestones_after_does_not_allow_yet`). One consequence is left open for the owner: a model that asks at a choice point before the options can be built is told `nothing_to_choose`, and an empty choice may then be recorded (`MilestoneView.empty_choice_due`) before the work its options come from; the stop gate still requires every milestone the choice comes after.
4. The workflow controller declares no extra `order` rules (section 7.1's optional extra orders): it has none to enforce beyond `needs`.

The shipped agent-style definitions' `after` lists needed no change: `notes_triage`, `research_agent` and `patent_agent` complete under their fake models with no order refusal, and the Research, Patent and portfolio eval sets give the same verdicts as before (the portfolio set still fails only `portfolio.board_only`, stage 9). Their module docs now say `after` is enforced, which moves the `research_agent` and `patent_agent` definition hashes; `notes_triage` and the workflow `research` and `patent` hashes are unchanged. The recorded example conversations of the agent-style agents (`examples/*-agent-conversation.md`, `examples/agent-controller-conversation.md`) predate the checklist's order marks, so their recorded context hashes and chain heads are of the earlier build. Each new guard was seen failing once on a planted violation: the save path's question removed (the early save, the unchosen key and the order block all pass through), the `not_selected` branch removed, and the checklist's order mark removed.
