# One runtime, two controllers

*As of 2 Dec 2026. Design record: [ADR-P32](../design/adr/ADR-P32-one-runtime-two-controllers.md) (Proposed; its open decisions T1 to T12 carry recommended defaults pending owner review). Index: [architecture, in layers](README.md).*

Aksha runs every agent on one runtime. What differs between agents is who decides the next step. Under the **workflow controller** code decides: the agent declares a Task tree and the scheduler walks it. Under the **agent controller** the model decides, turn by turn: it calls tools, asks the person at a declared point, saves outputs and calls `finish`. A definition names its controller in one field, `Agent.controller`, and `workflow` is the permanent default.

The controller only proposes. It reads the log and the definition, writes nothing, and imports no clock, randomness, store, model or adapter ([`tests/architecture/test_controller_purity.py`](../../tests/architecture/test_controller_purity.py)). Everything that makes a step trustworthy is the kernel's, and the kernel is the same code for both: the policy gate, approvals, the outbox, the save path with its citations, the stop gate and its checks, budgets, the recorded decision and crash-safe resume.

## Diagram: no arrow into the log starts at a controller

```mermaid
---
title: The controller proposes the next step; only the kernel records and runs it
---
flowchart TD
    L[("Log: facts only<br/>runtime/storage")] --> V["Projection of the log<br/>StopView"]
    V --> C{"Controller<br/>runtime/controllers"}
    C -->|"workflow: walks the declared Task tree"| D["Proposed next step"]
    C -->|"agent: reads the recorded model reply"| D
    D --> K["Kernel: holds, stop gate, policy gate, limits<br/>stop_policy, policy, budgets"]
    K -->|"record the decision"| L
    K --> X["One durable step: a model turn or a tool call<br/>loop, execution, outbox"]
    X -->|"record the result"| L
```

Caption: both controllers hand the kernel the same kind of decision, so both pass through the same checks before anything is recorded. Notice that every arrow into the log starts at the kernel or at a step it ran, which is why swapping the controller cannot weaken a guarantee.

| Question the kernel asks | Workflow controller | Agent controller |
|---|---|---|
| Who acts next? | The scheduler's pick in the Task tree | `main`, the model taking the log's turns |
| What may that actor do? | Its declared `Task` | One synthesised `Task`: every listed tool, every milestone's kinds, every milestone's person point (named, through `ask(point=...)`, when there are several; at most one saves a choice) |
| When is it done? | The Task's completion check | The stop gate: every required milestone's check and the agent's completion checks, run when the model calls `finish` (a text-only reply is a message to the person, not a finish) |
| What does a check or an approval read? | A `TaskView` of the instance | A `MilestoneView` of `main` |
| How does a run end short? | Blocked Tasks and unknowns from the scheduler | `main` blocked, and every unmet required milestone as an `unverified` unknown |

The code is [`runtime/controllers/workflow.py`](../../src/aksha/runtime/controllers/workflow.py) and [`runtime/controllers/agent.py`](../../src/aksha/runtime/controllers/agent.py) behind one protocol in [`runtime/controllers/ports.py`](../../src/aksha/runtime/controllers/ports.py).

## What each guarantee means under each controller

"Same code" means no branch on the controller kind. A row marked not built says what happens instead today.

| Guarantee | Under the workflow controller | Under the agent controller, today |
|---|---|---|
| Policy gate | Every call is checked against the Task's tools, deny by default | Same code, over the synthesised `main` Task; a tool the definition does not list is refused |
| Approvals | Bound to the exact arguments by signature; the outbox re-checks before delivery | Same code. The request, an edit, a handoff and the session's delivery re-check build the facts from `approval_view`, the same `MilestoneView` the request was signed with |
| A person's choice | The runtime saves the chosen codes; a tool's save of that kind is refused `answer_only` | Same code, through `controller.answer_kinds`. Each milestone that asks is a person point; with more than one, `ask` names the point (T10), and at most one point saves a choice. An empty choice is recorded only once `main` asked there |
| Order rules | The scheduler runs Tasks in `needs` order | A milestone's `after` is enforced at the save: a save of its kind is refused `requires_unmet` while a required milestone it comes after is unmet (at the same key when both run `for_each`, so `forms[C1]` waits for `selection` and `packet[C1]` for `forms[C1]`), and a save at a key the person did not choose is refused `not_selected`. Both are pure functions of the log; the checklist marks each item an order blocks. Asking at a person point is not refused by order, and neither is the runtime's save of the person's answer or of an empty choice |
| Outbox | One entry per effect, keyed by meaning; never sent twice | Same code, nothing new |
| Citations | Verified on every save against the cite policy of the kind | Same code: the save path verifies spans and statements whoever proposed the save |
| Reads a save builds on | Each Task instance's own reads; a later read of a newer version of an artifact supersedes the instance's older read of it | Same code, over `main`'s reads of the whole run: a save builds on the latest version `main` read of each artifact and is refused `read_invalidated` only if that version was replaced and `main` has not read the replacement; the refusal names the current version to read (T5, in part) |
| Invalidation | A changed input reopens what cites it; rebuild runs | Not built: a definition that opts in is refused `invalidation_unbuilt` (stage 10) |
| Checks and stop gate | Each Task's completion check; a text-only reply is a finish | The stop gate on an explicit `finish` only; a refused finish returns the to-do list (what is unmet, what is next). The root runs the gate again before a wake ends `complete`, so no wake ends complete while a milestone check fails |
| Replies to the person | A text-only reply is a finish request, judged by the completion check | A text-only reply is a message: the thread shows it, no gate runs, no refusal is counted, and the next turn carries the runtime's nudge (`stop.decided{reply: true}`) |
| What the model is shown of its progress | The recitation, once results are masked | The pinned milestone checklist in every turn's context, after the turns and recitations and followed only by the runtime's refusal or nudge when there is one: each required milestone met or unmet with its check's reason, per key, and the next item, derived from the log before the turn, so masking never drops it and replay rebuilds it |
| A model that works without progress | Turn limits a Task declares (none by default), the stop-veto limit and the budget | The no-progress limit: twelve model turns in a row (a controller setting) that save nothing, ask nothing, receive nothing from a person, read no evidence new to the run and change no milestone end `main`, DONE if the gate passes, else FAIL with the limit `no_progress`; the stop-veto limit counts explicit finishes only; the budget bounds everything |
| Finalization reserve | Held back for the finalizer Tasks | Same code, held back for the finalizer milestones |
| Headless | Every deny holds; asks become allows; a sandbox is required | Same start rule and gate code; not yet exercised by an agent-controller test |
| Resume | Recovery resumes a run from its recorded decisions | Same driver: a kill inside a model step or after a send lands resumes to the same outputs and never sends twice |
| Replay | Recorded decisions re-derive from the log prefix they read | Same check, `loop/rederive.py`, run on the agent toy |
| Budgets | Per run, from `Agent.budget` | Per run (one wake is one run in this cut) |

## Status

The words are exact. **Built**: in main, tested, and run by a shipped agent. **Built but dark**: in main and tested, but no shipped agent runs it. **Designed**: decided in ADR-P32, no code. **Planned**: a stage of ADR-P32's plan whose shape the record only outlines.

| Part | Status | Where |
|---|---|---|
| The seam: the `Controller` protocol and the kernel asking it at every stop site | Built | Stages 1 and 2, [#129](https://github.com/SaiiPittu/aksha/pull/129); `runtime/controllers/ports.py` |
| The workflow controller | Built: Research and Patent run under it, unchanged | [#129](https://github.com/SaiiPittu/aksha/pull/129); `runtime/controllers/workflow.py` |
| The definition field and milestones | Built: `Agent.controller`, `Milestone`, the loader's refusals and the contract table (its Enforced column reads `order` for an agent milestone with an `after`) | Stage 3, [#130](https://github.com/SaiiPittu/aksha/pull/130); `runtime/definitions/` |
| Order rules (D18): `requires_unmet` and `not_selected` at the save, derived from `after`, and the order block in the pinned checklist | Built: every agent-style run is held to it, `notes_triage` included; `research_agent` and `patent_agent` complete under their fake models with no order refusal | [#145](https://github.com/SaiiPittu/aksha/pull/145), ADR-P32 amendment of 2 Dec 2026 (order rules); `AgentController.order_refusal`, `tests/integration/test_agent_controller.py` |
| The agent controller, one wake | Built: kernel since [#131](https://github.com/SaiiPittu/aksha/pull/131); bound in the session since the example agent. The CLI path is tested end to end; HTTP and the web app use the same session but have no agent-controller test | Stage 7 first cut; `runtime/controllers/agent.py`, `aksha.app.session_agent` |
| Working autonomously on real models: a reply is a message, the to-do list on a refused finish, the no-progress limit | Built: run by `notes_triage`, and by `research_agent` and `patent_agent` by name. Tested offline with scripted fake models, and both agents completed the example tasks on a live model on 2 Dec 2026 ([Research](../../examples/live/research-agent-2026-12-02/README.md), [Patent](../../examples/live/patent-agent-2026-12-02/README.md)) | ADR-P32 amendment of 2 Dec 2026; `runtime/controllers/agent.py`, `tests/integration/test_agent_controller.py` |
| The pinned block (the milestone checklist) | Built, within one wake; rolling summaries across wakes are still stage 8 | Part of stage 8, ahead of the rest; `Frame.pinned` in `runtime/context/assembly.py` |
| The example agent `notes_triage` | Built | [`src/aksha/agents/notes_triage/`](../../src/aksha/agents/notes_triage/), [example conversation](../../examples/agent-controller-conversation.md) |
| Child logs for subagents | Designed; the first three pull requests are built but dark: the `child.spawned`, `child.started` and `child.returned` event types, closed and deduplicated per run and name, and their readers (`open_children`, `child_result`); the declaration, a `SUBAGENTS` constant in an agent-controller folder that adds a reserved `spawn_subagent` to that agent's registry only, with a spawned child's narrowed `Task`; and the spawn as a hold inside the wake: the spawn step commits `child.spawned`, `main` pushes each open child in call order instead of taking a turn or finishing, the child works in its own window, returns once with the decision that pops it, and a wake that ends with a child open returns it `abandoned`. No shipped definition declares `SUBAGENTS`, so no shipped run behaves differently | Stage 9, ADR-P32 amendment of 3 Dec 2026 (stage 9); `runtime/controllers/children.py`, `runtime/definitions/subagents.py`; T2, T3, T6, T7 |
| Invalidation in agent mode | Designed; the per-input read generation of T5 is built for both controllers (a save builds on the latest version read of each artifact) | Stage 10; T4, T5, T11. The read generation: ADR-P32 amendment of 2 Dec 2026, `runtime/artifacts/lineage.py` |
| Research in agent style, `research_agent` | Built but dark: run by name only; the router keeps serving the workflow `research` until the switch (stage 16) | Stage 13; [`src/aksha/agents/research_agent/`](../../src/aksha/agents/research_agent/), [example conversation](../../examples/research-agent-conversation.md); T8, T12 |
| An agent building on another agent's package | Built: the loader allows one level and hashes the imported folder into the importing definition | Stage 13; `runtime/definitions/loader.py` (`SharedAgent`) |
| Named person points | Built but dark: `ask(point=...)` when an actor has several, recorded on `interrupt.raised`; `controller.declared_choice`; only `patent_agent`, itself dark, declares more than one point | Stage 14 (T10); `runtime/controllers/agent.py`, `tests/integration/test_agent_person_points.py` |
| Patent in agent style, `patent_agent` | Built but dark: run by name only; the router keeps serving the workflow `patent` until the switch (stage 16). The Patent eval set passes under it; the portfolio set passes three of its four checks, and `portfolio.board_only` fails until child logs (stage 9) | Stage 14; [`src/aksha/agents/patent_agent/`](../../src/aksha/agents/patent_agent/), [example conversation](../../examples/patent-agent-conversation.md); T10, T12 |
| `run_workflow` composition | Planned | Stages 17 and 18; T7, T9 |

What the agent controller does not do yet, all stated in [`runtime/controllers/agent.py`](../../src/aksha/runtime/controllers/agent.py): one wake per log and `main` the only actor (wakes across runs and rolling summaries are stage 8); no child logs; no invalidation; at most one person point per actor that saves a choice; no order refusal of an `ask` (orders refuse saves only); a milestone's `on_item_blocked="partial"` is not applied (every key a source lists, less those its `unless` leaves out, is checked); a person's `Finalize` of an agent run's budget interrupt, and a steer aimed at one instance, are refused `controller_unbuilt`.

## Working autonomously on a real model

A model on a real provider often answers the person in plain text in the middle of the work. On 1 Dec 2026 both agent-style example agents ended `blocked` within minutes on `gpt-6.2-sol` that way: each text reply was read as a finish, refused, and the third refusal ended the run with most milestones unmet ([live mode](../live-mode.md)). Under the agent controller now:

1. A text-only reply is a message to the person. The thread shows it like any reply; it runs no stop gate and counts no refusal, and `main` takes another turn whose context ends with the runtime's nudge: the reply did not end the work, what is unmet, and the item to work on next.
2. Only an explicit `finish` call reaches the stop gate. A refused finish returns the same to-do list.
3. Every turn's context carries the pinned milestone checklist after the turns and recitations, followed only by the runtime's refusal or nudge when there is one. It is a pure function of the log as it stood before the turn: each required milestone and completion check met or unmet with its check's first line, per key for a `for_each` milestone, and the next item. Masking and trimming act only on the turns, so they never drop it, and replay rebuilds it byte for byte.
4. The no-progress limit replaces the role the refusal limit was wrongly playing. Twelve model turns in a row (`AgentController.no_progress_turns`) that save nothing, ask nothing, receive nothing from a person, read no evidence new to the run and leave every milestone met or unmet as it was end `main`: DONE when the gate passes, else FAIL with the limit `no_progress`, so the wake ends `blocked`. New evidence is progress: a tool read of an input the run has not read, or passages minted or first shown to `main` (a document paged further); a re-read is not. The limit compares met or unmet state only at the window's start and now, so a milestone that turns met and back inside the window counts as no change. Under the finalization reserve a text reply no longer finishes; it spends reserve turns until the no-progress limit or the reserve ends the run. The refusal limit still applies to explicit finishes, and the run budget bounds everything.

On 2 Dec 2026 both agents ran the assignment's example tasks again on `gpt-6.2-sol`, and both ended `complete`. `research_agent` found all five competitors and saved every milestone in 27 model calls and 3.7 minutes; `patent_agent` asked two missing details and the selection, filled both forms for C1 and held the packet unsent, as the request asked, in 34 model calls and 11.7 minutes. Each model replied to the person in plain text before the work was done (twice and once); each reply was shown as a message and the work went on. The research run needed one more fix first: its second round, on #140, ended `no_progress` because every save after it re-saved the competitors list was refused `read_invalidated`, the run's earlier read of the old version still counting after it had read the new one. [#141](https://github.com/SaiiPittu/aksha/pull/141) makes the latest version read of each artifact the one a save builds on. Each export has the events, the inspector, the outputs, the trace, the settings to reproduce and a short table of the rounds that led to it: [research](../../examples/live/research-agent-2026-12-02/README.md), [patent](../../examples/live/patent-agent-2026-12-02/README.md).

## The example agent

[`notes_triage`](../../src/aksha/agents/notes_triage/agent.py) ships with the package and runs offline with its own deterministic fake model. It declares four milestones instead of a Task tree:

1. `triage`: one entry per candidate in the person's invention notes, each title cited to the note it comes from.
2. `priority`: the person names the candidate that matters most (an `input` question, the agent's one person point); the model saves it cited to that answer as a statement. The save verifies the person was asked and answered; the milestone's check reads the cited answer and fails unless it names exactly the saved code.
3. `counsel_note`: the note for counsel on that candidate, every point cited; the budget keeps a reserve for it.
4. `handoff`: the model's record of the send, which the check holds to the log: it fails unless the outbox delivered the current counsel note through `send_counsel_note`, an effect on the `counsel_mail` system that needs a person's approval of the exact note version and recipient.

```sh
aksha example stillroom inputs
export AKSHA_SYSTEMS=counsel_mail=mailbox:var/mock-counsel   # the mock counsel mailbox
aksha run --agent notes_triage --input inputs "Triage the invention notes for counsel."
aksha answer I-0001 C3
aksha approve A-0001 --signature v1:...
```

The real output of those commands is [examples/agent-controller-conversation.md](../../examples/agent-controller-conversation.md). The run appears in the web app's thread like any other: the thread reads the same session events, and its steps group under the actor `main`. The tests are [`tests/integration/test_notes_triage_agent.py`](../../tests/integration/test_notes_triage_agent.py) (the conversation through the CLI, an edit and the delivery re-check through the controller's view, the refused `Finalize` and instance steer, and the stop gate failing a priority the answer does not name or a handoff with no delivery) and [`tests/integration/test_agent_controller.py`](../../tests/integration/test_agent_controller.py) (the kernel's guarantees on the agent toy).

## Research in agent style

[`research_agent`](../../src/aksha/agents/research_agent/agent.py) does the workflow Research agent's job under the agent controller. It declares the same kinds, relations, tools, sources and model aliases, and five milestones over the workflow agent's checks: `scope` (its person point, the scope question), `competitors`, `profiles` (one per company key the competitors list), `needs`, and `report`, the finalizer. The shipped `research` folder is not edited (T12): the agent-style folder imports its modules, and the loader hashes that folder into `research_agent`'s definition, so an edit to the workflow agent's code is a new definition of both. Three things are its own:

1. `checks.discover_done` (T8): an empty comparison accounts for every record `main` read except those a reading step classified as a kind that does not sell, because `main` also reads the notes it scopes from and the review exports it counts. A record read without a recorded kind decision still counts (fail closed).
2. `read_artifact`, a read tool of its own: a workflow Task is shown the artifacts it declares it reads, and `main` declares none, so the report reads the profiles and the competitors before it cites them. The runtime's general artifact tools are stage 6.
3. Its context policy turns masking and summaries off: one conversation holds the whole job. The pinned milestone checklist is built and survives masking, but rolling summaries, the rest of what carries an agent log past masking, are stage 8.

Its outputs for the example request are the workflow agent's, span IDs aside, and the Research eval set passes under it case for case ([`tests/integration/test_research_agent.py`](../../tests/integration/test_research_agent.py)). Not built for it yet: invalidation and rebuild after an input changes (the workflow Research rebuilds; this definition runs with invalidation off), child logs for the per-company work, and `on_item_blocked="partial"` (a company with no profile fails the stop gate instead of leaving an explicit unknown).

## Patent in agent style

[`patent_agent`](../../src/aksha/agents/patent_agent/agent.py) does the workflow Patent agent's job under the agent controller. It declares the same kinds, reads, sources, model aliases and tools (the shared input, web, plan and form tools, `commit_round` and `send_packet`, with the same approval rule and outbox key), and eleven milestones over the workflow agent's checks: `portfolio`; `extraction`, one per candidate, whose person point is the missing-detail question; `prior_art`, `comparison` and `recommendation`, one per candidate that gets deep work; `audit`; `table`; `selection`, whose person point is the workflow select Task's choice, options built by code and saved by the runtime; and `forms`, `packet` and `handoff`, one per selected candidate. The shipped `patent` folder is not edited (T12); the loader hashes it into `patent_agent`'s definition. What is its own:

1. Two named person points, which the agent controller now supports (T10): `ask` takes a `point` naming the milestone, the registry's schema refuses any other, and `interrupt.raised` records it. `main`'s `Task.interrupt` is the point whose choice the runtime saves, so the answer save and `chosen_by_person` read it as before, and `chosen_by_person` compares the choice's writer with the milestone that owns the kind (`MilestoneView.owner`). Because `main` takes every turn from the first, a choice whose options are still empty is recorded empty only once `main` asked there and was told there was nothing to choose.
2. The deep tier's key filter: `prior_art`, `comparison` and `recommendation` run `for_each` over the candidates with the workflow deep tier's `unless` (`portfolio.not_deep`), which the stop gate now applies as the scheduler does. With at most eight candidates every one gets deep work. Above eight, `main` reads the board with `read_board` (the kit's board over saved artifacts: the two columns that read the Task tree become whether the extraction and the recommendation are saved, and the spend per candidate is left out) and decides with `commit_round`, whose caps, audit sample and seed are the workflow agent's.
3. `checks.audit_sample_covered`, the `audit` milestone: the portfolio kit's goal (every candidate decided, the audit's misses re-opened), and the audit sample's prior art and comparison saved, which the workflow scheduler gave the sample.
4. `read_artifact`, a read tool of its own, as in `research_agent`, which also reads the research outputs the recommendation cites by exact version.

Its outputs for the example request equal the workflow agent's, span IDs and namespace aside, and the Patent eval set passes under it case for case ([`tests/integration/test_patent_agent.py`](../../tests/integration/test_patent_agent.py)). On the twenty-candidate portfolio world the audit catches the planted wrong drop, the tiers save turns and the goal holds, but `portfolio.board_only` fails, and the test pins that: the turns that read the board and commit a round are `main`'s, offered every tool and holding every document it read, so a supervisor that reads only the board needs a child log of its own (stage 9). Not built for it yet: invalidation and rebuild after an input changes (the workflow Patent rebuilds and puts an approved packet that moved back to the person; this definition runs with invalidation off), and child logs for the per-candidate work and the supervisor. Its order is enforced (D18): a form filled before the person's selection is saved is refused `requires_unmet`, and a form, packet or handoff for a candidate the person did not select is refused `not_selected` ([`tests/integration/test_patent_agent.py`](../../tests/integration/test_patent_agent.py) checks both on the conversation's own log).

Two agents in one session may now declare an approval tool of the same name, as `patent` and `patent_agent` both declare `send_packet`: the outbox's delivery re-check takes the tools and the definition hash of the agent whose run the entry belongs to, not the last agent that declared the name.
