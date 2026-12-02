"""The agent-style toy with a subagent (ADR-P32 stage 9): it declares ``SUBAGENTS``. Synthetic.

The ``toy_agent`` definition (short notes, one line each, one summary line, a person's
choice of tone, an approved ``publish``) plus a read tool, ``look``, and one subagent,
``liner``, that may read a note and save its line. It proves that a definition opts into
subagents without moving the API version or any other definition's hash, and that a
child's Task holds only what its subagent lists. The tests copy it into a temporary
directory, so no runtime file names it.
"""
