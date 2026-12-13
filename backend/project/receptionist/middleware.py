"""
The chatbot widget (Phase 4) runs on arbitrary third-party sites, so its
public endpoints must accept cross-origin requests from any origin — that's
inherent to what an embeddable widget is, the same as Intercom/Drift/Crisp.
The rest of the API stays on the restrictive CORS_ALLOWED_ORIGINS list in
settings.py; this middleware only opens up the specific widget-facing paths.
"""
import re

PUBLIC_WIDGET_PATH_RE = re.compile(
    r'^/api/receptionist/businesses/\d+/(chat|bots|persona|widget-seen|conversations/\d+)/?$'
)


class PublicWidgetCorsMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if PUBLIC_WIDGET_PATH_RE.match(request.path) or re.fullmatch(r'/api/receptionist/installations/[0-9a-f-]{36}/widget/', request.path):
            # Some of these paths are also staff endpoints (the bot list, a
            # conversation). When the request comes from one of the app's own
            # origins, django-cors-headers has already answered for it
            # (including the Authorization header staff send): keep that.
            if response.has_header('Access-Control-Allow-Origin'):
                return response
            response['Access-Control-Allow-Origin'] = '*'
            response['Access-Control-Allow-Methods'] = 'GET, POST, OPTIONS'
            response['Access-Control-Allow-Headers'] = 'Content-Type, X-Visitor-ID'
        return response
