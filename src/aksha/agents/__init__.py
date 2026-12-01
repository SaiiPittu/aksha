"""Agent definitions: each agent is ``src/aksha/agents/<name>/`` exporting one ``Agent`` value.

An agent imports only :mod:`aksha.runtime.api`, the extensions it names and, one level
deep, another agent's package, whose files the loader hashes into its definition (an
agent-style sibling of a workflow agent, ADR-P32 stage 13).
"""
