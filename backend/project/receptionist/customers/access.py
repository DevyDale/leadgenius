"""Which customers a team member may see.

Same rules as leads and conversations (platform/access.py): OWNER/ADMIN and
unrestricted members see every customer of the business. A restricted member
sees a customer when at least one of the customer's conversations or leads is
in their scope, or - for a profile with no conversations or leads yet (e.g.
added by staff) - when its primary location is unset or theirs. Inside a
visible profile, the timeline only shows the records they may open.
"""
from django.db.models import Exists, OuterRef, Q

from ..models import CapturedLead, ChatConversation, Customer


def visible_customers(business, scope, include_closed=False):
    qs = Customer.objects.filter(business=business)
    if not include_closed:
        qs = qs.exclude(status__in=('MERGED', 'ERASED'))
    if scope.role is None:
        return qs.none()
    if scope.unrestricted:
        return qs
    unplaced = Q()
    if scope.location_ids is not None:
        unplaced = Q(primary_location__isnull=True) | Q(primary_location_id__in=scope.location_ids)
    return qs.annotate(
        _conv_in_scope=Exists(ChatConversation.objects.filter(scope.records_q(), customer=OuterRef('pk'))),
        _lead_in_scope=Exists(CapturedLead.objects.filter(scope.records_q(), customer=OuterRef('pk'))),
        _has_conv=Exists(ChatConversation.objects.filter(customer=OuterRef('pk'))),
        _has_lead=Exists(CapturedLead.objects.filter(customer=OuterRef('pk'))),
    ).filter(Q(_conv_in_scope=True) | Q(_lead_in_scope=True) | (Q(_has_conv=False) & Q(_has_lead=False) & unplaced))


def memories_in_scope(customer, scope):
    """What a team member may see of a customer's memories: location-specific
    facts only at locations they cover, and (Phase 3 fix) facts taken from
    an enquiry that belongs to a department outside their departments are
    hidden too - the enquiry itself is hidden from them, so what it said
    must be. Used by the customer API and the staff-facing agents alike."""
    from django.db.models import Q

    from ..models import CapturedLead
    qs = customer.memories.all()
    if scope.location_ids is not None:
        qs = qs.filter(Q(location__isnull=True) | Q(location_id__in=scope.location_ids))
    if scope.department_ids is not None:
        hidden = (CapturedLead.objects.filter(customer=customer, department__isnull=False)
                  .exclude(department_id__in=scope.department_ids).values_list('pk', flat=True))
        refs = [f'lead:{pk}' for pk in hidden]
        if refs:
            qs = qs.exclude(source_ref__in=refs)
    return qs
