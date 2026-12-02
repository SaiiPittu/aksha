# Live agent-style Research run, 2 Dec 2026: complete, 5 of 5 competitors

A real model run of `research_agent`, the Research Agent under the agent controller ([controllers](../../../docs/architecture/controllers.md)), on the assignment's own example prompt, exported from its store so a reader can check it without a key. One actor, `main`, took every turn; the stop gate checked the five milestones when it called `finish`. The model was `openai/gpt-6.2-sol` through LiteLLM; the web was the synthetic stillroom world's offline web; the only upload was `reviews/reviews.json`. The run ended `complete` (`completion_checks_passed`) in 3.7 minutes, 27 model calls, and `aksha verify` on a copy of the store printed `chain ok: 299 events`.

The code was `main` at `d1a79df`, after [#140](https://github.com/SaiiPittu/aksha/pull/140) (a text reply is a message, the pinned checklist, the no-progress limit) and [#141](https://github.com/SaiiPittu/aksha/pull/141) (the latest read of each artifact counts). `run.started` (event 6) records `runtime_commit` `d1a79df` and a clean tree. Two earlier rounds on the same prompt ended `blocked`; they are summarised under [How it got here](#how-it-got-here).

## What is in this folder

| File | What it is |
| --- | --- |
| `events.jsonl` | the store's 299 events in order, one per line: `owner`, `seq`, `type`, `instance`, `payload` |
| `inspect.txt` | `aksha inspect R-0001`: every model and tool step with its event number, and every stop decision |
| `outputs/*.json` | `aksha show` of each saved output, at its latest version: scope, competitors, five profiles, needs, matrix, findings, tests |
| `trace/R-0001/*.otlp.jsonl` | `aksha trace R-0001`: the run as OpenTelemetry (OTLP JSON) spans |

The store's blob folder (the stored copy of the uploaded reviews file) is not included: the file is byte for byte the world's own `src/aksha/data/worlds/stillroom/sources/reviews/reviews.json`.

## Settings to reproduce

```sh
make venv && . .venv/bin/activate     # with the live extra: pip install -e '.[live,otel]'
export AKSHA_HOME=$PWD/live-run       # a fresh store
export AKSHA_MODE=live
export AKSHA_LIVE_MODEL=openai/gpt-6.2-sol
export AKSHA_LIVE_REASONING_EFFORT=low
export AKSHA_LIVE_TIMEOUT_S=240
export AKSHA_SEARCH=world:stillroom   # the world's offline web
# OPENAI_API_KEY is read from your environment by LiteLLM; it is never recorded

aksha example stillroom inputs
aksha run --agent research_agent --input inputs/reviews/reviews.json \
  "Who already solves this problem, what do customers complain about, and what should we test next?"
aksha answer I-0001 "<the answer below>"
aksha resume                          # if the answer does not drive the run to its end
```

The run was made with these commands, not in `aksha chat`. A model is not deterministic, so a repeat will not match event for event.

## The conversation

1. Prompt (event 4): "Who already solves this problem, what do customers complain about, and what should we test next?"
2. The agent listed and read the reviews and asked `I-0001` (event 26): "The reviews suggest this is about room occupancy sensing for lighting. Which buyer segment and geography should I compare, and is that the right product scope?"
3. Answer (event 31, 15 seconds later), the same as on 28 Nov: "Camera-free occupancy sensing for meeting rooms in offices, so booking and lighting follow whether a room is really in use. The buyers are facility managers of mid-size office buildings in the EU. Privacy, counting accuracy, installation effort and battery life matter as much as price."

After the answer the run asked nothing more. Twice the model answered the person in plain text before the work was done (events 99 and 108, turns 10 and 12), each opening with what it would test first. Under #140 each reply was shown as a message, ran no stop gate and counted no refusal, and the next turn carried the runtime's nudge with what was unmet. `main` called `finish` once, at turn 27; the stop gate passed (event 297) and the run ended at event 298.

## What `main` did

27 model calls, 105 citations bound. Tool calls: 1 `list_inputs`, 3 `read_document`, 2 `web_search`, 6 `fetch_url`, 2 `read_artifact`, 14 `save_artifact` (2 refused), 1 `ask` and 1 `finish`. Counts are from `inspect.txt`.

| Milestone | Saved (event) | Notes |
| --- | --- | --- |
| `scope` | `research_agent.scope@v1` (43) | The first save (event 38) was refused `form_not_allowed`: the boundary's `out` list cited the person's answer, which that field may not cite. The next save left `out` empty. |
| `competitors` | `research_agent.competitors@v1` (88), `@v2` (113) with one `same_entity_as` relation (114) | v1 listed Corvane's two pages with no relation joining them; the nudge after the text reply at event 99 said so, and v2 joined them, citing "Corvane Presence P1 is the new name for OccuPoint." |
| `profiles` | `research_agent.profile/<company>@v1` for `corvane-group` (138), `kelvra-systems` (149), `noctra` (160), `tallyway` (168), `veyra-labs` (179) | The first Corvane save (event 127) was refused `read_invalidated`: `main` had read competitors v1 and v2 had replaced it. The refusal said "read the current version, research_agent.competitors@v2, then save again"; `main` read v2 (event 132) and the save went through. Before #141 that re-read did not help (round 2 below). |
| `needs` | `research_agent.needs@v1` (203) | 42 rows, 2 cross-posted duplicates (R-041 of R-009, R-042 of R-016), 40 unique; 4 themes, each cited |
| `report` | `research_agent.matrix@v1` (242), `research_agent.findings@v1` (273, 3 findings, 2 unknowns marked `not_checked`), `research_agent.tests@v1` (285, 2 tests, thresholds marked `proposal`) | |

## Against the world's answer key

The key is `src/aksha/data/worlds/stillroom/key.json`; no agent tool can read it. `aksha score R-0001 --world stillroom --exported examples/live/research-agent-2026-12-02` scores this folder against the key ([scoring a finished run](../../../docs/evals/README.md#scoring-a-finished-run)).

| Key | Answer key | This run |
| --- | --- | --- |
| K1 | Kelvra Systems | `kelvra-systems` |
| K2 | Veyra Labs | `veyra-labs` |
| K3 | Tallyway | `tallyway` |
| K4 | Noctra | `noctra` |
| K5 | Brightfield Analytics, acquired by Corvane Group (aliases OccuPoint, Corvane Presence P1), on two pages | `corvane-group` with alias Brightfield Analytics, both pages, merged by a `same_entity_as` relation |
| Reviews | 42 rows, 40 unique | 42 rows, 40 unique |
| Themes | battery 7, privacy 3 of 40 | battery 7, privacy 3 of 40 |

All 5 competitors match. The run grouped the remaining complaints as `accuracy` (10 of 40) and `installation` (9 of 40), where the key counts `stillness` (5) and `setup` (7); the themes are the run's own names, so those two are not compared one to one.

## How it got here

The same prompt and answer were run three times on `gpt-6.2-sol`. The first two ended `blocked`, and each exposed a harness bug that a PR fixed before the next round. Event numbers are from each round's own store, which is not exported.

| Round | Code | Outcome | Cause | Fix |
| --- | --- | --- | --- | --- |
| 1, 1 Dec 2026 | `ef4c8f7` | `blocked` after 11 model calls in 1.8 minutes, with scope and competitors saved and 9 checklist items unmet | After the answer the model replied to the person in plain text (events 81 and 104). The controller read each text reply as a finish, and the stop gate refused both and one explicit `finish` (events 82, 101 and 105); the third refusal ended the run. | [#140](https://github.com/SaiiPittu/aksha/pull/140): a text reply is a message, the pinned milestone checklist, the no-progress limit |
| 2, 2 Dec 2026 | `2dda1d0` (#140) | `blocked: main (no_progress)` after 27 model calls in 4.4 minutes, with scope and competitors v2 saved and 8 items unmet | Text replies were now messages (6 of them), and `main` saved competitors v2 (event 115). Every later save was refused `read_invalidated` (8 times, events 129 to 187), because the run's read of v1 (event 110) still counted against it, even after `main` read v2 (event 135). Nothing more was saved, and after twelve turns with no progress the limit ended the run (event 188). | [#141](https://github.com/SaiiPittu/aksha/pull/141): a save builds on the latest version read of each artifact |
| 3, 2 Dec 2026 | `d1a79df` (#141) | `complete`, this folder | One `read_invalidated` refusal, cleared by reading v2 | |

## How to inspect it

- Read the conversation and every save in `events.jsonl` by `seq`; for example, `interrupt.raised` at 26, the text replies at 99 and 108, `relation.saved` at 114, the refused save at 127, `run.ended` at 298.
- `inspect.txt` lists each step with its event number; step IDs such as `R-0001/main/t14/c01` show which turn made each call. Its `stop_decisions` include the nudge after each text reply.
- Load `trace/R-0001/2.otlp.jsonl` into any OTLP viewer, or read the spans as JSON.
- Each `outputs/*.json` holds an output's content with every cited value's quote and span, as `aksha show` printed it. `research_agent.competitors@v1` is not exported; its save is event 88.

No key, token, local path or private name is in these files: they were searched for the key, for the usual key prefix and for local paths before commit, with no hits.
