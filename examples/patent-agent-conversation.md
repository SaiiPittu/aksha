# Patent agent in agent style: an example conversation

The request, answers and approval of [patent-conversation.md](patent-conversation.md), run by `patent_agent`, the patent agent in agent style ([docs/architecture/controllers.md](../docs/architecture/controllers.md)), on its own store. One actor, `main`, takes every turn and chooses each step; it asks at two named person points (the missing detail, then the choice of candidates, whose options code builds and whose answer the runtime saves); the send waits for its approval; the stop gate checks the portfolio, each extraction, the deep work, the audit, the table, the selection, the forms, the packet and the handoff when it calls `finish`. A real offline run with its fake model.

## Setup

```sh
make venv && . .venv/bin/activate
export AKSHA_HOME=var                 # this walk-through's state stays in ./var
export AKSHA_SEARCH=world:stillroom   # the world's offline web: vendor pages and publications
export AKSHA_SYSTEMS=counsel_mail=mailbox:var/mock-counsel   # the mock counsel mailbox
# AKSHA_MODE=fake is the default: rule-based fake models, no keys, no network
```

## 1. Copy the synthetic stillroom inputs to a folder of your own

```console
$ aksha example stillroom inputs
copied 22 synthetic input files of stillroom to inputs
next: aksha run --agent research --input inputs "<your request>"
its vendor pages are on the world's offline web: set AKSHA_SEARCH=world:stillroom so web_search and fetch_url reach them
(exit code 0)
```

## 2. Ask the agent-style patent agent; one actor reads every candidate and asks, at its extraction point, for the detail the C2 note leaves open

```console
$ aksha run --agent patent_agent --input inputs 'Which of these inventions should we take to a patent attorney, and why? Prepare the selected disclosure documents.'
mock: counsel_mail is a development mailbox at <work>/mock-counsel/mailbox.json (AKSHA_SYSTEMS); nothing it receives leaves this machine
uploaded 22 input files
  contributors/records.csv: D-0001 v1, text/csv, as given, 1478 characters
  disclosures/2026-03-10-trade-show-demo.md: D-0002 v1, text/markdown, as given, 995 characters
  disclosures/consultant-email.eml.txt: D-0003 v1, message/rfc822, as given, 691 characters
  disclosures/history.csv: D-0004 v1, text/csv, as given, 1088 characters
  notes/C1-self-calibration.md: D-0005 v1, text/markdown, as given, 2162 characters
  notes/C2-sensor-placement.md: D-0006 v1, text/markdown, as given, 1513 characters
  notes/C3-privacy-preserving-coordination.md: D-0007 v1, text/markdown, as given, 1643 characters
  notes/C4-battery-saving-sampling.md: D-0008 v1, text/markdown, as given, 1486 characters
  priorities/business-priorities.md: D-0009 v1, text/markdown, as given, 1081 characters
  publications/SYN-PUB-0001.json: D-0010 v1, application/json, as given, 1745 characters
  publications/SYN-PUB-0002.json: D-0011 v1, application/json, as given, 1730 characters
  publications/SYN-PUB-0003.json: D-0012 v1, application/json, as given, 1553 characters
  publications/SYN-PUB-0004.json: D-0013 v1, application/json, as given, 1580 characters
  publications/SYN-PUB-0005.json: D-0014 v1, application/json, as given, 1847 characters
  publications/SYN-PUB-0006.pdf.txt: D-0015 v1, text/plain, as given, 1427 characters
  publications/SYN-PUB-0007.json: D-0016 v1, application/json, as given, 1569 characters
  publications/SYN-PUB-0008.json: D-0017 v1, application/json, as given, 1721 characters
  publications/SYN-PUB-0009.json: D-0018 v1, application/json, as given, 1435 characters
  publications/SYN-PUB-0010.json: D-0019 v1, application/json, as given, 1636 characters
  reviews/reviews.json: D-0020 v1, application/json, as given, 14597 characters
  templates/filing-information-worksheet.md: D-0021 v1, text/markdown, as given, 1276 characters
  templates/invention-disclosure-form.md: D-0022 v1, text/markdown, as given, 1618 characters
session S-<session>
mock: counsel_mail is a development mailbox at <work>/mock-counsel/mailbox.json (AKSHA_SYSTEMS); nothing it receives leaves this machine
R-0001 patent_agent waiting
  waiting for input (missing detail) I-0001: aksha answer I-0001 TEXT
    asks: C2: the note leaves Minimum distance from a vent undecided. What is it?
(exit code 3)
```

## 3. Answer the inventor's question; the agent searches and compares the prior art for all four candidates, saves the table and asks, at its selection point, which go to counsel

```console
$ aksha answer I-0001 '0.5 m from the vent edge, so its air flow stays outside the footprint.'
mock: counsel_mail is a development mailbox at <work>/mock-counsel/mailbox.json (AKSHA_SYSTEMS); nothing it receives leaves this machine
R-0001 patent_agent waiting
  waiting for choice (candidate selection) I-0002: aksha answer I-0002 TEXT
    asks: Which candidates should be prepared for counsel review (from patent_agent.table@v1)? C1: prioritize_counsel_review; C2: collect_more_evidence; C3: deprioritize_for_now; C4: collect_more_evidence
    option C1: prioritize_counsel_review: business priority 1; implementation: built_and_tested; F3 not found in any family searched; family SYN-PRI-2021-0412 discloses F1, F5; family SYN-PRI-2022-0118 discloses F2
    option C2: collect_more_evidence: business priority 4; implementation: idea_only; P3 not found in any family searched; family SYN-PRI-2019-0630 discloses P1; referenced document missing: placement-trial-02.csv
    option C3: deprioritize_for_now: business priority 3; implementation: in_use_under_nda; family SYN-PRI-2022-0118 discloses Q1, Q3
    option C4: collect_more_evidence: business priority 2; implementation: prototype; B4 not found in any family searched
    choose any of them: aksha answer I-0002 "CODE, CODE" (or the word none)
(exit code 3)
```

## 4. Choose C1; the runtime saves the selection, the agent fills both forms and the packet, and the send waits for its own approval

```console
$ aksha answer I-0002 C1
mock: counsel_mail is a development mailbox at <work>/mock-counsel/mailbox.json (AKSHA_SYSTEMS); nothing it receives leaves this machine
R-0001 patent_agent waiting
  waiting for approval A-0001: aksha approve A-0001 --signature v1:f1cd25354dab67977705c4f55fc1d27650b1f2408fa2e46215a4cb5f512180da
    approves: send_packet
    packet: patent_agent.packet/C1@v1
    recipient: counsel-primary
(exit code 4)
```

## 5. Approve that exact packet version and recipient; the outbox sends it once, and the stop gate passes on finish

```console
$ aksha approve A-0001 --signature v1:f1cd25354dab
mock: counsel_mail is a development mailbox at <work>/mock-counsel/mailbox.json (AKSHA_SYSTEMS); nothing it receives leaves this machine
R-0001 patent_agent ended complete
(exit code 0)
```

## 6. Approving again delivers nothing

```console
$ aksha approve A-0001 --signature v1:f1cd25354dab
mock: counsel_mail is a development mailbox at <work>/mock-counsel/mailbox.json (AKSHA_SYSTEMS); nothing it receives leaves this machine
refused: already_decided (command c-a7c55ff495ea0626906c53a2, seq 745)
(exit code 7)
```

## 7. List what it saved, each output with its version

```console
$ aksha show
patent_agent.comparison/C1@v1
patent_agent.comparison/C2@v1
patent_agent.comparison/C3@v1
patent_agent.comparison/C4@v1
patent_agent.extraction/C1@v1
patent_agent.extraction/C2@v1
patent_agent.extraction/C3@v1
patent_agent.extraction/C4@v1
patent_agent.form/C1~filing-information-worksheet@v1
patent_agent.form/C1~invention-disclosure-form@v1
patent_agent.handoff/C1@v1
patent_agent.packet/C1@v1
patent_agent.portfolio@v1
patent_agent.prior_art/C1@v1
patent_agent.prior_art/C2@v1
patent_agent.prior_art/C3@v1
patent_agent.prior_art/C4@v1
patent_agent.recommendation/C1@v1
patent_agent.recommendation/C2@v1
patent_agent.recommendation/C3@v1
patent_agent.recommendation/C4@v1
patent_agent.selection@v1
patent_agent.table@v1
(exit code 0)
```

## 8. Print one output: C1's recommendation, from the rule table

```console
$ aksha show patent_agent.recommendation/C1
{
  "content": {
    "based_on": [
      "patent_agent.extraction/C1@v1",
      "patent_agent.comparison/C1@v1"
    ],
    "business_importance": {
      "from_research": "unknown",
      "note": "Research outputs support business importance only; they are not evidence of technical novelty or prior art.",
      "research": [],
      "summary": "business priority 1; business importance from research: unknown"
    },
    "candidate": "C1",
    "next_action": "prioritize_counsel_review",
    "risks": [
      "own public disclosure DISC-01 on 2026-03-10 (trade-show demo)",
      "outside contributor P-05 suggested F2, F3 on 2026-01-05, before the note"
    ],
    "rule": "R1",
    "why": "business priority 1; implementation: built_and_tested; F3 not found in any family searched; family SYN-PRI-2021-0412 discloses F1, F5; family SYN-PRI-2022-0118 discloses F2",
    "would_change_if": "a reference discloses F3, or an outside contributor's role changes inventorship or ownership"
  },
  "freshness": "current",
  "ref": "patent_agent.recommendation/C1@v1"
}
(exit code 0)
```

## 9. Where the run stands, read from the event store

```console
$ aksha status
R-0001 patent_agent ended complete
(exit code 0)
```

## 10. Check the event store's hash chain

```console
$ aksha verify
chain ok: 745 events, head sha256:a599bba8a8f3962cda598eed2443108170f64b556c5e60b9c6f8824529b7c5f5
(exit code 0)
```
