"""The notes-triage agent: the example agent for the agent controller (ADR-P32). Synthetic.

It reads a venture's invention notes, lists each candidate with a cited title, asks the
person which candidate matters most, saves a counsel note on that candidate with every
point cited to the note it comes from, and sends the note to counsel only after a person
approves that exact send. The model chooses each step; the runtime checks the milestones
when it calls ``finish``.

Declarations are in ``agent.py``, the milestone checks in ``checks.py`` and the offline
rule-based model, a test double, in ``fakes.py``. It imports ``aksha.runtime.api`` only.
"""
