"""The conformance agent in the agent style (ADR-P32 D15): milestones, no Tasks.

Same domain as ``toy`` (short notes, one line each, then one summary line), declared for
the agent controller. It loads and hashes; it does not run until the agent controller is
built (stage 7). The tests copy it into a temporary directory, so no runtime file names it.
"""
