"""
Structured business information (KnowledgeEntry) -> validated data ->
plain structured text for the existing chunking / retrieval pipeline.

Each kind has a small, explicit schema. Validation is strict about types,
lengths and allowed keys (the text ends up in the receptionist's prompt
context, so nothing unbounded or unexpected gets through), and rendering
is deterministic, so an unchanged entry always produces the same content
hash and re-saving it never re-embeds anything.
"""
import re
from decimal import Decimal, InvalidOperation

DAYS = ['mon', 'tue', 'wed', 'thu', 'fri', 'sat', 'sun']
DAY_NAMES = {'mon': 'Monday', 'tue': 'Tuesday', 'wed': 'Wednesday', 'thu': 'Thursday',
             'fri': 'Friday', 'sat': 'Saturday', 'sun': 'Sunday'}
_TIME = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")
MAX_LIST_ITEMS = 100
MAX_SHORT = 200
MAX_LONG = 2000


class EntryValidationError(ValueError):
    def __init__(self, errors):
        super().__init__('; '.join(f"{k}: {v}" for k, v in errors.items()))
        self.errors = errors


def _text(value, field, errors, max_length=MAX_SHORT, required=False):
    if value is None or value == '':
        if required:
            errors[field] = 'This field is required.'
        return ''
    if not isinstance(value, (str, int, float)):
        errors[field] = 'Must be text.'
        return ''
    value = str(value).strip()
    if len(value) > max_length:
        errors[field] = f'Must be at most {max_length} characters.'
    return value[:max_length]


def _price(value, field, errors):
    if value in (None, ''):
        return ''
    try:
        amount = Decimal(str(value).replace(',', '').strip())
    except (InvalidOperation, ValueError):
        errors[field] = 'Must be a number, e.g. 25000 or 12.50.'
        return ''
    if amount < 0 or amount > Decimal('1000000000000'):
        errors[field] = 'Must be between 0 and 1,000,000,000,000.'
        return ''
    return format(amount.normalize(), 'f') if amount == amount.to_integral() else str(amount.quantize(Decimal('0.01')))


def _currency(value, field, errors):
    value = _text(value, field, errors, max_length=8)
    if value and not re.fullmatch(r"[A-Za-z$£€¥₦₹]{1,8}", value):
        errors[field] = 'Use a currency code such as UGX, USD or KES.'
        return ''
    return value.upper() if value.isalpha() else value


def _string_list(value, field, errors):
    if value in (None, ''):
        return []
    if isinstance(value, str):
        value = [part for part in re.split(r"[,\n]", value)]
    if not isinstance(value, list):
        errors[field] = 'Must be a list.'
        return []
    items = [str(item).strip()[:MAX_SHORT] for item in value if str(item).strip()]
    if len(items) > MAX_LIST_ITEMS:
        errors[field] = f'At most {MAX_LIST_ITEMS} items.'
    return items[:MAX_LIST_ITEMS]


MAX_SPECS = 30
MAX_VARIANTS = 30


def _pairs(value, field, errors):
    """[{"name": "Size", "value": "30cm"}, ...] - specifications."""
    if value in (None, '', []):
        return []
    if not isinstance(value, list) or len(value) > MAX_SPECS:
        errors[field] = f'Give up to {MAX_SPECS} specifications as name and value.'
        return []
    clean = []
    for index, item in enumerate(value):
        item = item if isinstance(item, dict) else {}
        name = _text(item.get('name'), f'{field}[{index}].name', errors, max_length=80, required=True)
        val = _text(item.get('value'), f'{field}[{index}].value', errors, max_length=MAX_SHORT, required=True)
        if name and val:
            clean.append({'name': name, 'value': val})
    return clean


def _variants(value, errors):
    """[{"name": "Large", "price": "30000", "available": true}, ...]"""
    if value in (None, '', []):
        return []
    if not isinstance(value, list) or len(value) > MAX_VARIANTS:
        errors['variants'] = f'Give up to {MAX_VARIANTS} variants.'
        return []
    clean = []
    for index, item in enumerate(value):
        item = item if isinstance(item, dict) else {}
        name = _text(item.get('name'), f'variants[{index}].name', errors, max_length=100, required=True)
        row = {'name': name, 'price': _price(item.get('price'), f'variants[{index}].price', errors)}
        if item.get('available') is False:
            row['available'] = False
        if name:
            clean.append({k: v for k, v in row.items() if v != ''})
    return clean


def _hours(value, errors):
    """{"mon": [{"open": "09:00", "close": "17:00"}], "sun": []} - a missing
    day means "not stated", an empty list means closed."""
    if not isinstance(value, dict):
        errors['days'] = 'Give opening hours per day.'
        return {}
    clean = {}
    for day, periods in value.items():
        if day not in DAYS:
            errors['days'] = f'Unknown day "{day}". Use mon, tue, wed, thu, fri, sat, sun.'
            continue
        if periods is None:
            continue
        if not isinstance(periods, list) or len(periods) > 4:
            errors['days'] = f'{DAY_NAMES[day]}: give up to 4 opening periods.'
            continue
        clean_periods = []
        for period in periods:
            if not isinstance(period, dict):
                errors['days'] = f'{DAY_NAMES[day]}: each period needs "open" and "close".'
                continue
            opens, closes = str(period.get('open', '')).strip(), str(period.get('close', '')).strip()
            if not (_TIME.match(opens) and _TIME.match(closes)):
                errors['days'] = f'{DAY_NAMES[day]}: use 24-hour times like 09:00 and 17:30.'
                continue
            if closes == opens:
                errors['days'] = f'{DAY_NAMES[day]}: closing time must differ from opening time.'
                continue
            clean_periods.append({'open': opens.zfill(5), 'close': closes.zfill(5)})
        clean[day] = clean_periods
    if not clean and 'days' not in errors:
        errors['days'] = 'Add hours for at least one day.'
    return {day: clean[day] for day in DAYS if day in clean}


def validate(kind, title, body, data):
    """Returns (title, body, data) cleaned, or raises EntryValidationError."""
    errors = {}
    data = data if isinstance(data, dict) else {}
    title = _text(title, 'title', errors, max_length=300, required=kind != 'HOURS')
    body = _text(body, 'body', errors, max_length=20000)
    clean = {}
    if kind == 'FAQ':
        if not body:
            errors['body'] = 'Write the answer customers should get.'
    elif kind in ('PRODUCT', 'SERVICE'):
        clean['price'] = _price(data.get('price'), 'price', errors)
        clean['currency'] = _currency(data.get('currency'), 'currency', errors)
        clean['price_note'] = _text(data.get('price_note'), 'price_note', errors)
        clean['availability'] = _text(data.get('availability'), 'availability', errors)
        clean['duration'] = _text(data.get('duration'), 'duration', errors) if kind == 'SERVICE' else ''
        # Phase 5 catalogue (docs/CUSTOMER_EXPERIENCE.md §5): a price range
        # ("from - to"), specifications and variants. All optional, so entries
        # saved before Phase 5 validate and render exactly as before.
        clean['price_max'] = _price(data.get('price_max'), 'price_max', errors)
        if clean['price_max'] and not clean['price']:
            errors['price'] = 'Give the lowest price too, or remove the upper price.'
        elif clean['price_max'] and clean['price'] and Decimal(clean['price_max']) <= Decimal(clean['price']):
            errors['price_max'] = 'The upper price must be more than the lowest price.'
        clean['specs'] = _pairs(data.get('specs'), 'specs', errors)
        clean['variants'] = _variants(data.get('variants'), errors)
        if (clean['price'] or any(v.get('price') for v in clean['variants'])) and not clean['currency']:
            errors['currency'] = 'Add the currency for this price.'
        if not body and not clean['price'] and not clean['price_note']:
            errors['body'] = 'Describe it or give a price.'
    elif kind == 'POLICY':
        if not body:
            errors['body'] = 'Write the policy.'
    elif kind == 'HOURS':
        clean['days'] = _hours(data.get('days'), errors)
        title = title or 'Opening hours'
    elif kind == 'PRICING':
        items = data.get('items')
        if not isinstance(items, list) or not items:
            errors['items'] = 'Add at least one item with a price.'
            items = []
        clean_items = []
        for index, item in enumerate(items[:MAX_LIST_ITEMS]):
            item = item if isinstance(item, dict) else {}
            name = _text(item.get('name'), f'items[{index}].name', errors, required=True)
            price = _price(item.get('price'), f'items[{index}].price', errors)
            if not price:
                errors.setdefault(f'items[{index}].price', 'Add a price.')
            clean_items.append({
                'name': name, 'price': price,
                'currency': _currency(item.get('currency') or data.get('currency'), f'items[{index}].currency', errors),
                'unit': _text(item.get('unit'), f'items[{index}].unit', errors, max_length=50),
            })
        clean['items'] = clean_items
        clean['currency'] = _currency(data.get('currency'), 'currency', errors)
        if any(i['price'] and not i['currency'] for i in clean_items):
            errors['currency'] = 'Add the currency for these prices.'
    elif kind == 'DELIVERY':
        clean['areas'] = _string_list(data.get('areas'), 'areas', errors)
        clean['excluded_areas'] = _string_list(data.get('excluded_areas'), 'excluded_areas', errors)
        clean['fee'] = _price(data.get('fee'), 'fee', errors)
        clean['currency'] = _currency(data.get('currency'), 'currency', errors)
        clean['fee_note'] = _text(data.get('fee_note'), 'fee_note', errors)
        clean['time'] = _text(data.get('time'), 'time', errors)
        if clean['fee'] and not clean['currency']:
            errors['currency'] = 'Add the currency for the delivery fee.'
        if not (clean['areas'] or body):
            errors['areas'] = 'List the areas you deliver to, or describe your delivery.'
    elif kind == 'LOCATION':
        for key, limit in (('address', 500), ('city', MAX_SHORT), ('phone', 50), ('email', 254),
                           ('directions', MAX_LONG), ('map_url', 2048), ('hours_note', MAX_SHORT)):
            clean[key] = _text(data.get(key), key, errors, max_length=limit)
        if clean['map_url'] and not re.match(r"^https?://", clean['map_url']):
            errors['map_url'] = 'Must start with http:// or https://.'
        if not (clean['address'] or clean['city']):
            errors['address'] = 'Give the address or at least the town or city.'
    elif kind == 'GENERAL':
        if not body:
            errors['body'] = 'Write the information.'
    else:
        errors['kind'] = 'Unknown kind.'
    if errors:
        raise EntryValidationError(errors)
    return title, body, {k: v for k, v in clean.items() if v not in ('', [], {})}


def _money(price, currency):
    if not price:
        return ''
    try:
        amount = Decimal(price)
        formatted = f"{amount:,.0f}" if amount == amount.to_integral() else f"{amount:,.2f}"
    except InvalidOperation:
        formatted = price
    symbol = currency if currency and not currency.isalpha() else ''
    return f"{symbol}{formatted}" if symbol else f"{currency} {formatted}".strip()


def _clock(value):
    hours, minutes = (int(part) for part in value.split(':'))
    suffix = 'am' if hours < 12 else 'pm'
    hours12 = hours % 12 or 12
    return f"{hours12}{suffix}" if minutes == 0 else f"{hours12}:{minutes:02d}{suffix}"


def render(entry_kind, title, body, data, business_name=''):
    """Deterministic structured text (markdown-style heading first, one
    fact per line) that chunk_structured_text and the conflict scanner
    both read well."""
    lines = []
    if entry_kind == 'FAQ':
        lines += [f"# {title}", body]
    elif entry_kind in ('PRODUCT', 'SERVICE'):
        lines.append(f"# {title}")
        if body:
            lines.append(body)
        price = _money(data.get('price', ''), data.get('currency', ''))
        if price:
            lines.append(f"{title} price: {price}" + (f" ({data['price_note']})" if data.get('price_note') else ''))
        elif data.get('price_note'):
            lines.append(f"{title} price: {data['price_note']}")
        if data.get('price_max'):
            lines.append(f"{title} price range: {_money(data.get('price', ''), data.get('currency', ''))} to "
                         f"{_money(data['price_max'], data.get('currency', ''))}")
        for variant in data.get('variants', []):
            vprice = _money(variant.get('price', ''), data.get('currency', ''))
            state = ' (not available)' if variant.get('available') is False else ''
            lines.append(f"{title} - {variant['name']}" + (f": {vprice}" if vprice else '') + state)
        for spec in data.get('specs', []):
            lines.append(f"{spec['name']}: {spec['value']}")
        if data.get('duration'):
            lines.append(f"Duration: {data['duration']}")
        if data.get('availability'):
            lines.append(f"Availability: {data['availability']}")
    elif entry_kind == 'HOURS':
        lines.append(f"# {title or 'Opening hours'}")
        for day in DAYS:
            if day not in data.get('days', {}):
                continue
            periods = data['days'][day]
            text = ', '.join(f"{_clock(p['open'])} - {_clock(p['close'])}" for p in periods) if periods else 'Closed'
            lines.append(f"{DAY_NAMES[day]}: {text}")
        if body:
            lines.append(body)
    elif entry_kind == 'PRICING':
        lines.append(f"# {title}")
        if body:
            lines.append(body)
        for item in data.get('items', []):
            unit = f" per {item['unit']}" if item.get('unit') else ''
            lines.append(f"{item['name']}: {_money(item['price'], item.get('currency', ''))}{unit}")
    elif entry_kind == 'DELIVERY':
        lines.append(f"# {title or 'Delivery'}")
        if data.get('areas'):
            lines.append(f"We deliver to: {', '.join(data['areas'])}.")
        if data.get('excluded_areas'):
            lines.append(f"We do not deliver to: {', '.join(data['excluded_areas'])}.")
        fee = _money(data.get('fee', ''), data.get('currency', ''))
        if fee:
            lines.append(f"Delivery fee: {fee}" + (f" ({data['fee_note']})" if data.get('fee_note') else ''))
        elif data.get('fee_note'):
            lines.append(f"Delivery fee: {data['fee_note']}")
        if data.get('time'):
            lines.append(f"Delivery time: {data['time']}")
        if body:
            lines.append(body)
    elif entry_kind == 'LOCATION':
        lines.append(f"# {title}")
        address = ', '.join(part for part in (data.get('address'), data.get('city')) if part)
        if address:
            lines.append(f"Address: {address}")
        for key, label in (('phone', 'Phone'), ('email', 'Email'), ('hours_note', 'Hours'),
                           ('directions', 'Directions'), ('map_url', 'Map')):
            if data.get(key):
                lines.append(f"{label}: {data[key]}")
        if body:
            lines.append(body)
    else:  # POLICY, GENERAL
        lines += [f"# {title}", body]
    return '\n'.join(line.strip() for line in lines if line and line.strip())
