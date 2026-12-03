"""A customer's history, newest first, limited to what the viewer may open."""
from ..models import CapturedLead, ChatConversation, DealActivity, FollowUp

EVENT_ACTIONS_SHOWN = ('CREATED', 'CONTACT_VERIFIED', 'MEMORY_VERIFIED', 'CONSENT_RECORDED', 'MERGED',
                       'MERGE_REVERTED', 'EXPORTED', 'LINKED')


def _who(user):
    return (user.get_full_name() or user.username) if user else ''


def build(customer, scope, limit=100):
    items = []
    for c in ChatConversation.objects.filter(scope.records_q(), customer=customer).order_by('-created_at')[:limit]:
        items.append({'type': 'conversation', 'at': c.created_at.isoformat(), 'id': c.pk, 'status': c.status,
                      'location': c.business_location_id, 'department': c.department_id,
                      'title': 'Conversation started', 'channel': 'website_chat'})
    for l in CapturedLead.objects.filter(scope.records_q(), customer=customer).order_by('-created_at')[:limit]:
        items.append({'type': 'lead', 'at': l.created_at.isoformat(), 'id': l.pk, 'status': l.status,
                      'conversation_id': l.conversation_id, 'title': f'Lead captured: {l.interest or "enquiry"}'})
    for n in customer.notes.select_related('author')[:limit]:
        items.append({'type': 'note', 'at': n.created_at.isoformat(), 'id': n.pk, 'title': 'Internal note',
                      'text': n.text, 'by': _who(n.author)})
    for e in customer.events.filter(action__in=EVENT_ACTIONS_SHOWN).select_related('actor')[:limit]:
        items.append({'type': 'event', 'at': e.created_at.isoformat(), 'id': e.pk, 'action': e.action,
                      'title': e.get_action_display(), 'by': _who(e.actor), 'detail': e.detail})
    # Phase 2: commercial activity (deal history and follow-ups), kept as its
    # own types so it is never confused with facts, conversations or notes.
    for a in (DealActivity.objects.filter(scope.records_q('deal__'), deal__customer=customer)
              .select_related('actor', 'deal', 'from_stage', 'to_stage')[:limit]):
        stage = f' → {a.to_stage.name}' if a.kind == 'STAGE_CHANGED' and a.to_stage_id else ''
        items.append({'type': 'deal', 'at': a.created_at.isoformat(), 'id': a.pk, 'deal_id': a.deal_id,
                      'action': a.kind, 'title': f'{a.get_kind_display()}{stage}: {a.deal.title}',
                      'by': _who(a.actor)})
    for f in FollowUp.objects.filter(scope.records_q(), customer=customer).select_related('created_by', 'completed_by')[:limit]:
        items.append({'type': 'follow_up', 'at': f.created_at.isoformat(), 'id': f.pk, 'status': f.status,
                      'title': f'Follow-up scheduled: {f.title}', 'by': _who(f.created_by)})
        if f.status == 'DONE' and f.completed_at:
            items.append({'type': 'follow_up', 'at': f.completed_at.isoformat(), 'id': f.pk, 'status': f.status,
                          'title': f'Follow-up completed: {f.title}', 'by': _who(f.completed_by)})
    items.sort(key=lambda i: i['at'], reverse=True)
    return items[:limit]
