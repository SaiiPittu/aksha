# Agent controller: an example conversation

The shipped example agent `notes_triage` runs under the agent controller ([docs/architecture/controllers.md](../docs/architecture/controllers.md)): the model chooses each step, and the runtime keeps every guarantee. It reads the stillroom invention notes, saves a triage with each title cited, asks the person which candidate matters most, saves a counsel note on that candidate with every point cited, and sends it to the mock counsel mailbox only after a person approves that exact send. A real offline run with its fake model.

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

## 2. Ask the notes-triage agent; it reads every note, saves the triage with each title cited, and asks which candidate matters most

```console
$ aksha run --agent notes_triage --input inputs 'Triage the invention notes for counsel.'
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
R-0001 notes_triage waiting
  waiting for input (priority candidate) I-0001: aksha answer I-0001 TEXT
    asks: Which candidate matters most for counsel? C1 (Engineering note: self-calibrating thermal baseline); C2 (Engineering note: placement planner for ceiling units); C3 (Engineering note: counting across overlapping units without images); C4 (Engineering note: event-driven sampling for a two-year battery). Reply with its code.
(exit code 3)
```

## 3. Name C3; the agent saves the priority cited to that answer, writes the counsel note with every point cited, and the send waits for its own approval

```console
$ aksha answer I-0001 C3
mock: counsel_mail is a development mailbox at <work>/mock-counsel/mailbox.json (AKSHA_SYSTEMS); nothing it receives leaves this machine
R-0001 notes_triage waiting
  waiting for approval A-0001: aksha approve A-0001 --signature v1:d258d72a53e2dab514efbda6fc0ef560fe534998cfc661c34080cde17359224a
    approves: send_counsel_note
    candidate: C3
    note: notes_triage.counsel_note@v1
    recipient: counsel-primary
(exit code 4)
```

## 4. Approve the exact send shown; the outbox delivers it once and the stop gate passes

```console
$ aksha approve A-0001 --signature v1:d258d72a53e2
mock: counsel_mail is a development mailbox at <work>/mock-counsel/mailbox.json (AKSHA_SYSTEMS); nothing it receives leaves this machine
R-0001 notes_triage ended complete
(exit code 0)
```

## 5. The mock counsel mailbox holds one delivery, keyed by what it means

```console
$ cat var/mock-counsel/mailbox.json
{
 "sha256:0e4a3ff327fce9974ececaf24534ead384cdd38d112049979ffad01909d5bbab": {
  "message_id": "m-1",
  "request": {
   "note": "notes_triage.counsel_note@v1",
   "recipient": "counsel-primary"
  }
 }
}
(exit code 0)
```

## 6. The counsel note: each point cited to its note, the priority to the answer

```console
$ aksha show notes_triage.counsel_note
{
  "content": {
    "candidate": "C3",
    "points": [
      {
        "cite": {
          "quote": "Large rooms need two units with overlapping views. A person in the overlap is seen by both, and adding the counts double-counts. Sending both heat images to a server to merge them would move raw sensor data off the device.",
          "span": "EX-0097"
        },
        "value": "Large rooms need two units with overlapping views. A person in the overlap is seen by both, and adding the counts double-counts. Sending both heat images to a server to merge them would move raw sensor data off the device."
      },
      {
        "cite": {
          "quote": "Each unit processes frames on the device and outputs counts only; no frame ever leaves the unit.",
          "span": "EX-0100"
        },
        "value": "Each unit processes frames on the device and outputs counts only; no frame ever leaves the unit."
      }
    ],
    "priority": {
      "cite": {
        "statement": "EX-0162"
      },
      "value": "C3"
    },
    "title": "Engineering note: counting across overlapping units without images"
  },
  "freshness": "current",
  "ref": "notes_triage.counsel_note@v1"
}
(exit code 0)
```

## 7. Where the run stands, read from the event store

```console
$ aksha status
R-0001 notes_triage ended complete
(exit code 0)
```

## 8. Check the event store's hash chain

```console
$ aksha verify
chain ok: 122 events, head sha256:068905e6ffd95a308ddd0c7d1993044e6ffa1e1eb041a9e051d4889844efae96
(exit code 0)
```
