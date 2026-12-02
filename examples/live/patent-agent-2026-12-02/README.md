# Live agent-style Patent run, 2 Dec 2026: complete, C1 prepared for counsel, not sent

A real model run of `patent_agent`, the Patent Agent under the agent controller ([controllers](../../../docs/architecture/controllers.md)), on the assignment's own example prompt, exported from its store so a reader can check it without a key. One actor, `main`, took every turn and asked at two named person points; the stop gate checked the eleven milestones when it called `finish`. The model was `openai/gpt-6.2-sol` through LiteLLM, and the inputs were the stillroom world's 21 patent files. The run `R-0001` ended `complete` (`completion_checks_passed`) in 11.7 minutes, 34 model calls, and `aksha verify` on a copy of the store printed `chain ok: 408 events`. It asked two missing details and which candidates go to counsel, filled both forms for the one chosen and saved the counsel-review packet. It did not send the packet: the request asked only to prepare it.

The code was `main` at `2dda1d0`, after [#140](https://github.com/SaiiPittu/aksha/pull/140) (a text reply is a message, the pinned checklist, the no-progress limit) and before [#141](https://github.com/SaiiPittu/aksha/pull/141). `run.started` (event 26) records `runtime_commit` `2dda1d0` and a clean tree. The three answers resumed the run from the same checkout while #141 was being written there, so a resumed process may have loaded part of that unfinished change; nothing in the log shows #141's behaviour, and the run never saved over an artifact it had read at an older version, the case #141 fixes. One earlier round ended `blocked`; it is summarised under [How it got here](#how-it-got-here).

## What is in this folder

| File | What it is |
| --- | --- |
| `events.jsonl` | the store's 408 events in order, one per line: `owner`, `seq`, `type`, `instance`, `payload`; events 1 to 23 are the uploads |
| `inspect.txt` | `aksha inspect R-0001`: every model and tool step with its event number, and every stop decision |
| `outputs/*.json` | `aksha show` of each saved output, at its latest version |
| `trace/R-0001/*.otlp.jsonl` | `aksha trace R-0001`: the run as OpenTelemetry (OTLP JSON) spans, one file per process that drove it |

The store's blob folder is not included: its 21 files are byte for byte the world's own files under `src/aksha/data/worlds/stillroom/sources/`.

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
# counsel_mail is left at its default, a development mailbox inside AKSHA_HOME; nothing was sent to it

aksha example stillroom inputs
rm -r inputs/reviews                  # the patent run had the other six folders, 21 files
aksha run --agent patent_agent --input inputs \
  "Which of these inventions should we take to a patent attorney, and why? Prepare the selected disclosure documents."
aksha answer I-0001 "<the first answer below>"
aksha answer I-0002 "<the second answer below>"
aksha answer I-0003 C1
aksha resume                          # if an answer does not drive the run to its end
```

The run was made with these commands, not in `aksha chat`. A model is not deterministic, so a repeat will not match event for event, and may ask other questions.

## The conversation

1. Prompt (event 24, session `S-7074bc1d622a`): "Which of these inventions should we take to a patent attorney, and why? Prepare the selected disclosure documents."
2. `I-0001` (event 53, point `extraction`): "What evidence or design rationale supports C1’s 20-minute PIR quiet window?" (PIR is a passive infrared motion sensor.) Answer (event 58): "There is no written rationale yet: the note says it is still to be written up. The only evidence is the bench finding that a person reading at a desk can stay PIR-quiet for 20 minutes, which is why the door contact gate was added, and bench log BL-2026-011. Record the 20-minute value as not yet justified and flag it for counsel."
3. `I-0002` (event 81, point `extraction`): "Has C2’s minimum distance from a vent been decided, and can you provide the supporting placement-trial-02.csv?" Answer (event 86): "Use 0.5 m from the vent edge, so its air flow stays outside the footprint; that is a working value, not yet confirmed by a trial. placement-trial-02.csv is not available to share, so record the trial result as missing."
4. `I-0003` (event 293, point `selection`), a choice with one option per candidate, each labelled with its code-checked next action (`collect_more_evidence` for all four): "Which candidates should I prepare for counsel: C1 (public demo and outside contribution; my first choice), C3 (NDA pilot and overlap-count comparison), C4 (public blog and unmeasured power), or C2 (unvalidated placement design)?" (NDA is a non-disclosure agreement.) Answer (event 298): C1. The runtime saved `patent_agent.selection@v1` from the answer (event 303, origin `choice`): `{"selected": ["C1"], "recommendations": {"C1": "collect_more_evidence"}, "based_on": "patent_agent.table@v1"}`.

Each answer came about 23 seconds after its question. The run asked nothing more and ended at event 407, 1.7 minutes after the selection. Once, at turn 13 (event 147), the model answered the person in plain text ("My preliminary recommendation is to take C1 to patent counsel first and consider C3 as the second candidate"); under #140 it was shown as a message, ran no stop gate, and the next turn carried the runtime's nudge naming the unmet prior-art items. `main` called `finish` once, at turn 34, and the stop gate passed (event 406).

## What `main` did

34 model calls, 82 citations bound. Tool calls: 1 `list_inputs`, 14 `read_document`, 2 `search_inputs`, 1 `web_search`, 3 `read_artifact`, 1 `read_board`, 2 `read_form`, 2 `fill_form`, 22 `save_artifact`, 3 `ask` and 1 `finish`. No tool call was refused. Counts are from `inspect.txt`. One `search_inputs` over the publications (event 137) took 167 seconds, most of it 61 document-kind decisions made once for the run.

| Milestone | Saved (event) | Notes |
| --- | --- | --- |
| `portfolio` | `patent_agent.portfolio@v1` (39) | candidates C1 to C4; the plan names both blank forms, `prior_art: true`, `send: false` |
| `extraction` | C1 (65), C2 (93), C3 (118), C4 (127) | C1 records the 20-minute rationale as `needs_counsel_confirmation`, cited to the first answer; C2 records 0.5 m as a working value and the trial file as missing, cited to the second |
| `prior_art` | C1 (172), C2 (194), C3 (198), C4 (202) | one publication in one family each: C1 `SYN-PUB-0001`, C2 `SYN-PUB-0010`, C3 `SYN-PUB-0006`, C4 `SYN-PUB-0008` |
| `comparison` | C1 (209), C2 (214), C3 (220), C4 (226) | 4, 4, 3 and 3 cells, each `disclosed`, `partial` or `not_found` |
| `audit` | nothing saved | met by its check: with four candidates every one got deep work; `main` read the board once (event 234) |
| `recommendation` | C1 v1 (239) and v2 (248), C2 (254), C3 (259), C4 (265) | C1 v1 said `counsel_review`; `main` saved v2 on its next turn with `collect_more_evidence`, citing "Why 20 minutes: to be written up." All four end `collect_more_evidence` |
| `table` | `patent_agent.table@v1` (283) | one row per candidate, each citing its recommendation version |
| `selection` | `patent_agent.selection@v1` (303) | saved by the runtime from the answer to `I-0003` |
| `forms` | `patent_agent.form/C1~invention-disclosure-form@v1` (332), `patent_agent.form/C1~filing-information-worksheet@v1` (372) | see below |
| `packet` | `patent_agent.packet/C1@v1` (381) | |
| `handoff` | `patent_agent.handoff/C1@v1` (399) | status `held` |

## The forms

`main` filled both blank forms from the inputs with `fill_form`. A field the inputs cannot settle is marked for counsel or missing, never guessed.

| Form | Fields | Complete | `needs_counsel_confirmation` | `missing` |
| --- | --- | --- | --- | --- |
| invention disclosure form (event 332) | 14 | 8 | 5: `contributors`, `conception_date_and_records`, `public_disclosures`, `outside_resources`, `open_questions_for_counsel` | 1: `figure_list` |
| filing information worksheet (event 372) | 11 | 2: `working_title`, `attachments` | 6: `applicant`, `proposed_inventors`, `ownership_and_assignments`, `outside_party_agreements`, `earlier_public_disclosures`, `jurisdictions_of_interest` | 3: `related_applications`, `priority_claims`, `representative` |

The packet `patent_agent.packet/C1@v1` opens with the section "Needs counsel confirmation" (among its questions, what was observable at the live demonstration, how an outside contributor's door-contact suggestion bears on inventorship and ownership, and what evidence the 20-minute setting needs), then "Disclosure record", "Technical evidence and open rationale" and "Attachments". Its scope note: "For qualified patent counsel review only. The preliminary comparison is limited to the references recorded; not_found is not a novelty finding. No patentability, freedom-to-operate, or filing advice."

## The hand-off

The plan had `send: false`, because the request asked to prepare the documents, not to send them. `main` saved `patent_agent.handoff/C1@v1` with status `held` and the packet version it holds. No approval was asked, no outbox entry was made and nothing was delivered.

## Against the world's answer key

The key is `src/aksha/data/worlds/stillroom/key.json`; no agent tool can read it. `aksha score R-0001 --world stillroom --exported examples/live/patent-agent-2026-12-02` scores this folder against the key ([scoring a finished run](../../../docs/evals/README.md#scoring-a-finished-run)).

| Candidate | Key: families | This run | Key: next action | This run |
| --- | --- | --- | --- | --- |
| C1 | A (`SYN-PUB-0001`, `-0002`) and C | A, `SYN-PUB-0001` only | `prioritize_counsel_review` | `collect_more_evidence` |
| C2 | F (`SYN-PUB-0009`, `-0010`) | F, `SYN-PUB-0010` only | `collect_more_evidence` | `collect_more_evidence` |
| C3 | B and C (`SYN-PUB-0005`, `-0006`) | C, `SYN-PUB-0006` only | `deprioritize_for_now` | `collect_more_evidence` |
| C4 | D (`SYN-PUB-0007`, `-0008`) | D, `SYN-PUB-0008` only | `collect_more_evidence` | `collect_more_evidence` |

The run found one family per candidate, each a right one, and one member of each; it missed family C for C1 and family B for C3. Two of four next actions match the key. The person still chose C1, the key's first candidate, and the forms and packet hold the key's two risks for it (the public demonstration and the outside contribution). The workflow `patent` run of 28 Nov also gave `collect_more_evidence` for all four ([trajectory](../patent-2026-11-28/README.md)).

## How it got here

The same prompt was run twice on `gpt-6.2-sol`. Event numbers in the first row are from that round's own store, which is not exported.

| Round | Code | Outcome | Cause | Fix |
| --- | --- | --- | --- | --- |
| 1, 1 Dec 2026 | `ef4c8f7` | `blocked` after 8 model calls in 4.1 minutes, with only the portfolio saved and 22 checklist items unmet | It asked one missing detail (C4's investor email date) and was answered. Then the model answered the person in plain text three times (events 56, 66 and 77, for example "I haven’t completed the prior-art review"). The controller read each text reply as a finish, the stop gate refused all three (events 57, 67 and 78), and the third refusal ended the run. | [#140](https://github.com/SaiiPittu/aksha/pull/140): a text reply is a message, the pinned milestone checklist, the no-progress limit |
| 2, 2 Dec 2026 | `2dda1d0` (#140) | `complete`, this folder | | [#141](https://github.com/SaiiPittu/aksha/pull/141) (the latest read of each artifact counts) merged after this run; the agent-style research run needed it ([its round 2](../research-agent-2026-12-02/README.md#how-it-got-here)), this one did not meet the case |

## How to inspect it

- Read the conversation and every save in `events.jsonl` by `seq`; for example, `interrupt.raised` at 53, 81 and 293, the text reply at 147, the packet at 381, `run.ended` at 407.
- `inspect.txt` lists each step with its event number; step IDs such as `R-0001/main/t28/c01` show which turn made each call.
- `trace/R-0001/` has one file per process that drove the run: the start and each of the three answers. Load any into an OTLP viewer, or read the spans as JSON.
- Each `outputs/*.json` holds an output's content with every cited value's quote and span, as `aksha show` printed it. `patent_agent.recommendation/C1@v1` is not exported; its save is event 239, and the table and the selection build on v2.

No key, token, local path or private name is in these files: they were searched for the key, for the usual key prefix and for local paths before commit, with no hits. The names in the outputs (inventors, a consultant) are the synthetic world's.
