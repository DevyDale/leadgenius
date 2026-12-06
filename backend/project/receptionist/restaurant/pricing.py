"""
The pricing engine (docs/RESTAURANT_OPERATIONS.md §15). The only place an
order's money is computed; clients display what it returns.

* Exact decimal arithmetic (Decimal, never float). Menu prices and option
  deltas have at most 2 decimals; amounts are rounded once, ROUND_HALF_UP,
  to the currency's minor unit (0 decimals for UGX, RWF, JPY..., else 2).
* line = (unit price + chosen option deltas) x quantity
* subtotal = sum of lines
* discount (staff only) = an amount, or a percentage of the subtotal;
  never more than the subtotal; a reason is required
* service charge = rate% of (subtotal - discount), if configured, only for
  dine-in orders when the restaurant set it so
* tax = the rate the restaurant configured (0 unless it set one - no rate
  is ever assumed) on (subtotal - discount). Inclusive prices: the tax
  contained in that amount is shown and the total is unchanged. Exclusive
  prices: the tax is added. The service charge is not taxed here; where a
  jurisdiction taxes it, that needs a setting first (see Limitations).
* total = subtotal - discount + service charge (+ tax when exclusive)
"""
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from . import RestaurantError

ZERO_DECIMAL = {'UGX', 'RWF', 'BIF', 'JPY', 'KRW', 'VND', 'CLP', 'XOF', 'XAF', 'GNF', 'KMF', 'PYG', 'DJF', 'ISK',
                'VUV', 'XPF'}
HUNDRED = Decimal('100')


def quantum(currency):
    return Decimal('1') if currency in ZERO_DECIMAL else Decimal('0.01')


def round_money(amount, currency):
    return Decimal(amount).quantize(quantum(currency), rounding=ROUND_HALF_UP)


def line_total(unit_price, option_deltas, quantity):
    unit = Decimal(unit_price) + sum((Decimal(d) for d in option_deltas), Decimal('0'))
    if unit < 0:
        raise RestaurantError('An item cannot cost less than nothing.', 'bad_price')
    return unit, unit * quantity


def discount_amount(subtotal, discount, currency):
    """discount: None, {'amount': '500'} or {'percent': '10'}."""
    if not discount:
        return Decimal('0')
    if not isinstance(discount, dict) or any(isinstance(v, (bool, float)) for v in discount.values()):
        raise RestaurantError('Give the discount as an amount or a percentage (as text).',
                              fields={'discount': 'Invalid discount.'})
    try:
        return _discount(subtotal, discount, currency)
    except (InvalidOperation, ValueError, TypeError):
        raise RestaurantError('Give the discount as an amount or a percentage.', fields={'discount': 'Invalid.'})


def _discount(subtotal, discount, currency):
    if 'percent' in discount:
        pct = Decimal(str(discount['percent']))
        if not Decimal('0') <= pct <= HUNDRED:
            raise RestaurantError('A discount percentage from 0 to 100.', fields={'discount': 'From 0 to 100.'})
        value = round_money(subtotal * pct / HUNDRED, currency)
    else:
        value = Decimal(str(discount.get('amount', '0')))
        if value < 0:
            raise RestaurantError('A discount cannot be negative.', fields={'discount': 'Cannot be negative.'})
        if value != round_money(value, currency):
            raise RestaurantError('The discount has too many decimals for this currency.',
                                  fields={'discount': 'Too many decimals.'})
    if value > subtotal:
        raise RestaurantError('A discount cannot be more than the order.', fields={'discount': 'More than the order.'})
    return value


def compute(lines, *, settings, order_type, discount=None):
    """lines: [(unit_price, [option deltas], quantity)]. Returns a dict of
    Decimals plus 'pricing' (the rates used, as text, for the record)."""
    currency = settings.currency
    subtotal = Decimal('0')
    priced = []
    for unit_price, deltas, qty in lines:
        unit, total = line_total(unit_price, deltas, qty)
        priced.append((unit, total))
        subtotal += total
    subtotal = round_money(subtotal, currency)
    disc = discount_amount(subtotal, discount, currency)
    net = subtotal - disc
    service_rate = Decimal(settings.service_charge_rate or 0)
    applies = service_rate > 0 and (order_type == 'DINE_IN' or not settings.service_charge_dine_in_only)
    service = round_money(net * service_rate / HUNDRED, currency) if applies else Decimal('0')
    tax_rate = Decimal(settings.tax_rate or 0)
    if tax_rate > 0:
        if settings.tax_inclusive:
            tax = round_money(net * tax_rate / (HUNDRED + tax_rate), currency)
        else:
            tax = round_money(net * tax_rate / HUNDRED, currency)
    else:
        tax = Decimal('0')
    total = net + service + (Decimal('0') if settings.tax_inclusive else tax)
    return {'lines': priced, 'subtotal': subtotal, 'discount_total': disc, 'service_charge': service,
            'tax_total': tax, 'total': round_money(total, currency), 'currency': currency,
            'pricing': {'currency': currency, 'tax_rate': str(tax_rate.normalize()) if tax_rate else '0',
                        'tax_inclusive': settings.tax_inclusive, 'tax_label': settings.tax_label or 'Tax',
                        'service_charge_rate': str(service_rate.normalize()) if applies else '0',
                        'rounding': 'ROUND_HALF_UP to ' + str(quantum(currency))}}


def fmt(amount, currency):
    """Text for an amount in its currency's minor unit ('70000' for UGX,
    '12.50' for USD), the same on every database."""
    return str(round_money(amount, currency))


def as_text(amounts, currency):
    return {k: fmt(v, currency) for k, v in amounts.items() if isinstance(v, Decimal)}
