"""AI tool execution engine (Milestone 4, docs/AI_TOOLS.md).

Importing the package registers the tool catalogue (handlers.py, and the
Milestone 5 agent tools in agent_tools.py)."""
from . import handlers  # noqa: F401  (registers the tools)
from . import agent_tools  # noqa: F401
from . import crm_tools  # noqa: F401  (Phase 2: deals, follow-ups, sales figures)
from . import insight_tools  # noqa: F401  (Phase 3: customers and reporting for staff agents)
from . import restaurant_tools  # noqa: F401  (Phase 6: menu, tables, reservations, orders)
