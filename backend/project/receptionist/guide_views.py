"""
The product guide's structured API (receptionist/guide/, docs/AI_GUIDE.md).
Dale's conversation stays at POST guide/ (dale_views.py).

GET  guide/context/?business_id=&page=   progress, recommendations, this page's feature,
                                          walkthroughs, available actions, remembered state
GET  guide/catalog/?business_id=          features + walkthroughs (for explain / show me / tours)
GET  guide/explain/<feature>/?business_id=  one feature card ("Explain this")
GET  guide/diagnose/?business_id=          "why isn't my assistant answering?"
POST guide/verify/   {business_id, action}  did an action the app just ran really work?
POST guide/state/    {business_id, complete_walkthrough | dismiss | undismiss | proactive |
                      active_walkthrough}
POST guide/events/   {business_id?, event, subject, page, platform, outcome, duration_ms}
GET  guide/analytics/?days=30               staff only: is the guide helping?

Signed-in users only. A business id the user cannot open is a 404 (never
another account's data). Everything here reads; the only writes are the
user's own guide state and events.
"""
from datetime import timedelta

from django.db.models import Avg, Count, Q
from django.utils import timezone
from rest_framework.decorators import api_view, permission_classes, throttle_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import UserRateThrottle

from . import dale_context, roles
from .guide import actions, catalog, diagnose, intents, progress, recommend, state
from .guide.catalog import FEATURES, WALKTHROUGHS


class GuideThrottle(UserRateThrottle):
    scope = 'guide_api'
    rate = '120/min'


def _business(request, required=True):
    """The business named by business_id if this user can open it. Without an
    id: their first business (or None). With an id they cannot open: None,
    and the caller answers 404."""
    raw = request.query_params.get('business_id') if request.method == 'GET' else request.data.get('business_id')
    if raw in (None, ''):
        return dale_context.businesses_for(request.user).first(), False
    try:
        wanted = int(raw)
    except (TypeError, ValueError):
        return None, True
    found = dale_context.businesses_for(request.user).filter(pk=wanted).first()
    return found, found is None


def _not_found():
    return Response({'error': 'That business was not found.'}, status=404)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
@throttle_classes([GuideThrottle])
def guide_context_view(request):
    business, missing = _business(request)
    if missing:
        return _not_found()
    page = request.query_params.get('page') or ''
    if business is None:
        return Response({'business': None, 'progress': None, 'recommendations': [], 'page': None,
                         'walkthroughs': [], 'actions': [], 'state': None,
                         'welcome': 'Welcome to LeadGenius. Start by adding your business on Home.'})
    role = roles.business_role(request.user, business)
    guide_state = state.get(request.user, business)
    checklist = progress.checklist(business, request.user)
    recs = recommend.build(business, request.user, guide_state.dismissed, checklist)
    here = catalog.page_feature(page) if page else None
    industry = business.industry or 'general'
    return Response({
        'business': {'id': business.pk, 'name': business.name, 'status': business.status, 'industry': industry},
        'role': role, 'can_manage': role in roles.CURATOR_ROLES,
        'progress': checklist,
        'recommendations': recs if guide_state.proactive else [],
        'page': intents.explain_card(here.id, user=request.user, business=business)
        if here and catalog.feature_visible(here, industry=industry) else None,
        'walkthroughs': [{'id': w.id, 'title': w.title, 'summary': w.summary,
                          'completed': w.id in guide_state.completed_walkthroughs,
                          'startable': not w.managers_only or role in roles.CURATOR_ROLES}
                         for w in WALKTHROUGHS.values()],
        'actions': actions.available(request.user, business),
        'state': state.as_dict(guide_state),
    })


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def guide_catalog_view(request):
    business, missing = _business(request)
    if missing:
        return _not_found()
    return Response(catalog.payload(industry=(business.industry or 'general') if business else 'general'))


@api_view(['GET'])
@permission_classes([IsAuthenticated])
@throttle_classes([GuideThrottle])
def guide_explain_view(request, feature_id):
    business, missing = _business(request)
    if missing:
        return _not_found()
    feature = FEATURES.get(feature_id)
    if feature is None or not catalog.feature_visible(
            feature, industry=(business.industry or 'general') if business else 'general'):
        return Response({'error': 'I don\'t have an explanation for that yet.'}, status=404)
    if business is not None:
        state.mark_explained(request.user, business, feature.id)
    state.record(request.user, business, 'explain', subject=feature.id, page=request.query_params.get('page', ''),
                 platform=request.query_params.get('platform', ''))
    return Response(intents.explain_card(feature.id, user=request.user, business=business))


@api_view(['GET'])
@permission_classes([IsAuthenticated])
@throttle_classes([GuideThrottle])
def guide_diagnose_view(request):
    business, missing = _business(request)
    if missing:
        return _not_found()
    if business is None:
        return Response({'error': 'Add a business first.'}, status=400)
    report = diagnose.run(business, request.user)
    state.record(request.user, business, 'diagnose_run', subject='assistant', outcome=report['verdict'],
                 platform=request.query_params.get('platform', ''))
    return Response(report)


@api_view(['POST'])
@permission_classes([IsAuthenticated])
@throttle_classes([GuideThrottle])
def guide_verify_view(request):
    business, missing = _business(request)
    if missing or business is None:
        return _not_found()
    action_id = request.data.get('action')
    if action_id not in actions.ACTIONS:
        return Response({'error': 'Unknown action.'}, status=400)
    result = actions.verify(action_id, business)
    state.record(request.user, business, 'action_verified' if result['verified'] else 'action_failed',
                 subject=action_id, platform=request.data.get('platform', ''),
                 outcome='ok' if result['verified'] else 'fail')
    return Response(result)


@api_view(['POST'])
@permission_classes([IsAuthenticated])
@throttle_classes([GuideThrottle])
def guide_state_view(request):
    business, missing = _business(request)
    if missing or business is None:
        return _not_found()
    s = state.get(request.user, business)
    data = request.data
    fields = set()
    walk = data.get('complete_walkthrough')
    if walk is not None:
        if walk not in WALKTHROUGHS:
            return Response({'error': 'Unknown walkthrough.'}, status=400)
        if walk not in s.completed_walkthroughs:
            s.completed_walkthroughs = s.completed_walkthroughs + [walk]
        if (s.active_walkthrough or {}).get('id') == walk:
            s.active_walkthrough = None
        fields |= {'completed_walkthroughs', 'active_walkthrough'}
    if 'active_walkthrough' in data:
        active = data['active_walkthrough']
        if active is not None and not (isinstance(active, dict) and active.get('id') in WALKTHROUGHS
                                       and isinstance(active.get('step'), int) and 0 <= active['step'] < 20):
            return Response({'error': 'active_walkthrough must be {id, step} or null.'}, status=400)
        s.active_walkthrough = {'id': active['id'], 'step': active['step']} if active else None
        fields.add('active_walkthrough')
    dismiss = data.get('dismiss')
    if dismiss is not None:
        if not isinstance(dismiss, str) or not dismiss or len(dismiss) > 60:
            return Response({'error': 'dismiss must be a recommendation id.'}, status=400)
        days = 30 if dismiss.startswith('setup:') or dismiss == 'welcome' else 3
        s.dismissed = {**{k: v for k, v in s.dismissed.items() if v > timezone.now().isoformat()},
                       dismiss: (timezone.now() + timedelta(days=days)).isoformat()}
        fields.add('dismissed')
    undismiss = data.get('undismiss')
    if undismiss is not None:
        s.dismissed = {k: v for k, v in s.dismissed.items() if k != undismiss}
        fields.add('dismissed')
    if 'proactive' in data:
        if not isinstance(data['proactive'], bool):
            return Response({'error': 'proactive must be true or false.'}, status=400)
        s.proactive = data['proactive']
        fields.add('proactive')
    if not fields:
        return Response({'error': 'Nothing to change.'}, status=400)
    s.save(update_fields=list(fields) + ['updated_at'])
    return Response(state.as_dict(s))


@api_view(['POST'])
@permission_classes([IsAuthenticated])
@throttle_classes([GuideThrottle])
def guide_events_view(request):
    from .dale_models import GuideEvent
    business, missing = _business(request)
    if missing:
        return _not_found()
    data = request.data
    event = data.get('event')
    if event not in GuideEvent.EVENTS:
        return Response({'error': 'Unknown event.'}, status=400)
    duration = data.get('duration_ms')
    state.record(request.user, business, event, subject=data.get('subject', ''), page=data.get('page', ''),
                 platform=data.get('platform', ''), outcome=data.get('outcome', ''),
                 duration_ms=duration if isinstance(duration, int) else None)
    return Response(status=204)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def guide_analytics_view(request):
    """For the LeadGenius team (staff accounts): aggregate counts only."""
    from .dale_models import DaleMessage, GuideEvent
    if not request.user.is_staff:
        return Response({'error': 'Only LeadGenius staff can see guide analytics.'}, status=403)
    try:
        days = max(1, min(int(request.query_params.get('days', 30)), 180))
    except ValueError:
        days = 30
    since = timezone.now() - timedelta(days=days)
    events = GuideEvent.objects.filter(created_at__gte=since)
    count = lambda name, **kw: events.filter(event=name, **kw).count()  # noqa: E731

    answers = DaleMessage.objects.filter(role='dale', created_at__gte=since)
    by_source = dict(answers.values_list('source').annotate(n=Count('id')))
    walkthroughs = []
    for w in WALKTHROUGHS.values():
        started = count('walkthrough_started', subject=w.id)
        completed = count('walkthrough_completed', subject=w.id)
        avg = events.filter(event='walkthrough_completed', subject=w.id).aggregate(a=Avg('duration_ms'))['a']
        walkthroughs.append({'id': w.id, 'started': started, 'completed': completed,
                             'skipped_or_exited': count('walkthrough_skipped', subject=w.id)
                             + count('walkthrough_exited', subject=w.id),
                             'completion_rate': round(completed / started, 2) if started else None,
                             'avg_seconds': round(avg / 1000) if avg else None})
    navigations, missing_spots = count('navigate'), count('spotlight_missing')
    diag = events.filter(event='diagnose_run')
    repeated = list(events.filter(event='question').exclude(subject='').values('subject')
                    .annotate(asked=Count('id'), people=Count('user', distinct=True))
                    .filter(asked__gte=2).order_by('-asked')[:15])
    return Response({
        'days': days,
        'questions': count('question'),
        'answers_by_source': by_source,
        'unanswered': by_source.get('unavailable', 0),
        'feedback': {'helpful': count('feedback', outcome='up'), 'not_helpful': count('feedback', outcome='down')},
        'walkthroughs': walkthroughs,
        'navigation': {'opened': navigations, 'element_not_found': missing_spots,
                       'success_rate': round(1 - missing_spots / navigations, 2) if navigations else None},
        'actions': {'verified': count('action_verified'), 'failed': count('action_failed')},
        'diagnostics': {'run': diag.count(), 'all_clear': diag.filter(outcome='ok').count(),
                        'problem_found': diag.filter(outcome__in=('fail', 'warn')).count()},
        'recommendations': {'clicked': count('recommendation_clicked'),
                            'dismissed': count('recommendation_dismissed')},
        'nudges': {'shown': count('nudge_shown'), 'clicked': count('nudge_clicked'),
                   'dismissed': count('nudge_dismissed')},
        'errors': count('error'),
        'most_asked_about': repeated,
        'explained': list(events.filter(event='explain').values('subject').annotate(n=Count('id'))
                          .order_by('-n')[:15]),
        'users': events.filter(~Q(user=None)).values('user').distinct().count(),
    })
