"""The page a customer opens from a verification email or SMS (public, by
one-time token). GET only shows the question - link scanners that pre-fetch
URLs must not verify anything; the customer presses Confirm (POST)."""
from django.http import HttpResponse
from django.utils.html import escape
from django.views.decorators.csrf import csrf_exempt

from .messaging import verification

PAGE = """<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex"><title>Confirm your contact details</title>
<style>body{{font-family:system-ui,sans-serif;max-width:28rem;margin:4rem auto;padding:0 1rem;color:#111}}
button{{font-size:1rem;padding:.7rem 1.2rem;border:0;border-radius:.5rem;background:#0e7490;color:#fff;cursor:pointer}}</style>
</head><body><h1 style="font-size:1.3rem">{title}</h1><p>{body}</p>{form}</body></html>"""


def _page(title, body, form='', status=200):
    response = HttpResponse(PAGE.format(title=escape(title), body=escape(body), form=form), status=status)
    response['Cache-Control'] = 'no-store'
    response['Referrer-Policy'] = 'no-referrer'
    response['X-Robots-Tag'] = 'noindex'
    return response


@csrf_exempt
def verify_contact_page(request, token):
    found = verification.find_by_token(token)
    if found is None:
        return _page('Link not valid', 'This confirmation link is not valid.', status=404)
    if request.method == 'POST':
        try:
            verification.confirm_token(token)
        except verification.VerificationError as exc:
            return _page('Could not confirm', exc.message, status=exc.status)
        return _page('Confirmed', f'Thank you. {found.business.name} now knows this contact is yours.')
    if request.method != 'GET':
        return _page('Not allowed', 'Use the button on this page.', status=405)
    if found.status != 'PENDING':
        return _page('Already used', 'This link has already been used or has expired.', status=409)
    what = 'email address' if found.contact.kind == 'EMAIL' else 'phone number'
    return _page(f'Confirm your {what}',
                 f'{found.business.name} asked to confirm that {found.contact.value} is yours.',
                 form='<form method="post"><button type="submit">Yes, this is mine</button></form>')
