"""Controllers (ADR-P32): what decides a log's next step, behind one internal protocol.

The runtime keeps every guarantee and is written once; a controller only decides. It reads
the log and the definition, writes nothing, and answers the kernel's questions: which
stop-policy levels judge the next step, what one actor may do and which view its checks
read, how a partial or blocked run ends, and which part of the model's window is its own.

Built (stages 1, 2 and 7 of ADR-P32, whose status is still Proposed): ``ports.py`` (the
``Controller`` Protocol), ``types.py`` (``Levels`` and ``Ending``), ``workflow.py``
(``WorkflowController``, the current Task tree and scheduler behind the protocol, with no
change in behaviour), ``resolve.py`` (the controller a view or a loop setup uses when none
is given: the workflow controller over its tree) and ``agent.py`` (``AgentController``: the
model decides the next step, through the same kernel; one wake, one log, no child logs
and no invalidation yet) and ``children.py`` (the ``child.*`` facts and their readers;
stage 9's single-wake slice spawns, runs and returns a child inside its parent's wake).
Not built: wakes across runs (stage 8), the rest of stage 9 (``needs_input``, the reserve
for open children, recovery's own ends of a wake),
invalidation for agent logs (stage 10), and ``declared_choice`` and ``on_wake``.
"""
