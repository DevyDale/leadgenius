"""CRM and sales management (LeadGenius 3.0 Phase 2, docs/CRM.md).

* templates  - sales-pipeline templates per industry and default lost reasons
* pipelines  - pipeline/stage configuration and the lazy defaults
* deals      - deals: create, update, stage moves, win, lose, reopen, conversion
* followups  - the one follow-up system (and the CapturedLead.follow_up_at mirror)
* alerts     - reminders, overdue alerts, escalation and daily summaries
* reports    - sales metrics from real records

Every rule lives here; the REST layer (crm_views.py), the AI tools and both
clients call these functions.
"""


class CrmError(Exception):
    """A refused CRM operation with a client-facing message and code."""

    def __init__(self, message, code='invalid', status=400, fields=None, **extra):
        super().__init__(message)
        self.message, self.code, self.status, self.fields, self.extra = message, code, status, fields or {}, extra
