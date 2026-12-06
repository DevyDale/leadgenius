"""
Restaurant operations (LeadGenius 3.0 Phase 6, docs/RESTAURANT_OPERATIONS.md).

Imported by receptionist/models.py so Django registers these models in the
receptionist app. Business rules live in receptionist/restaurant/ (services);
these classes only describe the data.

Every row belongs to a Business; operational rows also carry the
BusinessLocation they happen at, so the existing member location scope
(platform/access.py) applies. Customers are the existing Customer profiles:
there is no second customer table. Money is Decimal, never float.
"""
from decimal import Decimal

from django.conf import settings
from django.db import models

MONEY = dict(max_digits=12, decimal_places=2)


class RestaurantSettings(models.Model):
    """One per business. Business-level facts (name, description, phone,
    address, time zone) stay on Business.profile and BusinessLocation; this
    holds only what operations need and the profile does not have."""
    CONFIRM_CHOICES = [('AUTO', 'Confirm automatically when a table is free'),
                       ('MANUAL', 'Hold the table; staff confirm')]
    business = models.OneToOneField('receptionist.Business', on_delete=models.CASCADE, related_name='restaurant_settings')
    currency = models.CharField(max_length=3, default='UGX')
    cuisine = models.CharField(max_length=150, blank=True)
    # reservations
    reservations_enabled = models.BooleanField(default=False)
    confirmation_mode = models.CharField(max_length=6, choices=CONFIRM_CHOICES, default='MANUAL')
    default_duration_minutes = models.PositiveSmallIntegerField(default=90)
    buffer_minutes = models.PositiveSmallIntegerField(default=15)
    slot_interval_minutes = models.PositiveSmallIntegerField(default=15)
    min_advance_minutes = models.PositiveIntegerField(default=60)
    max_advance_days = models.PositiveSmallIntegerField(default=60)
    max_party_size = models.PositiveSmallIntegerField(default=12)
    cancellation_cutoff_minutes = models.PositiveIntegerField(default=120)
    late_arrival_grace_minutes = models.PositiveSmallIntegerField(default=15)
    walk_ins_enabled = models.BooleanField(default=True)
    waitlist_enabled = models.BooleanField(default=True)
    reservation_policy = models.TextField(blank=True, max_length=2000)
    cancellation_policy = models.TextField(blank=True, max_length=2000)
    late_arrival_policy = models.TextField(blank=True, max_length=1000)
    # orders
    orders_enabled = models.BooleanField(default=False)
    online_orders_enabled = models.BooleanField(default=False, help_text='Customers may order from the public page.')
    order_types = models.JSONField(default=list, blank=True, help_text='Subset of DINE_IN, TAKEAWAY, COLLECTION.')
    tax_rate = models.DecimalField(max_digits=6, decimal_places=3, default=Decimal('0'),
                                   help_text='Percent. 0 until the business sets its own rate.')
    tax_inclusive = models.BooleanField(default=True, help_text='Menu prices already include tax.')
    tax_label = models.CharField(max_length=40, blank=True, default='Tax')
    service_charge_rate = models.DecimalField(max_digits=6, decimal_places=3, default=Decimal('0'))
    service_charge_dine_in_only = models.BooleanField(default=True)
    kitchen_delay_minutes = models.PositiveSmallIntegerField(default=20,
                                                             help_text='A ticket older than this shows as delayed.')
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name='+')
    updated_at = models.DateTimeField(auto_now=True)


class ServicePeriod(models.Model):
    """Breakfast, lunch, dinner... Reservations are only offered inside a
    reservable period; menus can be limited to periods."""
    business = models.ForeignKey('receptionist.Business', on_delete=models.CASCADE, related_name='service_periods')
    location = models.ForeignKey('receptionist.BusinessLocation', null=True, blank=True, on_delete=models.CASCADE,
                                 related_name='service_periods')
    name = models.CharField(max_length=60)
    days = models.JSONField(default=list, help_text='["mon", "tue", ...]')
    start_time = models.TimeField()
    end_time = models.TimeField(help_text='Last seating time is end minus the dining duration.')
    reservable = models.BooleanField(default=True)
    max_covers = models.PositiveIntegerField(null=True, blank=True, help_text='Guests that may be booked to start '
                                                                             'in this period per day (blank = tables only).')
    active = models.BooleanField(default=True)
    sort_order = models.SmallIntegerField(default=0)

    class Meta:
        ordering = ['sort_order', 'start_time', 'pk']


class RestaurantClosure(models.Model):
    """A closed day (holiday) or special hours for one date."""
    business = models.ForeignKey('receptionist.Business', on_delete=models.CASCADE, related_name='restaurant_closures')
    location = models.ForeignKey('receptionist.BusinessLocation', null=True, blank=True, on_delete=models.CASCADE,
                                 related_name='restaurant_closures')
    date = models.DateField()
    closed = models.BooleanField(default=True)
    open_time = models.TimeField(null=True, blank=True)
    close_time = models.TimeField(null=True, blank=True)
    note = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ['date']
        indexes = [models.Index(fields=['business', 'date'])]


# ── Menu ────────────────────────────────────────────────────────────────

class KitchenStation(models.Model):
    business = models.ForeignKey('receptionist.Business', on_delete=models.CASCADE, related_name='kitchen_stations')
    location = models.ForeignKey('receptionist.BusinessLocation', null=True, blank=True, on_delete=models.CASCADE,
                                 related_name='kitchen_stations')
    name = models.CharField(max_length=60)
    active = models.BooleanField(default=True)
    sort_order = models.SmallIntegerField(default=0)

    class Meta:
        ordering = ['sort_order', 'name']


class Menu(models.Model):
    business = models.ForeignKey('receptionist.Business', on_delete=models.CASCADE, related_name='menus')
    location = models.ForeignKey('receptionist.BusinessLocation', null=True, blank=True, on_delete=models.CASCADE,
                                 related_name='menus', help_text='Blank = every location.')
    name = models.CharField(max_length=100)
    description = models.CharField(max_length=500, blank=True)
    visible = models.BooleanField(default=False, help_text='Shown on the customer page.')
    active = models.BooleanField(default=True)
    service_periods = models.ManyToManyField(ServicePeriod, blank=True, related_name='menus')
    sort_order = models.SmallIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['sort_order', 'name']


class MenuCategory(models.Model):
    business = models.ForeignKey('receptionist.Business', on_delete=models.CASCADE, related_name='menu_categories')
    menu = models.ForeignKey(Menu, on_delete=models.CASCADE, related_name='categories')
    name = models.CharField(max_length=100)
    description = models.CharField(max_length=500, blank=True)
    sort_order = models.SmallIntegerField(default=0)

    class Meta:
        ordering = ['sort_order', 'name']


class MenuItem(models.Model):
    """A dish or drink. Allergens are structured: allergens_known=False means
    the restaurant has not stated them, and nobody (AI included) may say the
    item is free of anything."""
    STATUS_CHOICES = [('AVAILABLE', 'Available'), ('UNAVAILABLE', 'Unavailable')]
    ALLERGENS = ('gluten', 'crustaceans', 'eggs', 'fish', 'peanuts', 'soy', 'milk', 'tree_nuts', 'celery', 'mustard',
                 'sesame', 'sulphites', 'lupin', 'molluscs')
    DIETARY = ('vegetarian', 'vegan', 'halal', 'kosher', 'gluten_free', 'dairy_free', 'nut_free', 'spicy')
    business = models.ForeignKey('receptionist.Business', on_delete=models.CASCADE, related_name='menu_items')
    category = models.ForeignKey(MenuCategory, on_delete=models.CASCADE, related_name='items')
    name = models.CharField(max_length=150)
    description = models.TextField(blank=True, max_length=2000)
    price = models.DecimalField(**MONEY)
    allergens = models.JSONField(default=list, blank=True)
    allergens_known = models.BooleanField(default=False)
    allergen_note = models.CharField(max_length=300, blank=True)
    dietary = models.JSONField(default=list, blank=True)
    preparation_note = models.CharField(max_length=300, blank=True, help_text='For the kitchen; not public.')
    status = models.CharField(max_length=12, choices=STATUS_CHOICES, default='AVAILABLE')
    paused_until = models.DateTimeField(null=True, blank=True)
    available_from = models.DateField(null=True, blank=True)
    available_until = models.DateField(null=True, blank=True)
    service_periods = models.ManyToManyField(ServicePeriod, blank=True, related_name='menu_items',
                                             help_text='Blank = whenever the menu is served.')
    station = models.ForeignKey(KitchenStation, null=True, blank=True, on_delete=models.SET_NULL, related_name='items')
    visible = models.BooleanField(default=True)
    sort_order = models.SmallIntegerField(default=0)
    source_entry = models.ForeignKey('receptionist.KnowledgeEntry', null=True, blank=True, on_delete=models.SET_NULL,
                                     related_name='menu_items', help_text='Imported from this catalogue entry.')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['sort_order', 'name']
        indexes = [models.Index(fields=['business', 'status'])]


class ModifierGroup(models.Model):
    business = models.ForeignKey('receptionist.Business', on_delete=models.CASCADE, related_name='modifier_groups')
    item = models.ForeignKey(MenuItem, on_delete=models.CASCADE, related_name='modifier_groups')
    name = models.CharField(max_length=80)
    min_select = models.PositiveSmallIntegerField(default=0)
    max_select = models.PositiveSmallIntegerField(default=1)
    sort_order = models.SmallIntegerField(default=0)

    class Meta:
        ordering = ['sort_order', 'pk']

    @property
    def required(self):
        return self.min_select > 0


class ModifierOption(models.Model):
    business = models.ForeignKey('receptionist.Business', on_delete=models.CASCADE, related_name='modifier_options')
    group = models.ForeignKey(ModifierGroup, on_delete=models.CASCADE, related_name='options')
    name = models.CharField(max_length=80)
    price_delta = models.DecimalField(**MONEY, default=Decimal('0'))
    available = models.BooleanField(default=True)
    sort_order = models.SmallIntegerField(default=0)

    class Meta:
        ordering = ['sort_order', 'pk']


# ── Floor ───────────────────────────────────────────────────────────────

class DiningArea(models.Model):
    business = models.ForeignKey('receptionist.Business', on_delete=models.CASCADE, related_name='dining_areas')
    location = models.ForeignKey('receptionist.BusinessLocation', null=True, blank=True, on_delete=models.CASCADE,
                                 related_name='dining_areas')
    name = models.CharField(max_length=80)
    description = models.CharField(max_length=300, blank=True)
    visible = models.BooleanField(default=True, help_text='Customers may ask for this area.')
    active = models.BooleanField(default=True)
    sort_order = models.SmallIntegerField(default=0)

    class Meta:
        ordering = ['sort_order', 'name']


class RestaurantTable(models.Model):
    """A table. `status` is its live state on the floor; whether it is free
    for a future time is decided by allocations (ReservationTable), never by
    this field."""
    STATUS_CHOICES = [('AVAILABLE', 'Available'), ('RESERVED', 'Reserved'), ('OCCUPIED', 'Occupied'),
                      ('CLEANING', 'Cleaning'), ('OUT_OF_SERVICE', 'Out of service')]
    business = models.ForeignKey('receptionist.Business', on_delete=models.CASCADE, related_name='restaurant_tables')
    location = models.ForeignKey('receptionist.BusinessLocation', null=True, blank=True, on_delete=models.CASCADE,
                                 related_name='restaurant_tables')
    area = models.ForeignKey(DiningArea, on_delete=models.CASCADE, related_name='tables')
    number = models.CharField(max_length=20)
    min_seats = models.PositiveSmallIntegerField(default=1)
    max_seats = models.PositiveSmallIntegerField(default=2)
    status = models.CharField(max_length=15, choices=STATUS_CHOICES, default='AVAILABLE')
    reservable = models.BooleanField(default=True, help_text='Offered for advance bookings.')
    active = models.BooleanField(default=True)
    notes = models.CharField(max_length=300, blank=True)
    pos_x = models.PositiveSmallIntegerField(default=0, help_text='Floor plan grid column.')
    pos_y = models.PositiveSmallIntegerField(default=0, help_text='Floor plan grid row.')
    status_changed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['area__sort_order', 'number']
        constraints = [models.UniqueConstraint(fields=['business', 'location', 'number'], name='unique_table_number')]


class TableCombination(models.Model):
    """Tables the restaurant allows to be joined, e.g. 1+2 for 6 guests. Only
    defined combinations are used: never arbitrary ones."""
    business = models.ForeignKey('receptionist.Business', on_delete=models.CASCADE, related_name='table_combinations')
    location = models.ForeignKey('receptionist.BusinessLocation', null=True, blank=True, on_delete=models.CASCADE,
                                 related_name='table_combinations')
    name = models.CharField(max_length=60)
    tables = models.ManyToManyField(RestaurantTable, related_name='combinations')
    min_seats = models.PositiveSmallIntegerField(default=1)
    max_seats = models.PositiveSmallIntegerField()
    active = models.BooleanField(default=True)


# ── Reservations, waitlist, dining sessions ─────────────────────────────

class Reservation(models.Model):
    STATUS_CHOICES = [('REQUESTED', 'Requested'), ('PENDING', 'Pending confirmation'), ('CONFIRMED', 'Confirmed'),
                      ('CHECKED_IN', 'Checked in'), ('SEATED', 'Seated'), ('COMPLETED', 'Completed'),
                      ('CANCELLED', 'Cancelled'), ('NO_SHOW', 'No-show'), ('DECLINED', 'Declined')]
    SOURCE_CHOICES = [('CUSTOMER_PAGE', 'Customer page'), ('PORTAL', 'Customer portal'), ('AI', 'AI'),
                      ('STAFF', 'Staff'), ('WALK_IN', 'Walk-in'), ('PHONE', 'Phone'), ('REQUEST', 'Converted request')]
    business = models.ForeignKey('receptionist.Business', on_delete=models.CASCADE, related_name='reservations')
    location = models.ForeignKey('receptionist.BusinessLocation', null=True, blank=True, on_delete=models.SET_NULL,
                                 related_name='reservations')
    customer = models.ForeignKey('receptionist.Customer', null=True, blank=True, on_delete=models.SET_NULL,
                                 related_name='reservations')
    conversation = models.ForeignKey('receptionist.ChatConversation', null=True, blank=True, on_delete=models.SET_NULL,
                                     related_name='reservations')
    lead = models.ForeignKey('receptionist.CapturedLead', null=True, blank=True, on_delete=models.SET_NULL,
                             related_name='reservations')
    reference = models.CharField(max_length=12, unique=True)
    date = models.DateField(help_text='Local date at the location.')
    start_at = models.DateTimeField()
    end_at = models.DateTimeField()
    party_size = models.PositiveSmallIntegerField()
    service_period = models.ForeignKey(ServicePeriod, null=True, blank=True, on_delete=models.SET_NULL,
                                       related_name='reservations')
    area_preference = models.ForeignKey(DiningArea, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    name = models.CharField(max_length=150)
    phone = models.CharField(max_length=40, blank=True)
    email = models.EmailField(blank=True)
    special_requests = models.CharField(max_length=500, blank=True)
    occasion = models.CharField(max_length=100, blank=True)
    staff_notes = models.TextField(blank=True, max_length=2000)
    status = models.CharField(max_length=12, choices=STATUS_CHOICES, default='REQUESTED')
    source = models.CharField(max_length=14, choices=SOURCE_CHOICES, default='STAFF')
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name='+')
    confirmed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                     related_name='+')
    confirmed_at = models.DateTimeField(null=True, blank=True)
    cancellation_reason = models.CharField(max_length=300, blank=True)
    idempotency_key = models.CharField(max_length=64, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['start_at', 'pk']
        indexes = [models.Index(fields=['business', 'date']), models.Index(fields=['business', 'status'])]
        constraints = [models.UniqueConstraint(fields=['business', 'idempotency_key'],
                                               condition=~models.Q(idempotency_key=''),
                                               name='unique_reservation_idempotency')]


class DiningSession(models.Model):
    """A party at the restaurant: a walk-in or a seated reservation. Anonymous
    is fine - a walk-in is never forced to give details."""
    STATUS_CHOICES = [('SEATED', 'Seated'), ('ENDED', 'Ended')]
    business = models.ForeignKey('receptionist.Business', on_delete=models.CASCADE, related_name='dining_sessions')
    location = models.ForeignKey('receptionist.BusinessLocation', null=True, blank=True, on_delete=models.SET_NULL,
                                 related_name='dining_sessions')
    reservation = models.OneToOneField(Reservation, null=True, blank=True, on_delete=models.SET_NULL,
                                       related_name='session')
    customer = models.ForeignKey('receptionist.Customer', null=True, blank=True, on_delete=models.SET_NULL,
                                 related_name='dining_sessions')
    name = models.CharField(max_length=150, blank=True)
    party_size = models.PositiveSmallIntegerField()
    status = models.CharField(max_length=6, choices=STATUS_CHOICES, default='SEATED')
    seated_at = models.DateTimeField()
    expected_end_at = models.DateTimeField()
    ended_at = models.DateTimeField(null=True, blank=True)
    waiter = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                               related_name='+')
    notes = models.CharField(max_length=500, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name='+')

    class Meta:
        ordering = ['-seated_at']


class ReservationTable(models.Model):
    """One table held for one time range: the unit of allocation. A
    reservation or a dining session holds rows here; an active row blocks
    any overlapping active row for the same table (enforced by a lock in
    code and, on PostgreSQL, by an exclusion constraint)."""
    business = models.ForeignKey('receptionist.Business', on_delete=models.CASCADE, related_name='+')
    table = models.ForeignKey(RestaurantTable, on_delete=models.CASCADE, related_name='allocations')
    reservation = models.ForeignKey(Reservation, null=True, blank=True, on_delete=models.CASCADE,
                                    related_name='allocations')
    session = models.ForeignKey(DiningSession, null=True, blank=True, on_delete=models.CASCADE,
                                related_name='allocations')
    start_at = models.DateTimeField()
    end_at = models.DateTimeField()
    active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [models.Index(fields=['table', 'active', 'start_at'])]


class ReservationEvent(models.Model):
    business = models.ForeignKey('receptionist.Business', on_delete=models.CASCADE, related_name='+')
    reservation = models.ForeignKey(Reservation, on_delete=models.CASCADE, related_name='events')
    kind = models.CharField(max_length=20)       # CREATED STATUS RESCHEDULED TABLES NOTE CONVERTED
    from_status = models.CharField(max_length=12, blank=True)
    to_status = models.CharField(max_length=12, blank=True)
    actor = models.CharField(max_length=10)      # CUSTOMER STAFF AI SYSTEM
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                             related_name='+')
    note = models.CharField(max_length=500, blank=True)
    data = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['created_at', 'pk']


class WaitlistEntry(models.Model):
    STATUS_CHOICES = [('WAITING', 'Waiting'), ('NOTIFIED', 'Told a table is free'), ('SEATED', 'Seated'),
                      ('CANCELLED', 'Cancelled'), ('EXPIRED', 'Left / expired')]
    business = models.ForeignKey('receptionist.Business', on_delete=models.CASCADE, related_name='waitlist')
    location = models.ForeignKey('receptionist.BusinessLocation', null=True, blank=True, on_delete=models.SET_NULL,
                                 related_name='waitlist')
    customer = models.ForeignKey('receptionist.Customer', null=True, blank=True, on_delete=models.SET_NULL,
                                 related_name='waitlist_entries')
    conversation = models.ForeignKey('receptionist.ChatConversation', null=True, blank=True, on_delete=models.SET_NULL,
                                     related_name='+')
    name = models.CharField(max_length=150)
    phone = models.CharField(max_length=40, blank=True)
    email = models.EmailField(blank=True)
    party_size = models.PositiveSmallIntegerField()
    date = models.DateField()
    preferred_time = models.TimeField(null=True, blank=True)
    notify_by = models.CharField(max_length=10, blank=True, help_text='EMAIL, SMS or blank (no message).')
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default='WAITING')
    priority = models.SmallIntegerField(default=0, help_text='Higher is served first; then the order joined.')
    outcome = models.CharField(max_length=300, blank=True)
    reservation = models.ForeignKey(Reservation, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    source = models.CharField(max_length=14, default='STAFF')
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-priority', 'created_at', 'pk']


# ── Orders ──────────────────────────────────────────────────────────────

class Order(models.Model):
    TYPE_CHOICES = [('DINE_IN', 'Dine-in'), ('TAKEAWAY', 'Takeaway'), ('COLLECTION', 'Collection')]
    STATUS_CHOICES = [('DRAFT', 'Draft'), ('SUBMITTED', 'Submitted'), ('ACCEPTED', 'Accepted'),
                      ('IN_PREPARATION', 'In preparation'), ('READY', 'Ready'), ('SERVED', 'Served / collected'),
                      ('COMPLETED', 'Completed'), ('CANCELLED', 'Cancelled')]
    PAYMENT_CHOICES = [('UNPAID', 'Unpaid'), ('PENDING', 'Payment pending'), ('PAID', 'Paid'),
                       ('PARTIALLY_PAID', 'Partially paid'), ('FAILED', 'Payment failed'), ('REFUNDED', 'Refunded'),
                       ('PARTIALLY_REFUNDED', 'Partially refunded')]
    SOURCE_CHOICES = [('STAFF', 'Staff'), ('CUSTOMER_PAGE', 'Customer page'), ('PORTAL', 'Customer portal'),
                      ('APP', 'Customer app'), ('AI', 'AI')]
    business = models.ForeignKey('receptionist.Business', on_delete=models.CASCADE, related_name='orders')
    location = models.ForeignKey('receptionist.BusinessLocation', null=True, blank=True, on_delete=models.SET_NULL,
                                 related_name='orders')
    number = models.CharField(max_length=20)
    reference = models.CharField(max_length=12, unique=True, help_text='Customer-facing reference.')
    order_type = models.CharField(max_length=10, choices=TYPE_CHOICES)
    customer = models.ForeignKey('receptionist.Customer', null=True, blank=True, on_delete=models.SET_NULL,
                                 related_name='orders')
    session = models.ForeignKey(DiningSession, null=True, blank=True, on_delete=models.SET_NULL, related_name='orders')
    reservation = models.ForeignKey(Reservation, null=True, blank=True, on_delete=models.SET_NULL, related_name='orders')
    conversation = models.ForeignKey('receptionist.ChatConversation', null=True, blank=True, on_delete=models.SET_NULL,
                                     related_name='+')
    name = models.CharField(max_length=150, blank=True)
    phone = models.CharField(max_length=40, blank=True)
    email = models.EmailField(blank=True)
    pickup_at = models.DateTimeField(null=True, blank=True)
    notes = models.CharField(max_length=500, blank=True)
    status = models.CharField(max_length=15, choices=STATUS_CHOICES, default='DRAFT')
    payment_status = models.CharField(max_length=20, choices=PAYMENT_CHOICES, default='UNPAID')
    currency = models.CharField(max_length=3)
    subtotal = models.DecimalField(**MONEY, default=Decimal('0'))
    discount_total = models.DecimalField(**MONEY, default=Decimal('0'))
    discount_reason = models.CharField(max_length=200, blank=True)
    service_charge = models.DecimalField(**MONEY, default=Decimal('0'))
    tax_total = models.DecimalField(**MONEY, default=Decimal('0'))
    total = models.DecimalField(**MONEY, default=Decimal('0'))
    amount_paid = models.DecimalField(**MONEY, default=Decimal('0'))
    pricing = models.JSONField(default=dict, blank=True, help_text='Rates used, as text, for the record.')
    source = models.CharField(max_length=14, choices=SOURCE_CHOICES, default='STAFF')
    idempotency_key = models.CharField(max_length=64, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name='+')
    submitted_at = models.DateTimeField(null=True, blank=True)
    accepted_at = models.DateTimeField(null=True, blank=True)
    ready_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)
    cancellation_reason = models.CharField(max_length=300, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at', '-pk']
        indexes = [models.Index(fields=['business', 'status']), models.Index(fields=['business', 'created_at'])]
        constraints = [
            models.UniqueConstraint(fields=['business', 'number'], name='unique_order_number'),
            models.UniqueConstraint(fields=['business', 'idempotency_key'], condition=~models.Q(idempotency_key=''),
                                    name='unique_order_idempotency')]


class OrderLine(models.Model):
    """A snapshot: name, unit price and chosen options as they were when
    ordered. Changing the menu never changes an existing order."""
    KITCHEN_CHOICES = [('PENDING', 'Not started'), ('PREPARING', 'Preparing'), ('READY', 'Ready'),
                       ('SERVED', 'Served'), ('CANCELLED', 'Cancelled')]
    business = models.ForeignKey('receptionist.Business', on_delete=models.CASCADE, related_name='+')
    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name='lines')
    menu_item = models.ForeignKey(MenuItem, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    name = models.CharField(max_length=150)
    unit_price = models.DecimalField(**MONEY)
    modifiers = models.JSONField(default=list, blank=True,
                                 help_text='[{"group", "option", "option_id", "price_delta"}] as text amounts.')
    quantity = models.PositiveSmallIntegerField()
    line_total = models.DecimalField(**MONEY)
    note = models.CharField(max_length=300, blank=True)
    station = models.ForeignKey(KitchenStation, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    kitchen_status = models.CharField(max_length=10, choices=KITCHEN_CHOICES, default='PENDING')
    started_at = models.DateTimeField(null=True, blank=True)
    ready_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['pk']


class OrderEvent(models.Model):
    business = models.ForeignKey('receptionist.Business', on_delete=models.CASCADE, related_name='+')
    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name='events')
    kind = models.CharField(max_length=20)       # CREATED STATUS LINE PAYMENT NOTE
    from_status = models.CharField(max_length=20, blank=True)
    to_status = models.CharField(max_length=20, blank=True)
    actor = models.CharField(max_length=10)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                             related_name='+')
    note = models.CharField(max_length=500, blank=True)
    data = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['created_at', 'pk']


class PaymentRecord(models.Model):
    """A payment or refund. With no payment provider connected, the only way
    to create one is a staff member recording an offline payment (cash,
    card terminal, mobile money paid outside LeadGenius) - verified=False
    and the recording person are kept. Provider confirmations (future) set
    verified=True. No card data is ever stored."""
    METHOD_CHOICES = [('CASH', 'Cash'), ('CARD_TERMINAL', 'Card (own terminal)'), ('MOBILE_MONEY', 'Mobile money'),
                      ('BANK_TRANSFER', 'Bank transfer'), ('OTHER', 'Other'), ('PROVIDER', 'Payment provider')]
    KIND_CHOICES = [('PAYMENT', 'Payment'), ('REFUND', 'Refund')]
    business = models.ForeignKey('receptionist.Business', on_delete=models.CASCADE, related_name='payment_records')
    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name='payments')
    kind = models.CharField(max_length=7, choices=KIND_CHOICES, default='PAYMENT')
    method = models.CharField(max_length=14, choices=METHOD_CHOICES)
    amount = models.DecimalField(**MONEY)
    currency = models.CharField(max_length=3)
    reference = models.CharField(max_length=100, blank=True, help_text='Receipt or transaction number.')
    offline = models.BooleanField(default=True)
    verified = models.BooleanField(default=False, help_text='Confirmed by a payment provider.')
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                    related_name='+')
    note = models.CharField(max_length=300, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['created_at', 'pk']
