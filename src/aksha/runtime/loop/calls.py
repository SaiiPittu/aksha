"""One turn's call positions (ADR-P06 D5): the gate, then the durable step executor, in order.

:func:`run_calls` runs the calls of one model reply one at a time, in the order the model
listed them. For each position ``tNN/cMM``:

1. A position already recorded returns its recorded outcome: nothing is checked or run
   again (a resumed turn).
2. Once an earlier position signalled (a ``finish``, a question, an approval request or a
   ``budget_exhausted`` refusal), the position is recorded ``skipped`` with
   ``after_<signal>`` and its body never runs, so nothing happens after the run has asked
   a person something.
3. Otherwise the policy gate checks the call against the log as it stood before the
   position started (so a resumed position is judged as it was). A refusal is recorded as
   the step's one fact. An allow runs along its route:

   =========  ================================================================
   Route      What runs
   =========  ================================================================
   dispatch   the body (read, store and exec tools) with the attempt's record
              reader, its HTTP client and, for an exec tool, its exec API
              (``loop.tier``: egress decisions and exec records go on the step,
              and an exec step is its own kill boundary), an artifact reader over
              its ``reads_kinds`` as the log stood before the step (ADR-P09 D3),
              the reads it declares (``Ok.reads``; an edit of a declared target
              is first checked by ``invalidation.guard`` when the agent opted in,
              decision 38), its saves through the one save
              path with what they confirm (``invalidation.saving``: a diff review
              for a rebuilt human-reviewed version, revocations and review voids,
              ADR-P05 D1, D9), the capped model view, and its span drafts minted
              over the texts the reader returned (ADR-P13 D1)
   reserved   ``finish`` (signal ``finish``), ``ask`` (``interrupt.raised``) or
              ``spawn_subagent`` (``child.spawned``, ADR-P32 stage 9)
   approval   a granted approval of this exact action runs it through the
              outbox; otherwise ``approval.requested`` and its interrupt
   outbox     the effect through the outbox and its idempotency key
   model      not built: the model reads ``route_not_built``
   =========  ================================================================

Every write goes through the executor: this module holds no store handle of its own
beyond reading the log, and appends nothing.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import replace
from typing import Any

from aksha.runtime.artifacts.errors import SaveRefused
from aksha.runtime.artifacts.lineage import reads_to_record
from aksha.runtime.artifacts.types import (
    ArtifactVersion,
    InputRef,
    Origin,
    SaveRequest,
    WriterId,
)
from aksha.runtime.budgets.limits import attempt_number
from aksha.runtime.budgets.meter import meter
from aksha.runtime.budgets.types import Backoff
from aksha.runtime.context.reentry import INSTRUCTION_FLAG
from aksha.runtime.context.turns import SPANS_FIELD, as_of
from aksha.runtime.controllers.children import (
    CODE_TASK,
    FIRST_MESSAGE,
    child,
    spawn_name,
    spawned_fact,
)
from aksha.runtime.controllers.children import Origin as SpawnOrigin
from aksha.runtime.definitions.names import resolve_kind
from aksha.runtime.events.envelope import NewEvent
from aksha.runtime.execution.ids import highest
from aksha.runtime.execution.ports import DurableStepExecutor
from aksha.runtime.execution.types import Deadline, StepId, StepOutput, StepPolicy, StepResult
from aksha.runtime.finalization.reserve import held_back_for
from aksha.runtime.grounding.errors import MintRefused
from aksha.runtime.grounding.reading import AttemptReader
from aksha.runtime.grounding.spans import mint_for_result, span_index
from aksha.runtime.grounding.types import ReturnedText
from aksha.runtime.interrupts.approvals import (
    ApprovalTool,
    approval_signature,
    approvals,
    build_body,
    request_approval,
)
from aksha.runtime.interrupts.raising import ask_request, raised
from aksha.runtime.interrupts.types import Refusal
from aksha.runtime.invalidation.guard import edit_refusal
from aksha.runtime.invalidation.modes import guards_edits, run_mode, tracks_versions
from aksha.runtime.invalidation.reading import ViewArtifactReader
from aksha.runtime.invalidation.saving import save_origin, step_confirmations
from aksha.runtime.loop.classify import position_outcome
from aksha.runtime.loop.tier import (
    HttpFor,
    exec_for,
    http_for,
    run_session,
    web_for,
    with_records,
)
from aksha.runtime.loop.types import SIGNAL_FIELD, LoopSetup, PositionOutcome, Signal, skip_code
from aksha.runtime.models.calls import MODEL_CALLS_FIELD, ToolModelCalls
from aksha.runtime.models.types import ToolCall as ReplyCall
from aksha.runtime.policy.events import args_hash, decision_event
from aksha.runtime.policy.gate import check
from aksha.runtime.policy.types import Allow, GateInput, StopPolicyNarrowing
from aksha.runtime.projections.view import LogView
from aksha.runtime.sandbox.exec import BoxedExec, ExecUnit
from aksha.runtime.storage.rows import ArtifactRow
from aksha.runtime.tasks.choices import ANSWER_ONLY, ASK_FIRST, NOTHING_TO_CHOOSE
from aksha.runtime.tasks.keys import KEY_INVALID, keys_of
from aksha.runtime.tasks.types import InstanceRef
from aksha.runtime.timers.clock import recorded_date
from aksha.runtime.timers.facts import scheduled
from aksha.runtime.timers.freshness import recheck_timers
from aksha.runtime.timers.reads import TimeReads
from aksha.runtime.timers.types import ApprovalRef, TimerSet
from aksha.runtime.tools.bodies import call_body
from aksha.runtime.tools.loader_added import SPAWN_TOOL
from aksha.runtime.tools.results import VIEW_FIELD, render_result, view_json
from aksha.runtime.tools.types import Err, Ok, ToolCall, ToolContext, ToolOutcome, ToolSpec

ROUTE_NOT_BUILT = "route_not_built"
"""The code of an allowed call whose route the loop does not run yet (``model``)."""

STORE_UNAVAILABLE = "store_unavailable"
"""The code of a save asked for when the loop was given no artifact store."""

SAVE_NOT_ALLOWED = "class_violation"
"""The code of a save returned by a tool whose effect class may not save."""

KEY_NOT_OWN = "key_not_own"
"""The code of a keyed instance's save under a key its key source gives a sibling."""

SAVING_EFFECTS = frozenset({"store", "exec"})
"""The effect classes whose bodies may ask for saves (ADR-P10)."""

NEVER_RETRIED = frozenset({"egress_refused"})
"""Codes no retry policy retries: a refused destination is refused again (ADR-P26 D4)."""

POINT_UNKNOWN = "point_unknown"
"""The code of an ``ask`` naming a person point its actor does not declare (ADR-P32 T10)."""

SUBAGENT_UNKNOWN = "subagent_unknown"
"""The code of a ``spawn_subagent`` naming no subagent this definition declares."""

UNRECORDED_DEFINITION = "unrecorded"
"""The definition hash an approval body names when neither the loop nor the run has one."""


def tool_policy(spec: ToolSpec) -> StepPolicy:
    """The step policy of a dispatched call of ``spec``: its timeout, retries and backoff."""
    retry = spec.retry
    delays = retry.backoff_ms or (0,)
    base = delays[0]
    factor = max(1, delays[1] // base) if len(delays) > 1 and base > 0 else 2
    return StepPolicy(
        timeout_ms=retry.timeout_ms,
        max_retries=retry.max_retries,
        retry_on=retry.retry_on - NEVER_RETRIED,
        backoff=Backoff(base_ms=base, factor=factor, cap_ms=max(delays)),
    )


def _outcome(position: int, tool: str, result: StepResult) -> PositionOutcome:
    payload: dict[str, Any] = {"outcome": result.outcome, "code": result.code}
    if result.value is not None:
        payload["value"] = result.value
    return position_outcome(position, tool, payload)


FLAGS_FIELD = "flags"
"""The recorded value's field re-entry reads a tool result's flags from (decision 36)."""


def _flagged(data: Mapping[str, Any]) -> bool:
    flags = data.get(FLAGS_FIELD)
    return isinstance(flags, (list, tuple)) and INSTRUCTION_FLAG in flags


def _shown(
    outcome: ToolOutcome,
    cap: int,
    *,
    signal: Signal | None = None,
    events: tuple[NewEvent, ...] = (),
    extra: Mapping[str, Any] | None = None,
) -> StepOutput:
    """A step output whose recorded value is the capped view of ``outcome`` (ADR-P10 D7).

    A result whose data flags instruction-like text (``data["flags"]`` holding
    ``INSTRUCTION_FLAG``, as a ``recall`` of a record citing such a source does) keeps the
    flag on the recorded value, where re-entry's taint check reads it (decision 36): the
    rendered view alone may hold no instruction-like text.
    """
    value: dict[str, Any] = {VIEW_FIELD: view_json(render_result(outcome, cap)), **(extra or {})}
    if signal is not None:
        value[SIGNAL_FIELD] = signal
    if isinstance(outcome.result, Ok) and _flagged(outcome.result.data):
        value[FLAGS_FIELD] = [INSTRUCTION_FLAG]
    if isinstance(outcome.result, Err):
        return StepOutput(value, outcome="error", code=outcome.result.code, events=events)
    return StepOutput(value, events=events)


def run_calls(
    setup: LoopSetup,
    executor: DurableStepExecutor,
    ref: InstanceRef,
    turn: int,
    calls: tuple[ReplyCall, ...],
    narrowing: StopPolicyNarrowing,
) -> tuple[PositionOutcome, ...]:
    """Run (or replay) every call position of one reply, in listed order (module doc)."""
    out: list[PositionOutcome] = []
    signal: Signal | None = None
    for n, call in enumerate(calls, start=1):
        step = StepId(ref.run, ref.instance, turn=turn, call=n)
        if signal is not None:
            out.append(_outcome(n, call.name, executor.skip(step, "tool", call.name,
                                                            skip_code(signal))))  # fmt: skip
            continue
        position = run_position(
            setup, executor, ref, step, ToolCall(call.name, call.arguments, n), narrowing
        )
        out.append(position)
        signal = position.signal
    return tuple(out)


def _started(view: LogView, run: str) -> Mapping[str, Any]:
    for e in view.events:
        if e.run == run and e.type == "run.started":
            return e.payload
    return {}


def run_position(
    setup: LoopSetup,
    executor: DurableStepExecutor,
    ref: InstanceRef,
    step: StepId,
    call: ToolCall,
    narrowing: StopPolicyNarrowing,
) -> PositionOutcome:
    """Run (or replay) one call position through the gate and the executor (module doc)."""
    n = call.position
    found = executor.recorded(step)
    if found is not None:
        return _outcome(n, call.name, found)
    view = as_of(setup.view(), step)
    started = _started(view, ref.run)
    gate = GateInput(
        call=call,
        agent=setup.agent,
        task=setup.task(ref, view),
        ceiling=setup.permissions(),
        narrowing=narrowing,
        meter=held_back_for(
            view, setup.control().finalizers(), ref.run, meter(view, ref.run)
        ).reading(),
        sources=setup.sources,
        sandbox=setup.sandbox,
        headless=bool(started.get("headless", False)),
    )
    decision = check(gate, setup.registry)
    if not isinstance(decision, Allow):
        event = decision_event(decision, call, run=ref.run, instance=ref.instance, step=str(step))
        return _outcome(n, call.name, executor.refuse(step, event))
    decl = setup.registry.get(call.name)
    spec = decl.spec
    extra = {"position": n, "route": decision.route, "counted": decision.counted}
    policy = tool_policy(spec)
    hashed = args_hash(call.arguments)
    cap = setup.policy().result_cap_chars

    def record(
        work: Callable[[Deadline], StepOutput], unit: ExecUnit | None = None
    ) -> PositionOutcome:
        def timed(deadline: Deadline) -> StepOutput:
            return work(deadline)

        result = executor.step(step, "tool", call.name, hashed, timed, policy, extra=extra,
                               unit=unit)  # fmt: skip
        return _outcome(n, call.name, result)

    if decision.route == "dispatch":
        args = call.arguments
        attempt = attempt_number(view, str(step))
        run_date = recorded_date(view, ref.run)
        unit = ExecUnit() if spec.effect == "exec" else None

        kinds = frozenset(resolve_kind(k, spec.owner) for k in spec.reads_kinds)
        versions = ViewArtifactReader(view, kinds, setup.blobs) if kinds else None

        def ctx(
            reader: AttemptReader,
            http: HttpFor,
            exe: BoxedExec | None,
            dates: TimeReads,
            models: ToolModelCalls,
        ) -> ToolContext:
            return ToolContext(setup.owner, setup.agent.name, ref.task_path, ref.key, str(step),
                               attempt, reader, run_date, http, exe, dates, versions,
                               models if spec.model_aliases else None,
                               web=web_for(setup, spec, reader, http),
                               environment=setup.tier.inputs_environment)  # fmt: skip

        guarded = spec.edits is not None and guards_edits(run_mode(view, ref.run))

        def dispatched(
            body: Callable[[ToolContext], ToolOutcome], deadline: Deadline
        ) -> StepOutput:
            # An edit is checked first, inside the step, so a resumed step keeps its answer.
            if guarded and spec.edits is not None:
                refused = edit_refusal(setup.view(), setup.reader, tool=spec.name,
                                       edit=spec.edits, args=args, run=ref.run,
                                       instance=ref.instance)  # fmt: skip
                if refused is not None:
                    return _shown(ToolOutcome(refused), cap)
            # Each attempt reads through a fresh reader (its drafts are minted over what it
            # returned), records its dates in a fresh time-read collector (its dates are the
            # reads it made), and reaches the network and the sandbox through its own handles.
            reader = AttemptReader(setup.reader)
            dates = TimeReads()
            http = http_for(setup, spec)
            exe = None
            if unit is not None:
                session = run_session(view, setup.owner, ref.run)
                exe = exec_for(setup, spec, str(step), attempt, unit, session)
            models = ToolModelCalls(setup.table, spec.model_aliases, spec.name, setup.owner,
                                    setup.agent.name, setup.definition_hash or "",
                                    setup.answers.of_run(setup.owner, ref.run),
                                    setup.answers.lock, deadline)  # fmt: skip
            outcome = body(ctx(reader, http, exe, dates, models))
            extra = (*dates.reads, *models.reads)  # definition reads (ADR-P05 M2) after dates
            out = _dispatched(setup, ref, step, spec, outcome, reader.returned, extra)
            if models.records:
                out = replace(out, value={**(out.value or {}), MODEL_CALLS_FIELD: models.records})
            done = with_records(out, http, exe)
            # The step completes with the usage of the answers it was the first to use; a
            # later step records them with none (models.calls, FastAnswers). An attempt past
            # its deadline books nothing: the executor drops its output, so no step.completed
            # records that usage, and the retry books it instead.
            if not deadline.expired():
                setup.answers.book(setup.owner, ref.run, models.booked_here)
            return done

        return record(lambda d: dispatched(lambda c: call_body(decl, c, args), d), unit)
    if decision.route == "reserved" and call.name == "finish":
        done = ToolOutcome(Ok({"finish": "proposed"}))
        return record(lambda _: _shown(done, cap, signal="finish"))
    if decision.route == "reserved" and call.name == SPAWN_TOOL:
        return record(lambda _: _spawned(setup, ref, step, call.arguments, cap))
    if decision.route == "reserved":
        return record(lambda _: _asked(setup, ref, step, call.arguments, cap))
    if decision.route == "outbox" and spec.external is not None:
        result = executor.effect_step(step, call.name, call.arguments, spec.external, extra=extra)
        return _outcome(n, call.name, result)
    if decision.route == "approval":
        return _approval(setup, executor, ref, step, call, spec, view, started, record)
    msg = f"{call.name}: the {decision.route} route is not built in the agent loop yet"
    return record(lambda _: _shown(ToolOutcome(Err(ROUTE_NOT_BUILT, msg)), cap))


def _dispatched(
    setup: LoopSetup,
    ref: InstanceRef,
    step: StepId,
    spec: ToolSpec,
    outcome: ToolOutcome,
    returned: tuple[ReturnedText, ...] = (),
    dates: tuple[InputRef, ...] = (),
    origin: Origin | None = None,
) -> StepOutput:
    """A body's outcome as its step records it: saves, minted spans and the capped view.

    ``returned`` are the texts the attempt's reader returned; the body's span drafts are
    minted only over them (ADR-P13 D1). The step records the span ID of each draft, in
    draft order, under ``value["spans"]``, so the model can cite what it was shown. A
    refused save or mint turns the whole result into the error the model reads, and
    nothing it asked for commits.

    ``dates`` are the attempt's time reads (ADR-P25 D4), then the definition reads its
    fast-class calls made (ADR-P05 M2): recorded with the body's own reads, after them.
    Each record read from a source with a lifetime, and each saved version of a kind with
    one, schedules its recheck in the same result (ADR-P25 D3).
    """
    cap = setup.policy().result_cap_chars
    if outcome.saves and spec.effect not in SAVING_EFFECTS:
        msg = f"{spec.name} is a {spec.effect} tool; only store and exec tools save"
        return _shown(ToolOutcome(Err(SAVE_NOT_ALLOWED, msg)), cap)
    view = setup.view()
    events: list[NewEvent] = []
    rows: list[ArtifactRow] = []
    saved_versions: list[ArtifactVersion] = []
    read: tuple[InputRef, ...] = ()
    if isinstance(outcome.result, Ok):
        read = (*outcome.result.reads, *(d for d in dates if d not in outcome.result.reads))
    if read:
        events.extend(reads_to_record(view, read, run=ref.run, instance=ref.instance,
                                      step=str(step)))  # fmt: skip
    if outcome.saves:
        store = setup.artifacts
        if store is None:
            msg = "this loop was given no artifact store"
            return _shown(ToolOutcome(Err(STORE_UNAVAILABLE, msg)), cap)
        controller = setup.control()
        task = controller.task(ref, view)
        writes = frozenset(controller.full_kind(w) for w in task.writes)
        runtime_only = controller.answer_kinds()
        for asked in outcome.saves:
            name = store.kind_name(asked.kind, setup.agent.name)
            writer = controller.writer(ref, name)
            if name in runtime_only and asked.answer is None:  # the choice binding (ADR-P04)
                msg = (f"{name} is saved by the runtime from the person's answer, never by a "
                       f"tool: {ASK_FIRST}")  # fmt: skip
                return _shown(ToolOutcome(Err(ANSWER_ONLY, msg, paths=("/kind",))), cap)
            request, refusal = _own_key(setup, view, ref, asked, name, writes)
            if refusal is not None:
                return _shown(ToolOutcome(refusal), cap)
            # ADR-P32 D18 orders a tool's saves; the runtime's save of a person's answer
            # (``asked.answer`` set, the empty choice's "" included) is never refused by it.
            ordered = (
                None if asked.answer is not None
                else controller.order_refusal(view, ref, name, request.key)
            )  # fmt: skip
            if ordered is not None:
                code, pointer, message = ordered
                return _shown(ToolOutcome(Err(code, message, paths=(pointer,))), cap)
            try:
                saved = store.save(
                    view, request, writer=writer, run=ref.run, instance=ref.instance,
                    step=str(step), writes=writes, pending_reads=read,
                    origin=origin or save_origin(view, name, request.key),
                )  # fmt: skip
            except SaveRefused as refused:
                err = Err(refused.code, refused.message, paths=refused.paths)
                return _shown(ToolOutcome(err), cap)
            unreadable = controller.listed_key_refusal(name, saved.version.content)
            if unreadable is not None:
                return _shown(ToolOutcome(Err(KEY_INVALID, unreadable[1],
                                              paths=(unreadable[0],))), cap)  # fmt: skip
            events.extend(saved.events)
            rows.extend(saved.rows)
            if not saved.replayed:
                saved_versions.append(saved.version)
        numbers = iter(range(highest(view.events, "I") + 1, 10**6))
        events.extend(
            step_confirmations(
                view, events, rows, saved_versions, store.kinds,
                lambda: f"I-{next(numbers):04d}",
                run=ref.run, instance=ref.instance, step=str(step),
            )
        )  # fmt: skip
    kinds = setup.artifacts.kinds if setup.artifacts is not None else setup.kinds
    if tracks_versions(run_mode(view, ref.run)):  # a recheck only feeds rebuilds (decision 38)
        events.extend(
            recheck_timers(
                view, read, [v.ref for v in saved_versions], setup.record_lifetimes(), kinds,
                WriterId(setup.agent.name, ref.task_path, ref.key),
                run=ref.run, instance=ref.instance, step=str(step),
            )
        )  # fmt: skip
    try:
        minted = mint_for_result(
            outcome, returned, spec=spec, index=span_index(view), run=ref.run,
            instance=ref.instance, step=str(step), cap_chars=cap,
        )  # fmt: skip
    except MintRefused as refused:
        return _shown(ToolOutcome(Err(refused.code, refused.message)), cap)
    cited = [s.span_id for s in minted.minted.spans]
    extra = {SPANS_FIELD: cited} if cited else None
    out = _shown(outcome, cap, events=(*events, *minted.minted.events), extra=extra)
    return StepOutput(out.value, out.outcome, out.code, out.events, tuple(rows))


def _own_key(
    setup: LoopSetup,
    view: LogView,
    ref: InstanceRef,
    request: SaveRequest,
    name: str,
    writes: frozenset[str],
) -> tuple[SaveRequest, Err | None]:
    """A keyed instance's save of a keyed kind, held to the instance's own key.

    An instance of a keyed Task (or a child of one) works on one key. A save of a keyed
    kind it writes that names no key is saved under that key. A save under another key
    its key source lists is refused ``key_not_own``: that slot belongs to a sibling
    instance, and the first writer of a slot owns it, so one wrong-key save would lock the
    sibling out of its own artifact. A key the source does not list is left to the store.
    """
    kind = setup.artifacts.kinds.get(name) if setup.artifacts is not None else None
    if ref.key is None or kind is None or not kind.keyed or name not in writes:
        return request, None
    if request.key is None:
        return replace(request, key=ref.key), None
    if request.key == ref.key:
        return request, None
    controller = setup.control()
    source = controller.key_source(ref)
    if source is None:
        return request, None
    listed = keys_of(
        view, source, kind=None if source.origin == "source" else controller.full_kind(source.name)
    )
    if request.key not in (listed or ()):
        return request, None
    msg = (
        f"this instance works on key {ref.key!r}; save {request.kind} under that key, "
        f"not {request.key!r}"
    )
    return request, Err(KEY_NOT_OWN, msg)


def _asked(
    setup: LoopSetup, ref: InstanceRef, step: StepId, args: Mapping[str, Any], cap: int
) -> StepOutput:
    """The ``ask`` call: ``interrupt.raised`` on this instance, committed with the step."""
    point = args.get("point")
    now = setup.view()  # one read: a child's Task and point are scoped by its recorded spawn
    declared = setup.control().declared_choice(ref, None if point is None else str(point), now)
    if declared is None:  # the gate offers ask only with a declared interrupt
        if setup.task(ref, now).interrupt is None:
            return _shown(ToolOutcome(Err("not_in_task", "this Task declares no interrupt")), cap)
        message = f"no person point named {point!r}: ask at one the milestones declare"
        return _shown(ToolOutcome(Err(POINT_UNKNOWN, message)), cap)
    ident = f"I-{highest(now.events, 'I') + 1:04d}"
    options = None
    drawn: tuple[str, ...] = ()
    if declared.options is not None:  # a choice whose options the definition builds
        options = tuple(declared.options(setup.control().check_view(now, ref)))
        if not options:
            message = "there is nothing to choose from: finish, and the runtime records that"
            return _shown(ToolOutcome(Err(NOTHING_TO_CHOOSE, message)), cap)
        # What the options were built from: an answer to them is saved only while these are
        # still the current versions (tasks.choices.is_stale).
        found = setup.control().declared_reads(now, ref, blobs=setup.blobs)
        drawn = tuple(str(v.ref) for v in found)
    try:
        request = ask_request(declared, args, run=ref.run, instance=ref.instance,
                              options=options, drawn_from=drawn,
                              point=None if point is None else str(point))  # fmt: skip
    except (KeyError, ValueError) as bad:  # e.g. a choice with no options: the model's to fix
        message = f"this ask cannot be raised: {bad}"
        return _shown(ToolOutcome(Err("schema", message, paths=("/",))), cap)
    event = raised(request, ident, step=str(step))
    shown = ToolOutcome(Ok({"interrupt": ident, "status": "waiting"}))
    return _shown(shown, cap, signal="interrupt", events=(event,), extra={"interrupt": ident})


def _spawned(
    setup: LoopSetup, ref: InstanceRef, step: StepId, args: Mapping[str, Any], cap: int
) -> StepOutput:
    """The ``spawn_subagent`` call: ``child.spawned``, committed with the step (ADR-P32 stage 9).

    Modelled on ``ask``: a reserved step that completes at once, never a waiting tool step.
    The child is named by this call's position (``sub_t03_c01``), so a re-run of the step
    names the same child; a spawn already recorded under that name is answered from the
    record (the recorded decision wins) and commits nothing again. The child's first
    message is the call's ``task`` (origin ``model``), or, for a subagent that takes no
    input, the runtime's own (origin ``code``); the step's value records it, so the child's
    window reads it back. The parent's agent controller pushes the child at the next stop
    decision; the model reads ``{child, status: running}`` now and the child's one result
    when it returns.
    """
    sub = setup.control().subagent(str(args.get("subagent")))
    if sub is None or step.turn is None or step.call is None:  # the registry's enum refuses first
        message = f"no subagent named {args.get('subagent')!r}"
        return _shown(ToolOutcome(Err(SUBAGENT_UNKNOWN, message, paths=("/subagent",))), cap)
    text = str(args.get("task") or "") if sub.takes_input else CODE_TASK
    if not text:
        message = f"{sub.name} takes a task: say what it should do in `task`"
        return _shown(ToolOutcome(Err("schema", message, paths=("/task",))), cap)
    name = spawn_name(step.turn, step.call)
    recorded = child(setup.view(), InstanceRef(ref.run, name))
    events: tuple[NewEvent, ...] = ()
    if recorded is None:
        origin: SpawnOrigin = "model" if sub.takes_input else "code"
        events = (spawned_fact(ref, name, subagent=sub.name, turn=step.turn, call=step.call,
                               first_message=text, origin=origin, step=str(step)),)  # fmt: skip
    shown = ToolOutcome(Ok({"child": name, "status": "running"}))
    return _shown(shown, cap, events=events, extra={"child": name, FIRST_MESSAGE: text})


def _approval(
    setup: LoopSetup,
    executor: DurableStepExecutor,
    ref: InstanceRef,
    step: StepId,
    call: ToolCall,
    spec: ToolSpec,
    view: LogView,
    started: Mapping[str, Any],
    record: Callable[[Callable[[Deadline], StepOutput]], PositionOutcome],
) -> PositionOutcome:
    """Run an approved action, or ask a person to approve this exact one (ADR-P17 D5, D6)."""
    cap = setup.policy().result_cap_chars
    controller = setup.control()
    tool = ApprovalTool(spec, view_of=lambda log: controller.approval_view(log, ref))
    definition = setup.definition_hash or str(started.get("definition_hash") or "")
    definition = definition or UNRECORDED_DEFINITION
    body = build_body(view, tool, call.arguments, definition_hash=definition)
    if isinstance(body, Refusal):
        return record(lambda _: _shown(ToolOutcome(Err(body.code, body.message)), cap))
    signature = approval_signature(body)
    granted = next(
        (a for a in approvals(view).values() if a.state == "granted" and a.signature == signature),
        None,
    )
    if granted is not None and spec.external is not None:
        result = executor.effect_step(
            step, call.name, call.arguments, spec.external,
            extra={"position": call.position, "route": "approval"},
            approval_id=granted.approval_id,
        )  # fmt: skip
        return _outcome(call.position, call.name, result)

    def requested(_: Deadline) -> StepOutput:
        now = setup.view()
        ident = f"A-{highest(now.events, 'A') + 1:04d}"
        facts = request_approval(now, tool, call.arguments, ident, definition_hash=definition,
                                 run=ref.run, instance=ref.instance, step=str(step))  # fmt: skip
        if isinstance(facts, Refusal):
            return _shown(ToolOutcome(Err(facts.code, facts.message)), cap)
        rule = spec.approval
        if rule is not None and rule.expires_after_s is not None:  # ADR-P25 D5
            expiry = TimerSet(f"approval_expiry:{ident}", ApprovalRef(ident), "approval_expiry",
                              after_ms=rule.expires_after_s * 1000)  # fmt: skip
            facts = (*facts, scheduled(expiry, run=ref.run, instance=ref.instance,
                                       step=str(step)))  # fmt: skip
        shown = ToolOutcome(Ok({"approval": ident, "status": "waiting"}))
        return _shown(shown, cap, signal="approval", events=facts, extra={"approval": ident})

    return record(requested)
