# ADR-P05: Invalidation in an incremental build (a change invalidates exactly the work whose lineage reaches it, early cutoff stops the cascade where rebuilt content is equal, machines rebuild silently and people review a diff)

*Intermediate design as of 26 Nov 2026. Status: Accepted in part. This is a design record, not a description of shipped code. The Research agent and the Patent agent named below are example agents for Stillroom, a fictional hardware venture; the coding agent is a contrast case used only to test the design, and it is not built. "First milestone" means the 27 Nov 2026 cut of the build. Decision numbers refer to the [decisions log](../04-decisions-log.md); PR-NN and PNN IDs name primitives and P-1 to P-4 name design patterns, all listed in the [catalogue](../03-primitives.md); "v2" is the previous, unpublished design revision.*

## Status

Accepted in part, 25 Nov 2026, by the maintainer. Decision 5 in the decisions log settles D1 (a stale machine-only artifact regenerates silently; a stale human-reviewed artifact gets a new version beside the old one with the changed inputs and a redline, and only the person's accept creates the new approval), and decision 6 settles D2 (invalidation, there called staleness, is a service of the runtime's artifact base for every agent). Decisions D3 to D12 are not in the log and stay Proposed. Pattern P-2 (staleness is a projection, never a stored mark) and P-4 (humans see diffs, machines regenerate) are applied. Primitive PR-05 in the primitives catalogue; carries forward v2 ADR-017 under the build-system names. Event names follow ADR-P01's proposed rename. Amended 25 Nov 2026 after the three-agent stress test: S1 to S7 below are new and Proposed. Amended 26 Nov 2026 by decision 38, which makes invalidation opt-in per agent: amendment M1 below, Proposed. Amended 27 Nov 2026 by the correction loop's amendment C1 below, Proposed. Amended 1 Dec 2026 by amendment B3 below (the review card's cap), Proposed, with [decision 44](../04-decisions-log.md) drafted for the maintainer. Amended 3 Dec 2026 by amendment I1 below (the read-only change-impact projection), Proposed.

## Terms

The product requirements' required demo is invalidation: a closer prior-art reference and a newly revealed external contributor must reopen the affected comparisons, forms, recommendations and approvals, and leave unrelated research alone. A general harness needs the same for any agent whose sources change under it. Build systems solved this shape decades ago, so this ADR uses their names:

- An **incremental build** recomputes only the outputs whose inputs changed. **Invalidation** is the step that decides which outputs those are.
- A version is **invalidated** (v2: stale) when one of its direct inputs really changed: a source record has a new version, a recorded query re-executed with a different result set, an input artifact was rebuilt with a different canonical hash, or a user statement it read was superseded.
- A version is **transitively invalidated**, written **dirty** below (v2: possibly stale), when it is reachable from an invalidated version through lineage while the versions between them have not yet been rebuilt.
- **Early cutoff** (v2: confirmed current) is the rule that stops the cascade: when a rebuilt input's canonical hash equals the old one, everything downstream of it stays current. The name comes from build systems; Mokhov, Mitchell and Peyton Jones use it in "Build Systems à la Carte" (ICFP 2018).
- A **rebuild run** (v2: recheck run) is a run the runtime opens itself, cause `rebuild`, to regenerate one agent's invalidated work for one owner after the run that wrote it has ended. It records the runs it rebuilds for (`for_runs`), which decides whose readers its versions may move (S1).
- A **diff review** (v2: review card) is the interrupt a person answers for an invalidated human-reviewed version: it shows the **pending revision** (v2: proposed version) beside the old one, the inputs that changed, the lineage chain back to the change, and a field-level **redline** (tracked changes).
- A **human-reviewed** version is one with a person's choice, acceptance or approval on it; every other version is **machine-only**.

## Context: what breaks without it

| Without this primitive | What a user or a test sees | Requirement |
|---|---|---|
| Rebuild everything on any change | All four candidates and every Research artifact regenerate; unaffected work is lost or churned; every approval is re-asked | a stated requirement |
| Rebuild nothing | The packet goes out with the old prior-art comparison and no contributor question for counsel | a stated requirement |
| Stored stale marks written by a source check | A crash between the check and the marks leaves the two disagreeing | a stated requirement |
| No early cutoff | A source edit that changes nothing a comparison quoted still invalidates the comparison, the packet and its approval, and opens a diff review with an empty redline | a stated requirement |
| Silent regeneration of reviewed work | A person's selection or approval changes under them without their knowledge | a stated requirement |
| No explanation | The person cannot see why C1 reopened and C2 did not | a stated requirement |

The three agents press on it differently. The Research Agent's sources (pages, reviews) change, and only the findings that quoted them should move. The Patent Agent is the product requirements' demo: a change to C1's prior art and contributors must reach C1's comparison, recommendation, selection, forms and packet, revoke one approval, and leave C2 to C4 untouched. The contrast coding agent is the case every build system was written for: an edit to one file should re-run the tests that depend on it, and a comment-only edit should re-run nothing.

## Decision

Accepted by the maintainer:

1. D1 (decision 5). A machine-only invalidated version is rebuilt by re-entering its writer, with no prompt to anyone. A human-reviewed invalidated version keeps its lifecycle; its writer writes a pending revision beside it, and a diff review opens. Only the person's acceptance makes the revision current. Acceptance records `review.accepted` and, where invalidation revoked an approval, requests a fresh approval for the new version's exact action; it never grants one, which only the person's separate approve does. Rejection leaves the old version invalidated and nothing sendable.
2. D2 (decision 6). Invalidation is a service of the artifact store (ADR-P04); no agent writes invalidation code.

Proposed (not in the log):

3. D3, a projection, never stored. The stored facts are `source.changed` (v2: `world.changed`), `query.reexecuted` (v2: `query.rechecked`), the artifact saves and `approval.revoked`. The invalidation view is a reducer over them. Because each version reads only versions saved before it, sequence order is already a topological order of the lineage graph, so one pass in save order computes every version's state.
4. D4, four states per version: `current`, `invalidated`, `dirty`, `current_by_cutoff`. Each read gets one of `same`, `equivalent` (a later version with equal canonical hash), `moved`, `unsettled` (an input that is itself invalidated or dirty and not yet rebuilt) or `gone`. A version is invalidated if any read moved or is gone, else dirty if any is unsettled, else current by cutoff if any is equivalent, else current.
5. D5, early cutoff for machine-only versions only. A human-reviewed invalidated version always gets a diff review, even when its pending revision's content is equal, because the person decided on evidence that changed; the review leads with the changed inputs (v2 AE-6).
6. D6, source changes are per-owner facts. `apply_source_change(owner, change_set)` is a command, so it lands only between commands, never mid-turn. It moves that owner's source version and writes `source.changed`. Recorded queries are re-executed only for an owner whose source version moved, each writing `query.reexecuted{changed}`; an ordinary restart re-executes nothing. Query accounting (every hit of a recorded query an instance relied on is accounted for in an artifact keyed by that instance) is what lets a changed query reach the right artifacts (v2 SR-4 lean A).
7. D7, a rebuild plan recomputed after every commit. Take every latest version that is invalidated; skip one with an open diff review or a withdrawn writer; choose the mode (`regenerate` for machine-only, `copy_choice` for a version whose reviewed property came from a person's choice, `propose` for other human-reviewed versions); hold a writer while any of its other reads is invalidated, dirty or under an open diff review; order oldest first. Dirty versions are never re-entered; they settle when their inputs do.
8. D8, rebuild runs. When the invalidation view changes for an owner and an affected agent has no open run, the runtime opens one rebuild run for that agent and owner, dedup key `rebuild:{owner}/{agent}/{source_version}`, in dependency order across agents (a Research rebuild before a Patent rebuild that read it). An open run regenerates its own work in place instead. A rebuild run is never opened while that agent and owner have a durable stop request (PR-18) and obeys the hold invariant `inv.no_auto_start_while_held` (D13-4, PR-16).
9. D9, effects blocked and approvals revoked. No selection save, form write, packet save, approval request or handoff runs on a version that is invalidated or dirty. An approval is revoked only when its target is confirmed invalidated (its input came back different), in the same transaction that confirmed it, so a change that comes out equal revokes nothing. `approval.revoked` is one of two stored interpretations in the design, kept because it withdraws a person's authorisation at a moment the approval request must show.
10. D10, a rebuilt instance starts a fresh context holding its old version, the reads that changed, its current reads and the answered statements for its key, so it does not ask the person again what they already said (v2 LA-6 lean A).
11. D11, diff reviews in dependency order. When a reviewed version reads or takes its keys from another reviewed version, the downstream review opens only after the upstream one is accepted; receiver effects never run in silent regeneration while a reviewed upstream review is open.
12. D12, every change is explained. Each invalidated version carries its direct causes and one shortest lineage chain (`via`) back to the source change. After a change the interfaces show five lists: what was invalidated, what was rebuilt, what stayed current by cutoff, what waits on a person, and what is blocked.

```mermaid
flowchart TD
  SC["source.changed for one owner"] --> QE["Re-execute this owner's recorded queries:<br/>query.reexecuted, same or changed"]
  QE --> INV["Projection: invalidated set (direct inputs moved)"]
  INV --> DIRTY["Projection: dirty set over lineage"]
  DIRTY --> BLK["Effects refused on invalidated or dirty targets"]
  DIRTY --> PLAN["Rebuild plan: oldest invalidated first,<br/>writers held behind open reviews"]
  PLAN --> RE["Re-enter the writer, in the open run<br/>or a rebuild run"]
  RE --> EQ{"Rebuilt canonical hash equal?"}
  EQ -->|"yes"| CUT["Early cutoff: readers current_by_cutoff"]
  EQ -->|"no"| NEW["New version: its readers invalidated"]
  NEW --> HR{"Reader human-reviewed?"}
  HR -->|"no"| PLAN
  HR -->|"yes"| DR["approval.revoked if it carried one;<br/>pending revision; diff review interrupt"]
```

Caption: The only stored facts are the source change, the query re-executions, the saves and the revocations; every set on this diagram is a projection over them, recomputed after each commit.

Worked example, the product requirements' demo (S6), with the numbers from v2 05b section 9.7:

| After | Invalidated | Dirty (latest) | Rebuilt next |
|---|---|---|---|
| Restart; the source check finds C1's prior-art query and contributor query changed | `prior_art/C1@v1`, `extraction/C1@v1` | 7 versions: C1's comparison, recommendation, the table, the selection, C1's disclosure, worksheet and packet | `extract[C1]`, then `prior_art[C1]` |
| Both rebuilt with different content | `comparison/C1@v1`, `disclosure/C1@v1`, `worksheet/C1@v1` | recommendation, table, selection, packet | `compare[C1]` |
| Comparison, recommendation and table rebuilt | `selection@v1` (human-reviewed by a choice) | `packet/C1@v1` | `select` in `copy_choice` mode; `prepare[C1]` held behind the selection review |
| The person accepts the selection review; forms rebuilt with different content | `packet/C1@v1`; its approval revoked in that transaction | none | `packet[C1]` in `propose` mode: one diff review, then one fresh approval request |

Every C2, C3 and C4 version and every Research version stays current throughout, because none of their reads moved. Zero sends happen.

Takeaway: invalidation is one deterministic pass in save order, and rebuilding is that pass asked "what is invalidated and has nobody waiting on a person".

### Amendments from the stress test (25 Nov 2026, Proposed)

1. S1, a version from an unrelated run of the same agent is a sibling. A founder's UK research request writes `research.competitor/COMP-02@v2` into the slot an earlier EU matrix read at `@v1`; under D4 that read is `moved` and the EU matrix rebuilds from UK data with no source change. A newer version now moves a same-agent reader only when it was written by the reader's own run or by a rebuild run opened for the reader's run. A rebuild run records the originating runs whose invalidated work it regenerates, `run.started{cause: rebuild, for_runs}`, and each version it saves carries them, so a later rebuild of the UK work (for the UK run) is still a sibling to the EU reader (corrected 26 Nov 2026: "any run whose cause is `rebuild`" let an unrelated rebuild move the reader again). A version from an unrelated `request` run, or from a rebuild for another run, is a sibling, as D11 of ADR-P04 already says for reads across agents. Agents that want shared slots across requests qualify their keys with a scope ID.
2. S2, one writer of source facts. `record_source_changes` is the only writer of `source.changed` and `query.reexecuted`. The `ApplySourceChange` command (now one change set over several sources, ADR-P19 S1) and recovery's source check (ADR-P02 S2) both call it, once per owner, in one transaction. D6's sentence "an ordinary restart re-executes nothing" is replaced: a restart checks sources and reports what moved.

   ```python
   # aksha/runtime/invalidation.py (proposal)
   def record_source_changes(tx: "Transaction", owner: str,
                             moved: Mapping[str, str],            # source -> new version
                             cause: Literal["command", "recovery", "clock"]) -> tuple[str, ...]: ...
                             # clock: the run-start and day-boundary date write of ADR-P25 D4
   ```

3. S3, a withdrawn writer's versions read as `gone`. When `resolve` merges COMP-06 into COMP-02 after `fetch_extract[COMP-06]` has saved, the withdrawn instance's version stays latest in its slot and a `keys="all"` matrix counts the vendor twice. v2 handled this (05b line 348); this ADR's four read states dropped it. A version whose writer instance is `withdrawn` now reads as `gone` to every reader, and `keys="all"` reads skip withdrawn keys.
4. S4, a rejected review blocks its writer. Rejecting a choice-backed review left the plan free to re-enter `select` in `copy_choice` mode and raise the same review again. v2 05b section 10.5 item 5 is carried forward: The writer becomes `blocked` with `review_rejected`, the rebuild plan skips it, and the rejection raises a fresh `choice` interrupt on the writer instance in the same transaction, so the person can choose again.
5. S5, a `rebase` rebuild mode. All three modes re-enter the writer, so an upstream pull under a coding agent throws away hours of edits. A kind may declare a pure three-way merge; a clean merge saves a new version that reads the new base, and a conflict raises a `review` interrupt carrying the conflicting entries.

   ```python
   MergeResult = Union["Merged", "Conflict"]
   Merge = Callable[[Mapping[str, Any], Mapping[str, Any], Mapping[str, Any]], MergeResult]
   #               (old base,           new base,            derived version)
   # ArtifactKind.rebuild: Literal["regenerate", "propose", "copy_choice", "rebase"]; "rebase" needs merge
   ```

6. S6, recorded queries hash identities, not raw hits. A re-executed search returning the same five vendors in a new order invalidated every finding. `ToolSpec.result_key` (ADR-P10 S2), a JSON pointer to a hit's stable identity, makes the result-set hash cover the set of identities.
7. S7, freshness lifetimes come from timers. Data that goes out of date with time, such as a pricing page older than 30 days, needs `max_age_s` on a versioned source or artifact kind and a durable timer that records `source.expired`. Both belong to ADR-P25 and are not first-milestone work.

### Amendments from the build (26 Nov 2026, Proposed)

1. B1, a recorded read names no source, so a change set checks a record against every source that serves its collection. `record_source_changes` asks each `VersionedSource` about every record the owner read in that source's collections. Two agents that read one folder through two readers under one owner (the demo: the research agent's folder reader names `priorities/business-priorities.md`, the patent agent's world names `notes/C1-self-calibration.md#note`) collide on the shared `priorities` collection: the patent world does not know the research agent's record ID, answers None, and the research agent's read is recorded `gone`: a rebuild run opens for its `scope`, every save is refused `stale_source`, and the run cannot settle (`evaluation_loop`). The demo composes one versioned source per folder (`aksha.app.SharedFolder`) that answers each ID through the reader that names it that way. The general fix, recording the source on `read.recorded` and checking a read only against its own source, changes an event payload and is left open.
2. B2, re-entry mode (decision 36). D10 stands as the default: a re-entered writer starts a fresh context with the rebuild summary. A run may set `reentry: "resume"` on its `run.started`; a rebuild run records the setting it opens with (the opener's, or `resume` inherited only when every run in `for_runs` chose it). With `resume`, each re-entry records the mode `choose_reentry` picks on its `task.entered` (ADR-P08, amendment B3), and a resumed writer continues its own recorded session. An in-place re-entry in an open run follows the same choice; under the default it now starts fresh too, where before it kept its earlier turns.
3. B3, the review card ranks its changes, matches list items by key and states its true total (1 Dec 2026, Proposed; draft [decision 44](../04-decisions-log.md)). D1's redline is capped at 40 hunks (AE-8), and the cap kept the first 40 in pointer order. In a fake-model rebuild of the patent demo (`tests/fixtures/redline/packet-c1-rebuild.json`) the packet's review showed 40 of 57 changes, and the 17 it hid included the changed next action and the outside contributor's new date: 23 hunks were version bumps of the refs the packet reads (`patent.form/C1~...@v1` to `@v2`), and the prior-art grid, compared by position, gave 22 hunks for five added cells. Three changes. (a) A *ref bump*, a hunk whose old and new values are refs to the same slot that differ only in version, ranks after every other change (`redline.is_ref_bump`). When every hunk fits, all are shown, changes of meaning first; when they do not, the ref bumps are left out and counted, and the changes of meaning are shown up to the cap (`redline.review_redline`, which returns a `Redline`). (b) `ArtifactKind.list_keys` (ADR-P04 D5) is read as a pattern and may name several fields: at a list index, `*` or any index in a declared pointer stands for every index (`/sections/*/cells`), while an object key, digits or not, names only that key (`/by_year/2024`, as before); a value `element,family` keys an item on both fields, its pointer part the values as a JSON array (`/sections/3/cells/["F1","SYN-PRI-2023-0215"]`), so values holding a comma never collide; a one-field key's part is its value, as before. A list whose items do not all carry the key, or repeat one, is still compared by position. The canonical form sorts the same lists by the same key, so an item that only moved is equal there too; a one-field key sorts exactly as before. The patent agent declares keys for its lists of records: the packet's and the comparison's cells (`element,family`), the table's rows (`candidate`), prior art's publications (`id`) and families (`family`), and the extraction's elements (`id`) and disclosures (`disclosure_id`). With them the demo's packet change is 39 hunks, 16 of meaning and 23 ref bumps, and fits. (c) The `interrupt.raised{kind: review}` payload carries `hunks_total` (every hunk), `truncated` and `ref_bumps` (the bumps left out); the card's hash covers the two counts when the card leaves hunks out, so a card that fits hashes as before; `GET /reviews` returns them as `changes_total`, `truncated` and `ref_bumps`; and the web's review card says "Showing N of M changes" with an "Open full diff" link that reads `GET /artifacts/{ref}/diff` (uncapped, ranked the same way, lists by position). Reviews raised before this carry no total and read as complete. No extension API name is added or changed (`list_keys` keeps its `Mapping[str, str]` signature, so `API_VERSION` stays 3.4), but the meaning of a declared value widens. The cost: a kind that now declares keys has a different canonical form, so in a store saved before this change the first regeneration of such a version compares unequal to it once (no early cutoff, D5), even when its content is the same; and the shipped patent folder is edited before ADR-P32's switch (its T12 default; the ADR-P32 owner accepted it, and T12 records it), which moves the patent definition hash, and the agent-style `patent_agent`'s too, since its hash covers the patent package it imports. A hash change has three effects in a store with earlier patent work: a patent run still open there ends `definition_changed` at recovery (ADR-P20 D7); a new run does not reuse artifacts from runs under the old hash (cross-run reuse needs an equal hash, `tasks/reuse.py`); and an approval binds the definition hash into the action it signs (`loop/calls.py`, ADR-P17 D5), so an approval under the old hash does not carry over and a held packet is approved again.

### Amendments from the general agents (26 Nov 2026, Proposed)

1. G1, uploads are a source change. A person's own files are each owner's *input workspace* (`InputWorkspace` port, `adapters/sources/workspace.py`): one versioned source, `inputs`, with one collection, `input`, whose records are the uploaded files at their relative paths (`input/<path>`), versioned by the `sha256` of their bytes. The `UploadInputs` named command writes the files and records what moved with the same `record_source_changes` as any change set, so uploading a file again with other bytes moves exactly that record and reopens only the work built on it; the same bytes move nothing. The session opens the rebuild runs a recorded change calls for once no open run of the owner can move (`Session(rebuilds=True)`), and the server's runtime thread gives the commanded owner a pass, so an upload reaches its work without another command.
2. G2, record parts. A tool that reads some rows of a table records a *part*, `<record>#where:<column>=<value>`, versioned by exactly those rows (`runtime/grounding/parts.py`, `where_part` and `part_version` in the extension API 2.5). Any folder-backed source answers a part's version with the same function, so a change to another candidate's rows moves nothing this one built on. This replaces the patent world's private view versions (amendment B1's `SharedFolder`): the demo now composes one plain `FolderSource`, and its expected reopening (C1's chain only) holds unchanged. A renamed field inside a row read still moves that row, where a view that left the field out did not: the price of reading files any source can version.
3. G3, recorded queries re-execute through the tool that recorded them. A query ID is `<agent>.<tool>?<canonical JSON arguments>`; `aksha.app.ToolQueryRunner` calls that tool's body again over the owner's current inputs and answers the version it records. Listings are recorded queries too (`research.list_inputs`, `patent.list_inputs`, and the patent agent's searches over its publications, `patent.search_inputs` with `kinds: ["prior_art_publication"]`), so a file added later re-executes them and reopens only the work whose listing it changes: a new publication changes no research listing (it is no seller page and no review export) and only C1's searches.
4. G4, a rebuild run records its agent's declared budget (`run.started{budget}`, the same fields a request run records), so it is metered like the agent's request runs, not by the runtime's default; before, a rebuild that re-entered most of an agent's Tasks ran out of the default 40 tool calls.
5. G5, recovery checks the inputs. An upload writes its files, then records what moved, so a process that stops between the two leaves bytes on disk the log has not seen. `Session.check_inputs` runs recovery's source check (S2, `check_sources`, cause `recovery`) over the owner's input workspace during recovery and `aksha resume`, and before an owner's first command in a process (which covers server mode, where an owner with no open run is not recovered at startup). Record parts (G2) take a CSV row as one logical row, so a quoted line break's continuation lines are part of the row's version.
6. Open: a change to a page the research `discover` step read gives a new `competitors` version (its citation spans are new), and every company's `evidence` instance reads that one artifact, so all of them re-enter, each saving an equal profile. Reading a keyed slice of a non-keyed artifact would narrow it; no such read exists yet.

### Amendment M1: invalidation is opt-in per agent (decision 38, 26 Nov 2026, Proposed)

Decision 38 amends decision 6 and D2: invalidation stays a service of the runtime, but an agent gets it only as far as its definition asks. `Agent.invalidation` (ADR-P20, amendment M1) is one of four modes, each including the one before it:

| Mode | What the runtime does for the agent's runs |
|---|---|
| `off` (the default) | Nothing. Its versions never read as stale, so they are never in the rebuild plan, never refuse an effect (D9), never open a diff review and never revoke an approval; its old tool results are never masked as stale; its reads schedule no freshness recheck (ADR-P25 D3); no rebuild run opens for it. |
| `edit_guard` | `off`, plus the edit-time check: a tool that declares `ToolSpec.edits` is refused `stale_edit` when its target record changed since the instance last read it, and `unread_overwrite` when it replaces a whole existing record the instance never read. The refusal carries the current version and text, so the model reads again once instead of resending stale text. Creating a record is free; a partial edit of a record never read is let through, because an edit quotes the text it changes and fails on its own when that text is gone. |
| `notify` | `edit_guard`, plus stale masking of old tool results and the change notice at the next turn boundary (D4 with ADR-P08 and decision 32). Its versions still never read as stale, so nothing rebuilds and no review or revocation follows. |
| `rebuild` | Everything in this ADR: the invalidation graph, rebuild runs, early cutoff, diff reviews and fresh approvals. The research and patent agents declare it. |

1. M1a, the mode is a fact. `run.started{invalidation}` records the mode the run's definition declared, and every reader derives the same answer from the log after a restart: the view (`invalidation/view.py`, rule 6), the masking plan (`context/masking.py`), the loop's recheck timers and edit check (`loop/calls.py`). Every writer of `run.started` records it: a definition's start fields, a run the router opens (`router.facts.run_opened`), a timer's run and the demo. A rebuild run records `rebuild`. A `run.started` without the field was written before decision 38, when every run had the full cascade, so it reads as `rebuild`; logs and tests written before the setting keep their meaning.
2. M1b, what `off` means for recorded reads. A tool's reads are still recorded on `read.recorded` and on saved versions: they are lineage and provenance (ADR-P04, ADR-P13), which an agent cannot opt out of. Invalidation simply never evaluates them for a run that did not opt in.
3. M1c, the edit-time check (`invalidation/guard.py`). It runs inside the tool's durable step, before the body, so a resumed step returns the recorded answer and never checks again. The version last read is the instance's last `read.recorded` of that record ID; a body that writes returns the version it wrote in `Ok.reads`, so consecutive edits by the same instance pass. A recorded read names no source, only the record ID; the ID names one record of the owner because one source serves each collection, and the loader refuses two differently named sources that declare the same collection (`collection_served_twice`), so a read of the ID through any tool is a read of the edited source. With no record reader, or a reader that does not serve the edit's source (`RecordReader.serves`, a source with no folder or a misspelled name), the edit is refused `edit_unchecked` (fail closed): a record absent from an unserved source is not a new record. Nothing is rebased onto the new text: a refused edit changes nothing, at the cost of one more read round trip per conflict. Known limit: reads are recorded once per version, so after reading v1, then v2, then the record going back to v1, the edit is refused until the instance reads again.
4. M1d, instruction files. The agent's instruction file and Task briefs are read when the definition loads and hashed into it (ADR-P20 D7) for every agent, whatever the mode: a run started after a change gets the new text, and a run recovered after a change ends `definition_changed` rather than resume on the old text. The mode governs only what the runtime does on its own about the agent's tool reads and artifacts.
5. M1e, scope of the coding stress test. The stress test's coding agent and the S5 `rebase` mode apply only to a coding agent that opts into `rebuild`. A coding agent is expected to declare `edit_guard`: no watcher, no masking, no notices and no rebuild, with the check at edit time that keeps a whole-file write from silently reverting someone else's change. The evidence for the split is a study of how coding harnesses treat a file that changed after it was read: none invalidates proactively, all check only at edit time, and the data-loss reports come from whole-file writes left unchecked and from refusals that did not show the current text. The study says nothing about agents whose sources are web pages, records or prior art, so `rebuild` for the research and patent agents rests on this ADR's own requirements.
6. Open: `notify` is built as masking plus notices on the turn after a change is recorded; a lazy per-step check of recorded paths, without a recorded source change, is not built.
7. Open: within one process, a run keeps the instruction text it started with. Re-reading instruction files before each step and appending a superseding notice when they changed is not built; whether decision 38's "refreshed" asks for that is for the maintainer.

### Amendment M2: invalidation keyed on citations (27 Nov 2026, Proposed)

Read lineage over-approximates. A saved version depends on everything its step read, so a change to any record it read reopens it; early cutoff then stops the cascade, but the rebuild is paid first. A page whose footer changed reopens every finding that read the page, though none rests on the footer. M2 keys a version on what its claims rest on instead, for agents that ask for it. It follows the dynamic-dependency formulation of build systems (Mokhov, Mitchell and Peyton Jones, "Build Systems à la Carte", ICFP 2018): a task's dependencies are the inputs it actually used, discovered as it ran, and early cutoff compares what it used, not everything it could see. Here the evidence a version used is what P13 already records: the spans it cites.

1. M2a, the setting. `Agent.invalidation_keys` (ADR-P20, API 2.12) is `reads`, the default and the behaviour before M2, or `citations`. It is recorded on `run.started{invalidation_keys}` like the mode (M1a); a run that records none reads as `reads`, and a rebuild run records `citations` only when every run it rebuilds for did (`keying.inherited_keys`). The research and patent agents declare `citations`. Keying changes which reads count for an agent in `rebuild` mode (the view) and which notices an agent in `notify` mode gets (M2e); `off` and `edit_guard` are untouched.
2. M2b, strong dependencies (`invalidation/keying.py`, rule 7 of `invalidation/view.py`). A citation-keyed version's moved record or query read reopens it only when it is one of these:
   1. a cited span (`citation.bound{form: span}`) on that record whose text is no longer in the record's new version. The one writer of source facts compares every span minted over a moved record with the record's new text, whitespace runs collapsed as the verifier compares quotes, and records each `kept`, `changed` or `gone` in one `excerpts.rechecked` fact in the source change's transaction (U8). Only a source that can hand back a record's text (`ports.RecordTexts`; `FolderSource` can) is compared. A cited span with no recheck since its record last moved is taken as changed, failing closed.
   2. the scope of a scoped claim (ADR-P13 M1): a scoped search whose hit set changed, so a new matching source reopens an absence claim, or a scoped record that moved at all; and the `checked` records of an explicit unknown, which is an absence claim the runtime already knew.
   3. a definition read (M2d).
3. M2c, weak dependencies. Every other record or query read that moved is `weak` (a new `ReadState`): it does not invalidate. The version stays `current` and is listed in `ChangeSummary.noticed`. In the same transaction the change records one `evidence.noticed{strength: weak, recheck: low}` per such latest version, a "new evidence may exist" notice naming the reads; `keying.recheck_items` lists the ones whose slot has seen no save since, as low-priority recheck items. Artifact, statement and time reads are never weak: they are the agent's own lineage, a person's answers and the clock. Expiry (ADR-P25 D3) is never weak either.
4. M2d, definitions as dependencies. A fast-class call made under its alias's declared definition (an extraction alias's `fields`, a classification alias's `questions`) records a read of `definitions/<agent>/<alias>` at `models.definitions.alias_definition`, beside the tool's own reads (`ToolModelCalls.reads`). `invalidation/definitions.py`'s `DefinitionSource` answers each such record's current version from the loaded agents, and the session passes it with its other sources (`apply_source_change`, and recovery's `check_inputs`), so a changed schema is recorded like any moved record and reopens exactly the values extracted under the old one, though no source byte moved. It covers only the agents this process loaded (`ports.PartialSource`): a recorded read of another agent's definition is skipped by `record_source_changes`, never taken as gone, so a process that loads a subset of the agents reopens nothing of the others. A definition read is always strong. The research and patent agents now declare their `doc_kind` question (the document kinds and their meanings, ADR-P07 G3), so a changed kind definition reopens what was decided under it. A call that passes its own fields or questions has its definition in the tool's code, which the definition hash covers (ADR-P20 D7). It records a read of `definitions/<agent>/~code` at that hash, which `DefinitionSource` answers from each loaded agent's definition hash, so a changed definition reopens what the tool's own schema produced. That read is coarse and fails closed: any change the definition hash sees reopens those values. A loop run with no definition hash records no such read.
5. M2e, `notify` agents. Their versions never read as stale (M1), so a notice is all they get: `evidence.noticed{strength: strong, recheck: high}` when a strong read moved, `weak` otherwise (`invalidation/notices.py`).
6. M2f, a version that names no evidence. A citation-keyed version that cites no span and states no scoped claim gives the runtime nothing to key on, so every read of it stays strong. Citation keying narrows read keying where the version names its evidence and never widens what it can miss. Today the patent agent's per-candidate chain cites nothing in the P13 sense (its `{file, quote}` evidence is held to minted passages by a completion check, ADR-P13 G2), so it stays read-keyed; its portfolio states two coverage claims scoped to its listings, so a change elsewhere in an input it classified is noticed, not rebuilt. The research agent's counts state theirs: each need's count is a coverage claim over the review exports read in full, and each search's hits a coverage claim over the search.
7. M2g, the demo. `make demo` adds one edit outside the answer key: one customer review no output cites. The research needs count every review in the export, so their coverage claims are scoped to it and they reopen (`scoped record`), with the matrix, findings and tests that read them (the rebuilt counts cite new spans, so early cutoff does not stop them). The patent portfolio read the export only to classify it: it is noticed with a recheck item and not rebuilt. Keyed on every read, the same change set reopens 27 of the two agents' outputs; keyed on citations, 14. The printed summary lists each strong reopening with why (`scoped record` for the needs, `cites nothing, so read-keyed` for C1's extraction and prior-art record) and the weak ones.
8. Open: a span's offsets still point into the version it was minted over; a `kept` span is cited and shown at the old offsets until display re-anchoring is built (ADR-P13, planned).
9. Open: content offloaded to the blob store (decision 25) is read without the blob store by the source-change command, so a scoped claim inside offloaded content is not seen there; such a version's evidence then reads as its citations alone.

### Amendment C1: the correction loop (27 Nov 2026, Proposed)

A wrong value used to have two ways out: a person edited the file and uploaded it again (G1), or a rebuild regenerated over it. Neither recorded who said it was wrong, why, or who agreed. C1 makes a correction a typed proposal that goes through its domain owner before anything moves (`runtime/corrections/`).

1. C1a, the proposal. `ProposeCorrection` (ADR-P19, a new named command; `aksha correct TARGET`) names one target: a source **record** (`input/exports/farmer-reviews.csv`, corrected whole, with its full new text), or an **artifact value** (`research.profile/c02@v1#/name`, the whole content or one RFC 6901 JSON pointer into it). The session resolves the target against the live sources and artifacts before it records anything. It fixes the version the proposer saw, what the target holds now (an equal value is refused `correction_unchanged`), the route an approval will take, and the domain owner's role. `correction.proposed` records the target and its version, the value and its hash, at least one piece of evidence (`evidence_required`; `--cite` adds one that points at a record or artifact), who proposed it (`by`: a person's role such as `person`, or `agent:<name>`, which must name a loaded agent, else `proposer_unknown`), the route and the approver. It commits with an owner-level `interrupt.raised{kind: correction}` (ADR-P17 C1). A proposal changes nothing else.
2. C1b, the route is fixed at proposal. `upload`: the record is one of the owner's own uploads (G1). `outbox`: the record is in a shared source whose system of record is configured (`AKSHA_CORRECTIONS=<source>=<system>`); one with no system is refused `no_system_of_record` at proposal, not at approval. `artifact`: the value of a loaded kind's slot.
3. C1c, the decision. `DecideCorrection` (`aksha approve K-0001`, `aksha reject K-0001`) is accepted only under the approver's role (`by`; `AKSHA_CORRECTION_APPROVER` names it, per source if wanted; `not_domain_owner` otherwise), only once (`correction_closed`), and only while the target still holds the version the proposer saw (`target_moved`: propose again against what is there now). `correction.decided` and `interrupt.resolved` commit together. A rejection ends there.
4. C1d, applying an approved correction. `artifact`: the decision's own transaction saves the corrected content as the slot's next version, origin `correction` (ADR-P04 C1), checked against the kind's schema (`value_invalid`), and records `correction.applied` with it and the revocations that version confirms (D9). `outbox`: the decision's transaction enqueues the write (`correction.write`, `at_least_once`, keyed by the correction, the record and the value hash; ADR-P03 D1), and the owner's outbox worker delivers it to the system of record (ADR-P29). Once the entry has completed, the one writer of source facts (S2) records what the write moved, under the change set `correction:<id>`, and `correction.applied` commits in that same source-change transaction (U8). `upload`: the approved text is written as the file's next version, and then what moved and `correction.applied` are recorded the same way; the file is written only while it still holds the version the proposer saw, so an upload made between the decision and the write is never overwritten (the correction stays approved and unapplied). Both source routes run on every session pass after a decision, so a process that stops between the decision and the source change finishes it on the next pass or on `aksha resume`. An entry abandoned by the outbox leaves the correction `failed`.
5. C1e, what it reopens. Nothing here is a new invalidation rule: the source change or the new version is an ordinary change, and the view (D4) finds the outputs whose lineage reaches it, early cutoff stops the cascade (D5), machine-only work rebuilds and human-reviewed work gets a diff review (D1). A correction version counts for every reader whatever its run (rule 6), because it replaces the slot for everyone, and it is human-reviewed, so a later change proposes a revision for review instead of regenerating over a person's approved value. For a citation-keyed agent (M2), a corrected record reopens only the outputs whose strong dependencies it moved (a cited span whose text changed, a scoped claim over it); every other reader is noticed, not rebuilt. Under read keying a record part (G2) or a whole-record read decides.
6. C1f, the outcome is a projection. `corrections.view.outcome` joins the facts: the outputs the view holds stale just after the correction applied and not just before it, for each the newer version of its slot that replaced it (or the review it waits on, or `current` when it settled by early cutoff), and the replacement's recorded reads that lead back to the corrected input. Nothing about the outcome is stored: the replacements' own saves, with their reads, are the record (pattern P-2). `aksha corrections [ID]` shows it.
7. Open: an agent proposes a correction through the session API under `agent:<name>`; a tool an agent calls inside its run to propose one is not built. A correction to a converted upload (a PDF's text) writes the text as given, without the ingester.


### Amendment CB1: copy_choice is exercised (28 Nov 2026, Proposed)

With ADR-P04 CB1 a person's choice is saved with origin `choice`, so D7's `copy_choice` mode now happens: when what the choice was made from changes, the writer is re-entered, the runtime saves the earlier choice again with origin `copy_choice` when the options still hold exactly what the person could choose from, and the save raises the diff review (D1); when a chosen code left or a new one appeared, nothing is copied and the person is asked again. In the patent demo the rebuild run now raises two reviews, the selection's and then the packet's; the person confirms the copied selection. S4's fresh choice after a reject lists the writer's declared options (ADR-P17 D2a). S4 amended: once the person answers that fresh choice, the old version no longer counts as rejected, the plan lists its writer again (mode `copy_choice`), a rebuild run is opened for it when no run of the agent is open, and the writer saves from the answer. A rebuild run never walks its tree from the roots (D8), so a candidate newly chosen this way is not prepared until a request run asks for it. Not built: holding readers keyed by the choice (`prepare` in the patent agent) behind the pending review. They read the selection's keys at the entry they read, so they rebuild from their own changed reads meanwhile; nothing is sent before the person approves the new packet.

### Amendment I1: the change-impact read (3 Dec 2026, Proposed)

The demo's change-and-recovery story was told only by the command line: `aksha demo` printed what a change reopened and what it kept, and `aksha corrections K-0001` what a correction replaced. A person in the web app saw "Inputs changed" and nothing behind it. I1 adds three reads that answer the same questions from the log, approved by the maintainer as a feature for the web app. Nothing here is a new rule or a new fact: every answer is a projection (P-2) over facts D3 to D12, M2 and C1 already record, recomputed per request and never stored.

1. I1a, a change. One transaction that moved inputs: a `source.changed` (an upload, a change set, recovery's check, or an approved source correction under the change set `correction:<id>`) with the facts its transaction commits after it (`query.reexecuted`, `excerpts.rechecked`, `evidence.noticed`, `approval.revoked`, `interrupt.voided`, `source.expired`, `correction.applied`), or an artifact correction's saved version through its `correction.applied` and confirmations (`invalidation/impact.py`, `corrections.view.applied_change`).
2. I1b, stale, with why. The latest versions the view (D4) holds stale just after the change and did not just before it: C1f's outcome rule, used for every change. For an invalidated version, each read that moved or is gone names its record (or query, or the artifact version and what it moved to), as `cite` with the span and its old quote when the version cites a span over that record whose recheck found it changed, else `read`. `quote_after` is always null: the changed text is not stored as a span, so there is no new quote to name. Each `cite` or `read` carries M2's reason (`cited span`, `scoped record`, `cites nothing, so read-keyed`). For a dirty version, each unsettled read is `downstream`, naming the upstream version it read and the record or query its chain ends at. Each stale version's status now: `waiting_review` (an open diff review, D1), `rebuilt` (a newer version of its slot, on its line, is latest and not stale), `waiting_approval` (that newer version waits on a requested approval, D9), `blocked` (S4, or held), `settled` (early cutoff, D5, with no new version), `rebuilding` (an open rebuild run's `for_runs` meet its line, S1), else `pending`.
3. I1c, kept, with why. The latest versions before the change that are still latest and not stale after it, each with the first reason that holds: `weak_read_noticed` (M2: the change moved a weak read and noticed it), `no_cite_to_change` (a weak read with no notice), `not_tracked` (decision 38: its agent does not rebuild, and it read what moved), `early_cutoff_equal` (an input rebuilt equal, a search that re-ran with the same hits, or a part of a moved record that did not move), `not_downstream`.
4. I1d, the counts equal the demo's. `rebuilt` (statuses `rebuilt` and `waiting_approval`), `kept`, and `if_keyed_on_every_read` (the same two views with citation keying off, as the demo already computes) are asserted equal to what `aksha demo` prints for its change set (`tests/integration/test_demo.py`): 17 rebuilt, 17 kept, 27 under read keying.
5. I1e, the artifact graph (`invalidation/graph.py`). A session's or a run's versions (the latest of each line; every one on request), reached transitively through their artifact reads, with the version before each (a `revision_of` edge) and the one a `supersedes` relation names; the source records they read, numbered 1, 2, 3 (`invalidation/record_versions.py`: an upload by its document versions, any other record by the changes that gave it other content); and the recorded queries whose hits a re-run changed. Edges run from the thing read to the reader: `cite`, `primary_input`, `read`, `revision_of`, `supersedes`. A node's freshness adds `pending_revision` and `rebuilding` to D4's four.
6. I1f, the wire (`interfaces/http/impact.py`). `GET /graph?session=|run=`, `GET /impact?since_seq=|correction=`, `GET /corrections` and `GET /corrections/{id}`, each owner-scoped, `?as_of_seq=` reading the log up to that seq, and read-only: the correction commands stay on `POST /commands`. `since_seq` opens a correction's change from the seq of its `correction.applied` fact or from its `impact_seq` (the change's first fact: the `source.changed` or the saved version); any other seq opens the first `source.changed` at or after it (`corrections.view.change_at`). Errors take the reads' shape `{"error": {code, message, details}}`, a bad query parameter included (422 `validation`).
7. Open: a change whose transaction is not marked in the log is bounded by its facts' types (I1a); a transaction id on the envelope would make that exact. The impact of an expiry (`source.expired` alone, D3) is not read as a change yet.

## Alternatives considered

| Option | For | Against | Verdict |
|---|---|---|---|
| A. Regenerate everything, or nothing | Nothing to build | Fails a stated requirement and the demo | Rejected |
| B. Stored stale marks plus one "confirm recheck" pause (Aksha v1) | Easy to query | Marks can disagree with facts after a crash; every recheck needs a person | Rejected |
| C. Timestamp comparison | Simple | Clocks and copies lie; an equal rebuild still cascades | Rejected |
| D. Content-hash invalidation with early cutoff (lean for D3 to D5) | Exactly the affected work; equal rebuilds stop the cascade | Needs a canonical form that reduces references consistently (ADR-P04 D5) | Chosen |
| E. Silent regeneration of everything, reviewed work included | Fewest interruptions | A person's selection or approval changes under them | Rejected by decision 5 |
| F. Tracked changes for reviewed documents (D1) | The person sees exactly what moved | A review per reviewed version | Chosen (decision 5) |
| G. Store "confirmed current" as a fact | Cheap reads | Stores an interpretation P-2 forbids and the projection already gives | Rejected (v2 SR-8 lean A) |

## Interface

```python
# aksha/runtime/invalidation.py (proposal; design only)

Freshness = Literal["current", "invalidated", "dirty", "current_by_cutoff"]
ReadState = Literal["same", "equivalent", "moved", "unsettled", "gone"]

class VersionedSource(Protocol):               # implemented by fixture worlds and live adapters, outside the core
    name: str
    def version(self, owner: str) -> str: ...
    def record_version(self, owner: str, record_id: str) -> str | None: ...   # None: The record is gone

@dataclass(frozen=True)
class ReadStatus:
    input: "InputRef"
    state: ReadState
    now: str | None                            # the current version, or the new result-set hash

@dataclass(frozen=True)
class VersionState:
    ref: "ArtifactRef"
    freshness: Freshness
    reads: tuple[ReadStatus, ...]
    is_latest: bool
    human_reviewed: bool
    open_revision: "ArtifactRef | None"
    via: tuple[str, ...]                       # one shortest chain back to the source change

@dataclass(frozen=True)
class InvalidationView:
    owner: str
    as_of_seq: int
    versions: Mapping[str, VersionState]
    def state(self, ref: "ArtifactRef") -> VersionState: ...
    def invalidated_latest(self) -> tuple[VersionState, ...]: ...
    def summary(self) -> "ChangeSummary": ...  # the five lists of D12

def invalidation_view(view: "LogView", sources: Mapping[str, VersionedSource]) -> InvalidationView:
    """A projection (ADR-P01): one pass over versions in event_seq order. Cached by seq."""

@dataclass(frozen=True)
class RebuildEntry:
    writer: "WriterId"
    mode: Literal["regenerate", "propose", "copy_choice", "rebase"]   # "rebase": S5
    invalidated: "ArtifactRef"
    because: tuple[ReadStatus, ...]

def rebuild_plan(iv: InvalidationView, definitions: "AgentRegistry",
                 open_reviews: Mapping[str, str]) -> tuple[RebuildEntry, ...]: ...   # pure

def apply_source_change(rt: "Runtime", owner: str, change_set: str, *,
                        command_id: str | None = None) -> "CommandReceipt":
    """A session API command (ADR-P03): moves this owner's source version, writes
    source.changed, re-executes this owner's recorded queries, and in the same transaction
    revokes approvals whose targets are confirmed invalidated. Open runs of this owner get a
    plain `next` turn end; suspended instances stay suspended."""

def open_rebuild_runs(rt: "Runtime", owner: str) -> tuple[str, ...]:
    """One run per affected agent with no open run, cause 'rebuild', in dependency order,
    recording for_runs (the runs whose invalidated work it regenerates, S1);
    none while a stop request or the hold invariant forbids an automatic start."""

@dataclass(frozen=True)
class Hunk:
    path: str                                  # JSON pointer, keyed lists matched by their key field
    old: Any
    new: Any

def redline(kind: "ArtifactKind", old: Mapping[str, Any], new: Mapping[str, Any], *,
            max_hunks: int = 40) -> tuple[Hunk, ...]: ...      # field level; word level later

@dataclass(frozen=True)
class Redline:                                 # B3: what a card shows and what it leaves out
    hunks: tuple[Hunk, ...]                    # changes of meaning first, ref bumps last
    total: int                                 # every hunk of the change
    ref_bumps: int = 0                         # ref bumps left out, shown as one count

def review_redline(kind: "ArtifactKind", old: Mapping[str, Any], new: Mapping[str, Any], *,
                   max_hunks: int = 40) -> Redline: ...  # redline() returns its hunks

@dataclass(frozen=True)
class DiffReview:                              # the payload of interrupt.raised{kind: "review"}
    interrupt_id: str
    old: "ArtifactRef"
    revision: "ArtifactRef"
    changed_reads: tuple[ReadStatus, ...]
    via: tuple[str, ...]
    hunks: tuple[Hunk, ...]
    card_hash: str                             # what the person accepts; a different hash is refused
    run: str | None = None
    instance: str | None = None
    hunks_total: int = 0                       # B3: every hunk; hunks shows at most the cap
    ref_bumps: int = 0                         # B3: ref bumps left out, shown as one count
    # truncated (property): len(hunks) < hunks_total; the payload also carries it

def accept_review(rt: "Runtime", owner: str, interrupt_id: str, card_hash: str, *,
                  command_id: str | None = None) -> "CommandReceipt":
    """Records review.accepted; where an approval was revoked, records approval.requested for
    the revision's exact action. Never records approval.granted."""

def reject_review(rt: "Runtime", owner: str, interrupt_id: str, card_hash: str, *,
                  command_id: str | None = None) -> "CommandReceipt": ...
```

Events it writes:

| Event | Dedup key | Transaction boundary |
|---|---|---|
| `source.changed` (v2: `world.changed`), per owner | none | Source change |
| `query.reexecuted` (v2: `query.rechecked`: query ID, new result-set hash, `changed`) | none | Source change |
| `approval.revoked` (approval ID, target, the inputs that moved), `interrupt.voided{revoked}` | none | The save, source change or recovery step that confirmed the invalidation |
| `run.started{cause: rebuild, for_runs}` | `rebuild:{owner}/{agent}/{source_version}` | Rebuild start |
| `interrupt.raised{kind: review}` with `card_hash` | none | The step result that saved the pending revision |
| `review.accepted`, `review.rejected` | `review:{interrupt_id}` | Decision command |
| `approval.requested` (on acceptance only) | none | Decision command |

Projections it reads: artifact versions and their lineage (ADR-P04); `supersedes` relations; recorded queries and their re-executions; each owner's source versions; the human-reviewed property of each version; open interrupts and open runs; durable stop requests (PR-18); approvals and their targets (PR-17).

## Stress test (25 Nov 2026)

Three design reviews in the three stress reviews walked the Research Agent (the Research stress review), the Patent Agent (the Patent stress review) and the contrast coding agent (the coding stress review) through this ADR on 25 Nov 2026. Nothing was built or run; each verdict is a reading of the interfaces. The verdict values are: fits; fits with agent-side code (the core is unchanged); needs a runtime change (generic, with no agent word in the core); missing primitive (no ADR owned it).

| Agent | Verdict as written | The scenario | What this ADR now says |
|---|---|---|---|
| Research | Needs a runtime change | A UK request invalidates the EU matrix; ranking noise invalidates findings; a merged duplicate vendor is counted twice | S1 sibling rule; S6 `result_key`; S3 withdrawn writer reads `gone`; S7 points freshness at ADR-P25 |
| Patent | Needs a runtime change | The designed S6 fits; but the command and recovery are two entry points for one change, and a rejected selection review is raised again | S2 one writer of `source.changed`; S4 `review_rejected` blocks the writer and raises a fresh choice |
| Coding | Needs a runtime change | Pulling upstream invalidates the imported tree and regenerates hours of edits | S5 the `rebase` mode with a declared pure merge |

Verdict after the amendments: fits for all three once S1 to S6 land. S2 and S3 are first-milestone work (the demo's change set and the product requirements); S1 and S4 are small and should ride with them; S5 to S7 are later.

Open for the maintainer: S1's rule (lean: sibling unless the writer's run is the reader's run or a rebuild).
