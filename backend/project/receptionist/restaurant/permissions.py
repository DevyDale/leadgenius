"""
Who in the team may do what in the restaurant (docs/RESTAURANT_OPERATIONS.md
§18). No new user system: duties come from the existing tenant role, the
existing departments (Department.config['restaurant_role']) and department
manager memberships. Location scope comes from MemberAccess (platform/access).

    OWNER / ADMIN                      every duty
    manager of a restaurant department every duty
    member of a FRONT_OF_HOUSE dept    front, service, payments, menu_availability
    member of a SERVICE dept (waiter)  service
    member of a KITCHEN dept           kitchen, menu_availability
    member of no restaurant dept       front, service, kitchen, menu_availability
                                       (members do the day-to-day work until an
                                       owner gives them a restaurant role)

Duties:
    configure          settings, service periods, closures, floor plan
    menu               create and edit menus, items, modifiers, prices
    menu_availability  mark items available / unavailable / paused
    front              reservations, waitlist, walk-ins, seating
    service            table status, orders for tables, serving
    kitchen            kitchen tickets
    payments           record offline payments, discounts, cancel paid orders
    reports            restaurant analytics
"""
from .. import roles
from ..platform import access
from . import RestaurantError

ALL_DUTIES = ('configure', 'menu', 'menu_availability', 'front', 'service', 'kitchen', 'payments', 'reports')
ROLE_DUTIES = {
    'MANAGEMENT': ALL_DUTIES,
    'FRONT_OF_HOUSE': ('front', 'service', 'payments', 'menu_availability'),
    'SERVICE': ('service',),
    'KITCHEN': ('kitchen', 'menu_availability'),
}
DEFAULT_MEMBER_DUTIES = ('front', 'service', 'kitchen', 'menu_availability')
RESTAURANT_ROLES = tuple(ROLE_DUTIES)


def duties(user, business):
    """The set of duties of this user in this business (cached per request)."""
    cache = getattr(business, '_restaurant_duties', None)
    if cache is None:
        cache = business._restaurant_duties = {}
    key = getattr(user, 'pk', None)
    if key in cache:
        return cache[key]
    role = roles.business_role(user, business)
    if role is None:
        result = frozenset()
    elif role in roles.CURATOR_ROLES:
        result = frozenset(ALL_DUTIES)
    else:
        from ..models import DepartmentMembership
        rows = DepartmentMembership.objects.filter(user=user, department__business=business,
                                                   department__status='ACTIVE').select_related('department')
        found = set()
        restaurant_member = False
        for m in rows:
            r = (m.department.config or {}).get('restaurant_role')
            if r not in ROLE_DUTIES:
                continue
            restaurant_member = True
            found.update(ALL_DUTIES if m.role == 'MANAGER' else ROLE_DUTIES[r])
        result = frozenset(found if restaurant_member else DEFAULT_MEMBER_DUTIES)
    cache[key] = result
    return result


def require(user, business, duty, location_id=None):
    """Raise RestaurantError(403) unless the user has the duty (and, when a
    location is given, may see that location)."""
    if duty not in duties(user, business):
        raise RestaurantError('Your role in this restaurant does not allow this.', 'forbidden', 403)
    if location_id is not None and not access.scope_for(user, business).can_see_location(location_id):
        raise RestaurantError('Not found.', 'not_found', 404)


def location_filter(user, business, prefix=''):
    """kwargs-free Q for querysets with a `location` FK: rows at the user's
    locations (rows with no location are visible to everyone in the business)."""
    from django.db.models import Q
    scope = access.scope_for(user, business)
    if scope.location_ids is None:
        return Q()
    return Q(**{f'{prefix}location__isnull': True}) | Q(**{f'{prefix}location_id__in': scope.location_ids})
