"""Business hours from CommunicationSettings.business_hours ({"mon": [["09:00", "17:00"]], ...})."""
import re
from datetime import datetime

DAYS = ('mon', 'tue', 'wed', 'thu', 'fri', 'sat', 'sun')
HHMM = re.compile(r'^([01]\d|2[0-3]):[0-5]\d$')


def validate(hours):
    """Cleaned hours or ValueError. Empty dict = always open."""
    if hours in (None, {}):
        return {}
    if not isinstance(hours, dict) or set(hours) - set(DAYS):
        raise ValueError('Use the days mon to sun.')
    clean = {}
    for day, ranges in hours.items():
        if not isinstance(ranges, list) or len(ranges) > 4:
            raise ValueError('Each day takes up to 4 opening periods.')
        out = []
        for r in ranges:
            if not (isinstance(r, (list, tuple)) and len(r) == 2 and all(isinstance(x, str) and HHMM.match(x) for x in r)
                    and r[0] < r[1]):
                raise ValueError('Each period is ["09:00", "17:00"], opening before closing.')
            out.append([r[0], r[1]])
        clean[day] = out
    return clean


def is_open(business, settings_row, now=None):
    hours = (settings_row.business_hours if settings_row else None) or {}
    if not hours:
        return True
    from ..crm.followups import business_zone
    from django.utils import timezone
    local = (now or timezone.now()).astimezone(business_zone(business))
    today = hours.get(DAYS[local.weekday()]) or []
    hm = local.strftime('%H:%M')
    return any(start <= hm < end for start, end in today)


def settings_for(business):
    from ..models import CommunicationSettings
    return CommunicationSettings.objects.filter(business=business).first()
