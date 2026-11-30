"""The conformance agent in the agent style (ADR-P32 D15): milestones, no Tasks. Synthetic.

Same domain as ``toy`` (short notes, one line each, then one summary line), declared for
the agent controller, plus a person's choice of tone and an approved ``publish``.
``fakes.py`` is its deterministic offline model. The tests copy it into a temporary
directory, so no runtime file names it.
"""
