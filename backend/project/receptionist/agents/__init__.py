"""Specialised AI agents (Milestone 5, docs/AGENTS.md).

Importing the package registers the agents (definitions.py). The tool
catalogue is registered first because agent registration checks every
granted tool exists."""
from .. import tools  # noqa: F401  (registers the tool catalogue)
from . import definitions  # noqa: F401  (registers the agents)
