"""Continuity (GuideState) and measurement (GuideEvent) for the guide."""
import logging
from datetime import timedelta

from django.utils import timezone

logger = logging.getLogger(__name__)

PLATFORMS = ('web', 'app')
OUTCOMES = ('', 'ok', 'fail', 'up', 'down', 'skipped', 'missing', 'warn', 'facts', 'ai', 'instant', 'unavailable')


def get(user, business):
    from ..dale_models import GuideState
    state, _ = GuideState.objects.get_or_create(user=user, business=business)
    return state


def as_dict(state):
    return {'completed_walkthroughs': state.completed_walkthroughs, 'dismissed': state.dismissed,
            'explained': state.explained, 'proactive': state.proactive,
            'active_walkthrough': state.active_walkthrough}


def mark_explained(user, business, feature_id):
    try:
        state = get(user, business)
        if feature_id not in state.explained:
            state.explained = (state.explained + [feature_id])[-state.MAX_EXPLAINED:]
            state.save(update_fields=['explained', 'updated_at'])
    except Exception:
        logger.exception('Guide could not remember an explanation')


def record(user, business, event, *, subject='', page='', platform='', outcome='', duration_ms=None):
    """Store one event; never raises (measurement must not break the guide)."""
    from ..dale_models import GuideEvent
    if event not in GuideEvent.EVENTS:
        return None
    try:
        e = GuideEvent.objects.create(
            user=user, business=business, event=event, subject=str(subject or '')[:60], page=str(page or '')[:40],
            platform=platform if platform in PLATFORMS else '', outcome=outcome if outcome in OUTCOMES else '',
            duration_ms=duration_ms if isinstance(duration_ms, int) and 0 <= duration_ms < 86_400_000 else None)
        if e.pk % 200 == 0:  # prune now and then, off the hot path
            GuideEvent.objects.filter(
                created_at__lt=timezone.now() - timedelta(days=GuideEvent.RETENTION_DAYS)).delete()
        return e
    except Exception:
        logger.exception('Guide event %s could not be recorded', event)
        return None
