"""Apple's HTTPS form-post handoff to the mobile authentication session.

This endpoint never authenticates a user. The app checks its random state and
then sends the signed identity token to the existing AppleAuthView for verification.
"""
from urllib.parse import urlencode

from django.http import HttpResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST


@csrf_exempt  # Apple's cross-origin form POST cannot carry a Django CSRF cookie.
@require_POST
def apple_mobile_callback(request):
    # Fixed destination: callback data cannot choose an arbitrary redirect URL.
    fields = {key: request.POST[key] for key in
              ('state', 'id_token', 'user', 'error') if key in request.POST}
    if not fields.get('state') or not (fields.get('id_token') or fields.get('error')):
        return HttpResponse('Invalid authentication callback.', status=400)
    response = HttpResponse(status=302)
    response['Location'] = 'leadgenius-auth://callback?' + urlencode(fields)
    response['Cache-Control'] = 'no-store'
    response['Referrer-Policy'] = 'no-referrer'
    return response
