"""Controllers (ADR-P32): what decides a log's next step, behind one internal protocol.

The runtime keeps every guarantee and is written once; a controller only decides. It reads
the log and the definition, writes nothing, and answers the kernel's questions: which
stop-policy levels judge the next step, what one actor may do and which view its checks
read, how a partial or blocked run ends, and which part of the model's window is its own.

Built (stages 1 and 2 of ADR-P32, whose status is still Proposed): ``ports.py`` (the
``Controller`` Protocol), ``types.py`` (``Levels`` and ``Ending``), ``workflow.py``
(``WorkflowController``, the current Task tree and scheduler behind the protocol, with no
change in behaviour) and ``resolve.py`` (the controller a view or a loop setup uses when
none is given: the workflow controller over its tree). Not built: the agent controller
(stage 7), and the methods later stages add (``approval_view``, ``declared_choice``, ``on_wake``).
"""
