# ADR-P33: Artifact views (lean: a kind may name a view spec, plain JSON in its agent's `views/` folder; the server expands it into a small closed block vocabulary the shell renders; the spec binds what matters first, and every key it leaves unbound still shows through the shell's generic expander)

*Intermediate design as of 1 Dec 2026. Status: Proposed. The Research agent and the Patent agent named below are example agents for Stillroom, a fictional hardware venture. Decision numbers refer to the [decisions log](../04-decisions-log.md); ADR-PNN IDs name the primitives listed in the [catalogue](../03-primitives.md). File paths are under `src/aksha/runtime/` unless they start with `src/aksha/`, `web/` or `tests/`.*

## Status

Proposed, 1 Dec 2026. Three of its calls are the maintainer's (decision 45): expansion runs on the server, a top-level `views/` folder is outside the definition hash, and a spec binds by the kind's local name. V5 (the server expands only what the spec binds, and lists the rest for the shell) is the build's choice, recorded here for the maintainer to confirm or reverse. The block vocabulary and the shell's generic expander were built first (the web client, `web/src/app/views/document/`); the spec support (V1 to V8) is built with one real spec, `research.matrix`; the other Research kinds, the Patent kinds and the three `notes_triage` kinds get theirs later.

## Context

Every artifact the Research and Patent agents save opened in the panel as a raw JSON tree. The shell's generic expander fixed most of that with no server change: it recognises the shapes both agents repeat (sourced values, cites, unknowns, claims, statuses, counsel questions, record lists) and renders them as blocks. Two things it cannot do:

1. Say what matters first for one kind: the verdict, the conflict, the column a person compares across.
2. Join across outputs. In the live Research run on the GPT-6.2 Sol model, 21 of the matrix's entries (20 of its 36 price and cell entries, and one price note) are pointers into a profile (`{cite: {artifact, path}}`), so the generic view showed "see corvane-group" where a price should be. Only the store holds the profile version the pointer names.

A per-kind React view would fix both, but every new agent would then need shell code, and agents are data (ADR-P20 D3). A spec that is data, expanded where the store is, keeps both.

## Decision

1. **V1, a kind names its view.** `ArtifactKind.view: str | None` is a path under the declaring folder's `views/` (`view="views/matrix.json"`), the same pattern as `Task.brief`. The loader (`definitions/views.py`) reads it next to the prompt-file check and checks it against the fixed `VIEW_SCHEMA` and the template grammar (`views/spec.py`). It refuses `view_invalid` for a path outside `views/` (which would put the view inside the hash), a file that is not JSON, or a spec outside the grammar, naming where; and `view_missing` for a path that is not a file. An agent that builds on another agent's package (ADR-P32 stage 13) finds the view in that folder too, so `research_agent`, which reuses Research's kinds, reuses their views. An extension's kind names a view in the extension's folder. The parsed spec is kept on the loaded definition (`LoadedDefinition.views`, by full kind name) and is never sent to the browser.

2. **V2, the server expands it.** `GET /api/v1/artifacts/{ref}` adds `document: Block[]` and `document_title` when the kind has a spec (decision 45). The expander (`views/expand.py`) is pure: it takes the spec, the content, a lookup over the versions this version recorded in its reads, a resolver for other versions, the read's bound citations and a date for `days_ago`, and returns plain JSON in the shape `web/src/app/views/document/types.ts` declares. The interfaces layer (`interfaces/http/reads.py`) supplies the lookups from the same owner's view and numbers each chip as the read's `citations` list numbers it (1-based), so a chip and the Citations tab agree. The header is not sent: the shell builds it from the read's metadata, as for every document, with the spec's title. The content is sent unchanged beside the document, so Raw JSON is one click away.

3. **V3, the spec language is small on purpose.** A spec is `{title?, description?, blocks}`; a block template is plain JSON whose objects may be bindings, each named by exactly one operator from a fixed list, with that operator's modifiers beside it. No expressions, no code:

   | Operator | What it does |
   |---|---|
   | `$path` | the value at a JSON pointer, relative to the current item; `#/...` from the content's root |
   | `$first` | the first of several sources that exists (absorbs the fake versus Sol drift) |
   | `$each` | a template per item of a list or entry of an object, with `where`, `sort_by`, `order` |
   | `$read` | a value in a version this one recorded in its reads, by kind (local name), optional key, `path`, `match`, `get`; `ref: true` gives the read's ref |
   | `$if` | show or hide on `exists`, `nonempty`, `truthy`, `eq`, `in`, `not`, `any`, `all` |
   | `$fmt` | one of the fixed formatters: `humanize`, `date`, `days_ago`, `count`, `short_hash`, `enum_label`, `strip_html`, `split_clauses`, `count_from_phrase`, `first_sentence`, `sort_by` (with `by`) |
   | `$group` | items grouped by an id prefix (`by`, `prefix_map`, `other`), each group as `{title, count, items}` |
   | `$key`, `$object`, `$concat`, `$merge`, `$join` | the item's key, and lists, objects and strings built from bindings |
   | `$inline`, `$entries`, `$cite` | a sourced value, an unknown or a cite (grounding's shapes, ADR-P13) as inline runs or `entry_line`/`unknown` blocks (V4); `text`, `note` and `highlight` beside them are templates read in each entry, so a spec composes its agent's own shapes, such as a listed price, as data |

   A spec may carry `labels`, its own words for its agent's enum values; the runtime's label table holds only the runtime's own values (grounding's unknown reasons and claim labels, freshness, a field's complete or missing), and anything else is humanized.

   The load check refuses what the shell cannot render. Where a block goes, a spec writes an object with a literal `type` from the block vocabulary, or an operator that yields blocks (`$each`, `$group`, `$if`, `$concat`, `$entries`); a bare value binding, an inline run or an object with no literal `type` there is refused. A `type` is always a literal, never a binding, so content never picks one. A typed object may only use the fields its type has and must name the ones it needs. The vocabulary (`views/spec.py` `FIELDS`) is the shell's: a test parses `web/src/app/views/document/types.ts` and compares every type, field and required flag. Modifiers are type-checked too (`other`, `by` only beside `$fmt: sort_by`, `ref: true`, `stack`, `sep`).

   A binding that reaches nothing is absent: an object key is dropped, a list item is dropped, and a typed object that lacks a field it cannot render without is dropped whole, never sent half filled; so is one whose title, text or rows are empty. A number bound where the shell reads text is written as text; any other value there leaves the field out. Only blocks of the vocabulary leave the expander. Every text stays plain text.

4. **V4, artifact cites resolve on the server.** A pointer-only entry (`{cite: {artifact, path}}`, with at most a kind or label beside it) is resolved against the version it names, from the same owner's store. The entry found there is inlined, marked "from <kind>" (`entry_line.from_artifact` in a block), and its chip opens that output at that version and pointer while its hover shows the quote. One that cannot be resolved (the version or the path is not there, the owner is another, the path is not a string), that leads back to a cite already followed (a cycle), or that is more than four hops away, is a link "see <ref>", never a blank and never an error. Quotes pass through `strip_html`, since fetched pages leave markup in them.

   The expander is total: no content, however drifted, makes it raise, so an artifact read never fails because of its document. A test replaces every node of both matrix runs' content, and of the profiles behind them, with odd values (null, numbers, booleans, empty strings, lists, objects, broken cites, cycles) and checks that each document holds only what the shell renders; an HTTP test reads drifted versions and never gets a 500.

5. **V5, the server expands only what the spec binds** (the build's choice). Every top-level key of the content the spec does not name is listed, by pointer, in one closing `other_fields` block. The shell renders those sub-trees with its generic expander under a collapsed "Other fields" section, each with a Raw JSON hint. So a key a model invents still shows, and the shape testers are written once, in the shell, not again in Python. A key counts as bound when any pointer the spec evaluates starts there; `$first` binds every alternative it names, used or not. That is a trade-off, kept as documented: in `matrix.json`, `#/columns` is not shown when `#/dimensions` exists and is not listed in `other_fields` either, since the spec chose `dimensions` over it; the maintainer confirms V5. The shell's leaf-coverage test holds the unbound values to the same guarantee as the generic view: each leaf changed alone, the server's blocks unchanged, its sentinel must appear.

6. **V6, specs bind by the kind's local name** (decision 45). The index (`views/index.py`) looks up a kind's own full name first, then its local name (the part after the first dot), so `research_agent.matrix` reads with `research.matrix`'s view and `patent_agent.*` will read with `patent.*`'s. When only the local name matches and the loaded agents bind it to different specs, the first in sorted kind order is taken, never the load order. `$read` matches a read's kind by local name too.

7. **V7, `views/` is outside the definition hash** (decision 45), like `tests/`. A view changes how an output reads, never how a run executes, so editing one never stops a run from resuming (`definition_changed`). The exclusion covers view specs and nothing else: the loader refuses `views_folder_invalid` for any file in the top-level `views/` that is not a valid view spec (a `.md` brief, a `.py` helper, anything else), and for any instruction, Task brief or phrase file the definition names under `views/`; an import from `views/` cannot reach a module, since none may be there. The hash leaves out only the `.json` files of a top-level `views/`, so a stray file there would still be hashed, and a `views/` folder anywhere else is hashed whole. Naming a view (`view=` in `agent.py`) is a change to the definition, like any edit of its code.

8. **V8, no spec, no document.** A kind with no spec gets no `document`, and the shell's generic expander reads the content, as before. An old server that sends none works the same way.

## Interface

```python
# runtime/artifacts/types.py
@dataclass(frozen=True)
class ArtifactKind:
    ...
    view: str | None = None          # "views/<name>.json", under the declaring folder

# runtime/views
VIEW_SCHEMA; spec_refusals(spec) -> tuple[str, ...]
expand(spec, content, *, reads, resolve, citations, today) -> Document(title, blocks)
ViewIndex(specs)(kind) -> ViewSpec | None

# interfaces/http/reads.py
reads_router(..., views: Callable[[str], ViewSpec | None] | None = None)
```

`GET /api/v1/artifacts/{ref}` adds, when the kind has a view: `document` (blocks, ending with `{"type": "other_fields", "pointers": [...]}` when keys are unbound) and `document_title`. The extension API is 3.5 (the trailing field `ArtifactKind.view`).

## Alternatives considered

1. **Expand in the shell (TypeScript).** No server change and no Python expander. Rejected by decision 45: an artifact cite would need the browser to fetch every profile version a matrix names, goldens would need a browser, and `aksha show --pretty` could not print the same document.
2. **Expand everything on the server, generic fallback included.** One renderer path, but the shell's shape testers (about 800 lines, proven by a leaf-coverage test) would be written again in Python and drift. V5 sends the unbound keys back to the one expander instead.
3. **Hand-written React views per kind.** Fastest per kind; breaks "agents are data". Kept only for the two hardest blocks (`state_grid`, `diff_summary`), which any spec may use.
4. **Views inside the definition hash.** Simpler to explain, but a copy fix in a view would block every open run from resuming. Rejected by decision 45.
5. **Model-written or template Markdown.** Not deterministic, or loses chips, pills and per-field links. Not the primary view.

## Consequences

- An agent author adds a JSON file and one `view=` line; no shell code. A spec that names a formatter, operator or block type that does not exist is refused at load, before any run.
- A matrix whose entries point into profiles reads with the values in place: on the Sol run, all 21 pointer entries resolve and the document holds no "see <ref>" link.
- The server reads the reads and the cited versions on each artifact read: one cached version read per distinct ref per request.
- Naming the first view moved Research's definition hash once (one line of `agent.py`), and with it `research_agent`'s, whose hash covers the Research package it imports. The API bump to 3.5 moves every hash by its version string, as at every bump, so the Research move adds nothing on top of it. A moved hash has three effects, the same as in ADR-P05 B3: a run left open under the old hash ends `definition_changed` at recovery instead of resuming; a new run reuses no artifact made under the old hash (cross-run reuse, ADR-P04 R1); and an approval bound to the old hash does not carry over. Later edits to the specs in `views/` move nothing.

## Amendments from the build (1 Dec 2026, Proposed)

1. B1, the first spec is `research.matrix` (`src/aksha/agents/research/views/matrix.json`): a muted caption (the content's `note`, else "Prices as listed, never converted or averaged."), a stat strip (companies, pages, resolved), and a table with a sticky Company column (name with its chip, alias pills, a "merged" pill with the merge quote's chip, a "price conflict" pill with a chip to each conflict), Prices (stacked entries with item and terms, or basis, and any price note), then one column per dimension, headed by the content's `dimensions` names, else the scope it read, else the humanized id. Rows link to the profile version the matrix read. Goldens for the fake and the Sol run are in `web/src/test/fixtures/views/` and are read by both the pytest goldens and the shell's tests.
2. B2, the operators `$key`, `$object`, `$concat`, `$merge`, `$inline`, `$entries` and `$cite` were added to the design's seven to build a table's columns and cells from data; each is from the fixed list the loader checks, so a spec is still data only.
3. B3, `enum_label` on the server knows only the runtime's own values (unknown reasons, a claim's label, a field's complete or missing, freshness) and humanizes any other, unless the spec's `labels` gives its own words; `matrix.json` gives `vendor_claim`. The shell's `labels.ts` keeps the larger table with tones and glyphs. A claim label other than `fact` or `inference` is shown with the warn tone. The agent-terms guard now matches a term inside a `snake_case` name too, and lists `counsel` and `instruction_like`, so an agent's enum value in a runtime table is caught.
4. B4, after the review of the first build (1 Dec 2026): the listed-price shape left the runtime; `matrix.json` composes the price line (currency, number and per; item, terms or basis as a note; the number marked in the quote) with `$join`, `$if` and the `text`, `note` and `highlight` templates, and its golden documents are unchanged. A group's items carry their pointers with them instead of in a table keyed by object identity, which a later list could reuse. The shell's `AbsenceBlock.patent` field is renamed `not_new`, so the shared vocabulary holds no agent word.
