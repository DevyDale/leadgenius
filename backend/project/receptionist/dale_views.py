"""
Dale, the in-app LeadGenius guide (receptionist/dale_guide.py).

POST   /api/receptionist/guide/
       {"message": str, "page": str, "business_id": int?, "thread_id": int?,
        "history": [{"role": "user"|"dale", "text": str}]   (only without thread_id)}
       -> {"reply": str|null, "source": "instant"|"facts"|"ai"|"unavailable",
           "links": [{page, label}], "lookups": [tool], "cards": [card], "intent": str,
           "thread_id": int, "thread_title": str}
       Cards (receptionist/guide/intents.py): feature, navigate, progress,
       recommendations, diagnosis, walkthrough, compare.
GET    /api/receptionist/guide/threads/              the user's chats, newest first
DELETE /api/receptionist/guide/threads/              delete all of them
GET    /api/receptionist/guide/threads/<id>/         one chat with its messages
DELETE /api/receptionist/guide/threads/<id>/         delete one chat

Signed-in users only, throttled per user. Every question and answer is
saved in the user's own chat (dale_models.py), so the history follows them
between the web dashboard and the mobile app; with thread_id the earlier
turns come from that saved chat, not from the client. Chats are private to
the user: another user's thread id is a 404. On "unavailable" the app
shows its scripted answer instead, so Dale still replies.
"""
import logging

from django.db import transaction
from django.shortcuts import get_object_or_404
from rest_framework.decorators import api_view, permission_classes, throttle_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import UserRateThrottle

from accounts.tenancy import accessible_tenants

from . import dale_context, dale_guide
from .dale_models import DaleMessage, DaleThread

logger = logging.getLogger(__name__)

TITLE_CHARS = 60


class DaleGuideThrottle(UserRateThrottle):
    scope = 'dale_guide'
    rate = '30/min'


def _title(message):
    text = ' '.join(message.split())
    return text if len(text) <= TITLE_CHARS else text[:TITLE_CHARS - 1].rstrip() + '…'


def _saved_history(thread):
    """The last turns of a saved chat, oldest first. Turns Dale could not
    answer are left out (the app showed its script, which is not saved)."""
    recent = list(thread.messages.exclude(source='unavailable').order_by('-created_at', '-pk')
                  [:dale_guide.MAX_HISTORY_TURNS])
    return [{'role': m.role, 'text': m.text} for m in reversed(recent) if m.text]


def _message(m):
    return {'id': m.pk, 'role': m.role, 'text': m.text, 'source': m.source, 'page': m.page,
            'links': m.links, 'lookups': m.lookups, 'cards': m.cards, 'created_at': m.created_at}


def _thread(t, last=None):
    out = {'id': t.pk, 'title': t.title, 'business_id': t.business_id, 'created_at': t.created_at,
           'updated_at': t.updated_at}
    if last is not None:
        out['last'] = last
    return out


def _prune(user):
    keep = DaleThread.objects.filter(user=user).values_list('pk', flat=True)[:DaleThread.MAX_THREADS]
    DaleThread.objects.filter(user=user).exclude(pk__in=list(keep)).delete()


@api_view(['POST'])
@permission_classes([IsAuthenticated])
@throttle_classes([DaleGuideThrottle])
def dale_guide_view(request):
    message = request.data.get('message')
    if not isinstance(message, str) or not message.strip():
        return Response({'error': 'Type a question for Dale.'}, status=400)
    message = dale_guide._clean(message, dale_guide.MAX_MESSAGE_CHARS)
    page = request.data.get('page')
    page = page if isinstance(page, str) and page in dale_guide.PAGES else ''
    thread = None
    thread_id = request.data.get('thread_id')
    if thread_id not in (None, ''):
        try:
            thread = DaleThread.objects.get(pk=int(thread_id), user=request.user)
        except (TypeError, ValueError, DaleThread.DoesNotExist):
            return Response({'error': 'That chat no longer exists.'}, status=404)
    history = _saved_history(thread) if thread else request.data.get('history')
    # Usage is recorded against the user's own workspace when they own one,
    # otherwise the first workspace they belong to.
    tenants = accessible_tenants(request.user)
    tenant = tenants.filter(owner=request.user).first() or tenants.order_by('pk').first()
    business_id = request.data.get('business_id')
    try:
        business = dale_context.selected_business(request.user, business_id)
    except Exception:
        logger.exception('Dale could not pick a business for user %s', request.user.pk)
        business = None
    # A live, read-only picture of the user's account so Dale can say what
    # is actually going on (dale_context.py); Dale still answers without it.
    try:
        account = dale_context.snapshot(request.user, business.pk if business else business_id)
    except Exception:
        logger.exception('Dale account snapshot failed for user %s', request.user.pk)
        account = ''
    result = dale_guide.answer(message, page=page, history=history, tenant=tenant, account=account,
                               user=request.user, business=business)
    with transaction.atomic():
        if thread is None:
            thread = DaleThread.objects.create(user=request.user, business=business, title=_title(message))
        DaleMessage.objects.create(thread=thread, role='user', text=message, page=page)
        DaleMessage.objects.create(thread=thread, role='dale', text=result.get('reply') or '',
                                   source=result.get('source', ''), page=page,
                                   links=result.get('links') or [], lookups=result.get('lookups') or [],
                                   cards=result.get('cards') or [])
        thread.save(update_fields=['updated_at'])
        extra = thread.messages.count() - DaleThread.MAX_MESSAGES
        if extra > 0:
            old = list(thread.messages.order_by('created_at', 'pk').values_list('pk', flat=True)[:extra])
            DaleMessage.objects.filter(pk__in=old).delete()
    _prune(request.user)
    from .guide import state as guide_state
    guide_state.record(request.user, business, 'question',
                       subject=f"{result.get('intent', '')}:{result.get('subject', '')}".strip(':'), page=page,
                       platform=request.data.get('platform', ''), outcome=result.get('source', ''))
    return Response({**result, 'thread_id': thread.pk, 'thread_title': thread.title})


@api_view(['GET', 'DELETE'])
@permission_classes([IsAuthenticated])
def dale_threads_view(request):
    threads = DaleThread.objects.filter(user=request.user)
    if request.method == 'DELETE':
        threads.delete()
        return Response(status=204)
    out = []
    for t in threads[:DaleThread.MAX_THREADS]:
        last = t.messages.exclude(text='').order_by('-created_at', '-pk').first()
        out.append(_thread(t, (last.text[:140] if last else '')))
    return Response({'threads': out})


@api_view(['GET', 'DELETE'])
@permission_classes([IsAuthenticated])
def dale_thread_view(request, thread_id):
    thread = get_object_or_404(DaleThread, pk=thread_id, user=request.user)
    if request.method == 'DELETE':
        thread.delete()
        return Response(status=204)
    return Response({**_thread(thread), 'messages': [_message(m) for m in thread.messages.all()]})
