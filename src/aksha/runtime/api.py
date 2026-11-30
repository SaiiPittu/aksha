"""The extension API: the only runtime module agents and extensions import (ADR-P20 D2).

``API_VERSION`` is ``major.minor``. Adding a name bumps the minor version; removing or
changing one bumps the major. ``tests/architecture/api_surface.json`` pins every name and
signature below, so a change here is always a deliberate version bump.

What an agent or extension declares, grouped by the primitive that owns it:

1. Definitions (P20): ``Agent``, ``Extension``, ``Projection``; a definition's contract
   (P32): ``Milestone``.
2. Events and projections (P01): ``Event``, ``NewEvent``, ``EventTypeSpec``, ``Reducer``,
   ``LogView``, ``ArtifactsView``. An extension's own event types are declared data,
   ``Extension.event_types``; the loader registers them, so there is no register call.
3. Tasks (P15): ``Task``, ``Read``, ``KeySource``, ``source_keys``, ``artifact_keys``,
   ``FromField``, ``from_field``, ``Check``, ``CheckResult``; what a completion check
   reads: ``TaskView``, ``InstanceRef``, ``InstanceStatus``.
4. Artifacts (P04): ``ArtifactKind``, ``RelationKind``, ``SaveRequest``, and what a save
   names: ``ArtifactRef``, ``InputRef``, ``RelationRequest``, ``Excerpt``, ``SELF``; what
   a read tool reads them through: ``ArtifactReader`` and its ``ArtifactSnapshot``
   (ADR-P09 D3). Ended runs (P01): ``ended_runs`` and ``RunEnded``.
5. Tools (P10): ``ToolSpec``, ``ToolDecl``, ``ToolUse``, ``ToolBody``, ``RetryPolicy``,
   ``EffectClass``; what a body sees and returns: ``ToolContext``, ``ToolOutcome``, ``Ok``,
   ``Err``; ``observe_time``, the date a body counts to as a recorded read (P25). A tool
   spec's parts owned elsewhere: ``EffectSpec`` (P03), ``ApprovalRule`` (P17),
   ``SandboxNeeds``, ``SandboxPolicy``, ``ExecLimits`` and ``TreeManifest`` (P12).
   What a body's handles answer: ``ExecOutcome`` (``ToolContext.exec``, P12),
   ``HttpResponse`` and ``EgressRefused`` (``ToolContext.http``, P26).
6. Stop policies (P16): ``StopPolicyOptIn``, ``Goal``, ``Plan``, ``ForcedTool``,
   ``TodoReminder``, ``Recite`` (and ``RECITATION``, the fence line above a recitation).
   Interrupts (P17): ``DeclaredInterrupt``, and ``AnswerSave`` with its completion check
   ``chosen_by_person``: a choice whose options code builds and whose answer the runtime
   saves (the person chooses; the model never writes the choice).
7. Models (P07): ``ModelAlias``, ``ModelClass``, ``ModelAdapterSpec``; what an alias
   declares: ``FieldSpec``, ``QuestionSpec``, ``ConfidenceThresholds``; what a rule-based
   fake adapter reads and returns: ``ModelCapabilities``, ``ExtractionRequest``,
   ``ExtractionResult``, ``FieldAnswer``, ``SpanRef``, ``ClassificationRequest``,
   ``ClassificationResult``, ``ClassAnswer``, ``GenerationRequest``, ``GenerationResult``,
   ``Message``, ``ToolCall``, ``Usage``; the bases ``RuleExtractionModel``,
   ``RuleClassificationModel``, ``RuleGenerationModel``; and the fixed-point helpers
   ``ppm``, ``distribution_ppm``, ``decimal_string``.
8. Limits and context (P14, P08): ``Budget``, ``Limits``, ``Backoff``, ``ContextPolicy``,
   ``SummaryPolicy``, ``ResumePolicy``.
9. Grounding (P13): ``SpanDraft`` (what a read tool's ``Ok`` asks the runtime to mint),
   ``RecordReader`` and ``ReturnedText`` (the reader a body reads records through, and
   what it returns),
   ``CitePolicy`` (an artifact kind's per-field cite rules), ``Unknown`` and
   ``maybe_unknown`` (an explicit unknown and the schema of a field that may hold one),
   ``where_part`` and ``part_version`` (a read of some rows of a table, versioned by
   exactly those rows, so a change to other rows moves nothing built on it); a record's
   structure, never its meaning: ``sniff_format``, ``segment`` and ``Segment``,
   ``read_rows`` with ``Rows`` and ``Row``, ``visible``, ``parse_date``, ``find_dates`` and
   ``FORMATS``. Fast-class calls from a body (P07 G1): ``ToolModels`` (``ToolContext.models``),
   ``Judgement``, ``passage_id`` and ``span_draft``. Reading a record of unknown kind
   (P07 G3): ``DocumentKind``, ``DocumentReading``, ``OTHER_KIND``, ``decide_kind``,
   ``document_preview``, ``kind_question``, ``read_document``, ``record_sections`` and
   ``section_heading``;
   ``instruction_text`` and ``INSTRUCTION_FLAG`` (P08), the fixed instruction-pattern
   check a result is flagged by.
10. Other contributions: ``VersionedSourceSpec`` (P05), ``SandboxBackendSpec`` and
   ``EnvironmentSpec`` (P12, P28), ``SystemOfRecordSpec`` (P03), ``EgressPolicy`` (P26);
   what a contributed system of record implements, answers and raises: ``SystemOfRecord``,
   ``SystemReceipt`` and ``TransientEffectError`` (a failure worth retrying, matched to
   the tool's ``retry_on``; P03).
11. External record state (P29): ``ExternalRecord`` and ``external_records``, the outside
   records an owner's effects created or revised, with the freshness of each one's source.
12. Invalidation modes (decision 38): ``InvalidationMode`` (``Agent.invalidation``) and
   ``EditSpec`` (``ToolSpec.edits``, the record a tool edits or overwrites, checked at
   edit time from ``edit_guard`` up). Citation keying (ADR-P05 M2): ``InvalidationKeys``
   (``Agent.invalidation_keys``: ``reads`` or ``citations``); an absence or coverage claim
   is plain content (``{"absence": {"statement", "scope"}}``, ADR-P13 M1).
13. The web (P26 A3): ``web_search_tool``, the generic ``web_search`` tool any agent may
   list; ``fetch_url_spec``, the generic ``fetch_url`` tool's spec, and what an agent's own
   ``fetch_url`` body reads a page through: ``fetch_text`` (the page as a returned text,
   or the ``Err`` the model reads), ``FetchedText``, ``page_read`` (its lineage read),
   ``WEB_SOURCE``, ``WEB_EGRESS`` and ``web_record_id``; ``fetch_url_tool``, the generic
   ``fetch_url`` with its body, which shows a page as ``read_document`` shows an input.
14. The harness's input and common tools (P10 T1, T2): ``input_tools`` and
   ``InputReading`` (``list_inputs``, ``read_document``, ``search_inputs`` over an agent's
   versioned source), ``INPUT_TOOLS`` (their names), ``read_view`` (the view
   ``read_document`` returns, over any returned text), ``todo_tool`` and ``think_tool``;
   ``OfflineReaders``, an agent's offline fast readers run in process by a rule-based
   model over a text its request carries.
15. The harness's form tools (P10 F1): ``form_tools`` and ``FormSpec`` (``read_form`` and
   ``fill_form`` over an agent's blank forms, its form kind declared as data),
   ``FORM_TOOLS`` (their names), ``form_kind`` (the kind ``fill_form`` saves into, its
   counts recomputed on every save, for the agent to declare) and ``form_counts`` (a
   filled form's counts per status, what that kind's ``compute`` writes).
"""

from __future__ import annotations

from aksha.runtime.artifacts.ports import ArtifactReader
from aksha.runtime.artifacts.types import (
    SELF,
    ArtifactKind,
    ArtifactRef,
    ArtifactSnapshot,
    Excerpt,
    InputRef,
    RelationKind,
    RelationRequest,
    SaveRequest,
)
from aksha.runtime.budgets.types import Backoff, Budget, Limits
from aksha.runtime.context.assembly import RECITATION
from aksha.runtime.context.reentry import INSTRUCTION_FLAG, instruction_text
from aksha.runtime.context.types import ContextPolicy, ResumePolicy, SummaryPolicy
from aksha.runtime.definitions.types import Agent, Extension, Milestone, Projection
from aksha.runtime.definitions.versions import API_VERSION
from aksha.runtime.egress.errors import EgressRefused
from aksha.runtime.egress.ports import HttpResponse
from aksha.runtime.egress.types import EgressPolicy
from aksha.runtime.events.catalogue import EventTypeSpec
from aksha.runtime.events.envelope import Event, NewEvent
from aksha.runtime.forms.tools import (
    FORM_TOOLS,
    FormSpec,
    form_counts,
    form_kind,
    form_name,
    form_tools,
)
from aksha.runtime.grounding.parts import part_version, where_part
from aksha.runtime.grounding.ports import RecordReader
from aksha.runtime.grounding.segment import (
    FORMATS,
    Row,
    Rows,
    Segment,
    find_dates,
    parse_date,
    read_rows,
    segment,
    sniff_format,
    visible,
)
from aksha.runtime.grounding.types import (
    CitePolicy,
    ReturnedText,
    SpanDraft,
    Unknown,
    maybe_unknown,
)
from aksha.runtime.inputs.tools import INPUT_TOOLS, InputReading, input_tools, read_view
from aksha.runtime.interrupts.types import AnswerSave, ApprovalRule, DeclaredInterrupt
from aksha.runtime.invalidation.keying import InvalidationKeys
from aksha.runtime.invalidation.modes import InvalidationMode
from aksha.runtime.invalidation.types import VersionedSourceSpec
from aksha.runtime.models.calls import passage_id, span_draft
from aksha.runtime.models.documents import (
    OTHER_KIND,
    DocumentKind,
    DocumentReading,
    decide_kind,
    document_preview,
    kind_question,
    read_document,
    record_sections,
    section_heading,
)
from aksha.runtime.models.fixed import decimal_string, distribution_ppm, ppm
from aksha.runtime.models.offline import OfflineReaders
from aksha.runtime.models.rules import (
    RuleClassificationModel,
    RuleExtractionModel,
    RuleGenerationModel,
)
from aksha.runtime.models.types import (
    ClassAnswer,
    ClassificationRequest,
    ClassificationResult,
    ConfidenceThresholds,
    ExtractionRequest,
    ExtractionResult,
    FieldAnswer,
    FieldSpec,
    GenerationRequest,
    GenerationResult,
    Judgement,
    Message,
    ModelAdapterSpec,
    ModelAlias,
    ModelCapabilities,
    ModelClass,
    QuestionSpec,
    SpanRef,
    ToolCall,
    Usage,
)
from aksha.runtime.outbox.errors import TransientEffectError
from aksha.runtime.outbox.ports import SystemOfRecord
from aksha.runtime.outbox.records import ExternalRecord, external_records
from aksha.runtime.outbox.types import EffectSpec, SystemOfRecordSpec, SystemReceipt
from aksha.runtime.projections.ports import Reducer
from aksha.runtime.projections.runs import RunEnded, ended_runs
from aksha.runtime.projections.view import ArtifactsView, LogView
from aksha.runtime.sandbox.exec import ExecOutcome
from aksha.runtime.sandbox.types import (
    EnvironmentSpec,
    SandboxBackendSpec,
    SandboxNeeds,
    SandboxPolicy,
    TreeManifest,
)
from aksha.runtime.sandbox.types import Limits as ExecLimits
from aksha.runtime.stop_policy.types import (
    ForcedTool,
    Goal,
    Plan,
    Recite,
    StopPolicyOptIn,
    TodoReminder,
)
from aksha.runtime.tasks.choices import chosen_by_person
from aksha.runtime.tasks.types import (
    Check,
    CheckResult,
    FromField,
    InstanceRef,
    InstanceStatus,
    KeySource,
    Read,
    Task,
    artifact_keys,
    from_field,
    source_keys,
)
from aksha.runtime.tasks.view import TaskView
from aksha.runtime.timers.clock import observe_time
from aksha.runtime.tools.common import think_tool, todo_tool
from aksha.runtime.tools.ports import ToolModels
from aksha.runtime.tools.types import (
    EditSpec,
    EffectClass,
    Err,
    Ok,
    RetryPolicy,
    ToolBody,
    ToolContext,
    ToolDecl,
    ToolOutcome,
    ToolSpec,
    ToolUse,
)
from aksha.runtime.web.attempt import FetchedText
from aksha.runtime.web.tools import (
    fetch_text,
    fetch_url_spec,
    fetch_url_tool,
    page_read,
    web_search_tool,
)
from aksha.runtime.web.types import WEB_EGRESS, WEB_SOURCE, web_record_id

__all__ = [
    "API_VERSION",
    "FORMATS",
    "FORM_TOOLS",
    "INPUT_TOOLS",
    "INSTRUCTION_FLAG",
    "OTHER_KIND",
    "RECITATION",
    "SELF",
    "WEB_EGRESS",
    "WEB_SOURCE",
    "Agent",
    "AnswerSave",
    "ApprovalRule",
    "ArtifactKind",
    "ArtifactReader",
    "ArtifactRef",
    "ArtifactSnapshot",
    "ArtifactsView",
    "Backoff",
    "Budget",
    "Check",
    "CheckResult",
    "CitePolicy",
    "ClassAnswer",
    "ClassificationRequest",
    "ClassificationResult",
    "ConfidenceThresholds",
    "ContextPolicy",
    "DeclaredInterrupt",
    "DocumentKind",
    "DocumentReading",
    "EditSpec",
    "EffectClass",
    "EffectSpec",
    "EgressPolicy",
    "EgressRefused",
    "EnvironmentSpec",
    "Err",
    "Event",
    "EventTypeSpec",
    "Excerpt",
    "ExecLimits",
    "ExecOutcome",
    "Extension",
    "ExternalRecord",
    "ExtractionRequest",
    "ExtractionResult",
    "FetchedText",
    "FieldAnswer",
    "FieldSpec",
    "ForcedTool",
    "FormSpec",
    "FromField",
    "GenerationRequest",
    "GenerationResult",
    "Goal",
    "HttpResponse",
    "InputReading",
    "InputRef",
    "InstanceRef",
    "InstanceStatus",
    "InvalidationKeys",
    "InvalidationMode",
    "Judgement",
    "KeySource",
    "Limits",
    "LogView",
    "Message",
    "Milestone",
    "ModelAdapterSpec",
    "ModelAlias",
    "ModelCapabilities",
    "ModelClass",
    "NewEvent",
    "OfflineReaders",
    "Ok",
    "Plan",
    "Projection",
    "QuestionSpec",
    "Read",
    "Recite",
    "RecordReader",
    "Reducer",
    "RelationKind",
    "RelationRequest",
    "ResumePolicy",
    "RetryPolicy",
    "ReturnedText",
    "Row",
    "Rows",
    "RuleClassificationModel",
    "RuleExtractionModel",
    "RuleGenerationModel",
    "RunEnded",
    "SandboxBackendSpec",
    "SandboxNeeds",
    "SandboxPolicy",
    "SaveRequest",
    "Segment",
    "SpanDraft",
    "SpanRef",
    "StopPolicyOptIn",
    "SummaryPolicy",
    "SystemOfRecord",
    "SystemOfRecordSpec",
    "SystemReceipt",
    "Task",
    "TaskView",
    "TodoReminder",
    "ToolBody",
    "ToolCall",
    "ToolContext",
    "ToolDecl",
    "ToolModels",
    "ToolOutcome",
    "ToolSpec",
    "ToolUse",
    "TransientEffectError",
    "TreeManifest",
    "Unknown",
    "Usage",
    "VersionedSourceSpec",
    "artifact_keys",
    "chosen_by_person",
    "decide_kind",
    "decimal_string",
    "distribution_ppm",
    "document_preview",
    "ended_runs",
    "external_records",
    "fetch_text",
    "fetch_url_spec",
    "fetch_url_tool",
    "find_dates",
    "form_counts",
    "form_kind",
    "form_name",
    "form_tools",
    "from_field",
    "input_tools",
    "instruction_text",
    "kind_question",
    "maybe_unknown",
    "observe_time",
    "page_read",
    "parse_date",
    "part_version",
    "passage_id",
    "ppm",
    "read_document",
    "read_rows",
    "read_view",
    "record_sections",
    "section_heading",
    "segment",
    "sniff_format",
    "source_keys",
    "span_draft",
    "think_tool",
    "todo_tool",
    "visible",
    "web_record_id",
    "web_search_tool",
    "where_part",
]
