"""
Liveness/readiness endpoints for Fly.io's health checker (see fly.toml).

Deliberately two separate, narrow checks rather than one "is everything
fine" endpoint:

- /health/ (liveness) - is this process up and able to respond at all.
  Must stay cheap: Fly polls this frequently, and a slow/expensive check
  here just adds load exactly when the app is already struggling. No
  database, broker, or external API calls.
- /ready/ (readiness) - can this process serve meaningful traffic right
  now. Checks only what the app cannot function without: the database and
  the Celery broker. Deliberately does NOT call Groq, Stripe, or LeadPulse
  - those are external, rate-limited/paid APIs with no business being hit
  by a health checker polling every few seconds, and their unavailability
  doesn't mean this process itself is unhealthy (chat/crawl already
  degrade gracefully when they're down - see receptionist/chatbot.py and
  tasks.py).

Both return plain, machine-readable JSON - no stack traces, no connection
strings, no environment values, nothing about internal topology.
"""
from django.conf import settings
from django.db import connection
from django.http import JsonResponse


def health(request):
    return JsonResponse({"status": "ok"})


def ready(request):
    checks = {}
    overall_ok = True

    try:
        with connection.cursor() as cur:
            cur.execute("SELECT 1")
        checks["database"] = "ok"
    except Exception:
        checks["database"] = "error"
        overall_ok = False

    try:
        import redis
        client = redis.from_url(settings.CELERY_BROKER_URL, socket_connect_timeout=2, socket_timeout=2)
        client.ping()
        checks["broker"] = "ok"
    except Exception:
        checks["broker"] = "error"
        overall_ok = False

    status_code = 200 if overall_ok else 503
    return JsonResponse({"status": "ok" if overall_ok else "unavailable", "checks": checks}, status=status_code)
