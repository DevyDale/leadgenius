"""
Django settings for LeadGenius — FINAL VERSION
Works perfectly with frontend/ folder outside Django project
No errors · No caching · HTTPS ready · Templates load instantly
"""

from pathlib import Path
import json
import os
import dj_database_url
from dotenv import load_dotenv

# =============================================================================
# PROJECT STRUCTURE — THIS IS THE KEY FIX
# =============================================================================
# Your folder structure:
# LeadGenius/
# └── backend/          ← Django project (this file is here)
#     ├── backend/      ← Django project folder
#     └── frontend/     ← Your HTML files (auth1.html, receptionist.html, etc.)

BASE_DIR = Path(__file__).resolve().parent.parent  # backend/project
FRONTEND_DIR = BASE_DIR / "frontend"               # backend/project/frontend

# Load environment variables. .env.local (git-ignored, developer-specific -
# e.g. pointing DATABASE_URL at a local Postgres instead of the shared
# Supabase project) takes priority over .env when present, for every entry
# point that imports these settings - not just manage.py. This used to be
# special-cased inside manage.py's main() only (loaded before Django settings
# were even imported), so any OTHER entry point - celery -A project worker,
# gunicorn, daphne/asgi - never saw .env.local at all and silently fell back
# to .env instead, ending up pointed at a completely different database than
# the web process. That divergence, not Celery's connection handling, was the
# actual cause of a persistent worker behaving differently from `manage.py
# shell`: they were never talking to the same database. Centralizing the
# load here means every process that imports project.settings resolves the
# same way.
_env_local = BASE_DIR / ".env.local"
if _env_local.exists():
    load_dotenv(dotenv_path=_env_local)
load_dotenv()  # .env - fills in anything .env.local didn't set; never overrides it

# =============================================================================
# CORE SETTINGS
# =============================================================================
# DEBUG now defaults to False (was "True") - every security setting below
# (HSTS, secure cookies, SSL redirect) is conditioned on `not DEBUG`, so
# the old default meant any deployment that simply forgot to set DEBUG at
# all would silently run with debug error pages (full tracebacks, local
# variables, settings values) AND every one of those protections off, with
# nothing in the deployment failing loudly to say so. Local dev is
# unaffected - .env already sets DEBUG=True explicitly.
DEBUG = os.environ.get("DEBUG", "False").lower() == "true"

SECRET_KEY = os.environ.get("SECRET_KEY")
if not SECRET_KEY:
    if DEBUG:
        # Fine for a throwaway local run with no .env configured at all -
        # never reused between runs, so an old session/token/CSRF signature
        # just stops validating rather than silently trusting a key anyone
        # can read from this file.
        import secrets as _secrets
        SECRET_KEY = _secrets.token_urlsafe(50)
    else:
        # Failing loudly here is the point: a hardcoded fallback secret
        # (this file's previous "django-insecure-change-me-in-production")
        # sitting in the repository is a secret anyone with read access to
        # the code already has - signing sessions, CSRF tokens and password
        # reset links with it in a real deployment that forgot to set
        # SECRET_KEY would be silently insecure instead of refusing to start.
        raise RuntimeError(
            "SECRET_KEY environment variable is required when DEBUG=False. "
            "Generate one (e.g. `python -c \"import secrets; print(secrets.token_urlsafe(50))\"`) "
            "and set it in the production environment."
        )

ALLOWED_HOSTS = os.environ.get(
    "ALLOWED_HOSTS",
    # 10.0.2.2 is the fixed alias the Android emulator uses to reach the
    # host machine's localhost - added so the Flutter app's dev builds can
    # reach this same Django backend from the emulator.
    "127.0.0.1,localhost,10.0.2.2"
).split(",")

CSRF_TRUSTED_ORIGINS = [
    "http://localhost:8000",
    "http://127.0.0.1:8000",
    "https://localhost:8000",
    "https://127.0.0.1:8000",
    "https://*.fly.dev",
] + [o.strip() for o in os.environ.get("EXTRA_CSRF_TRUSTED_ORIGINS", "").split(",") if o.strip()]

# =============================================================================
# SECURITY
# =============================================================================
SECURE_BROWSER_XSS_FILTER = True
SECURE_CONTENT_TYPE_NOSNIFF = True
# HSTS for this host is on in production. Covering every subdomain and asking
# browsers to preload the domain are hard to undo, so they are opt-in once the
# production domain and its subdomains are known to be HTTPS-only
# (production readiness audit SEC-10; PRODUCTION_DEPLOYMENT_RUNBOOK.md).
SECURE_HSTS_SECONDS = int(os.environ.get("SECURE_HSTS_SECONDS", "31536000")) if not DEBUG else 0
SECURE_HSTS_INCLUDE_SUBDOMAINS = os.environ.get("SECURE_HSTS_INCLUDE_SUBDOMAINS", "False").lower() == "true"
SECURE_HSTS_PRELOAD = os.environ.get("SECURE_HSTS_PRELOAD", "False").lower() == "true"
SESSION_COOKIE_SECURE = not DEBUG
CSRF_COOKIE_SECURE = not DEBUG
SECURE_SSL_REDIRECT = not DEBUG
# Fly.io (already trusted above via CSRF_TRUSTED_ORIGINS's *.fly.dev) and any
# equivalent reverse proxy/CDN terminates TLS at its own edge and forwards
# plain HTTP internally, setting X-Forwarded-Proto to say what the original
# client connection actually was. Without this, Django's own view of the
# connection is always "http" behind such a proxy, so SECURE_SSL_REDIRECT
# (above) would redirect every single request - including ones that were
# already HTTPS at the edge - in an infinite loop, taking the whole app
# down in exactly the deployment this file's own CSRF config targets. Only
# safe because that proxy is a trust boundary a client can't bypass to
# forge this header directly - if ever deployed with no such proxy in
# front, this must come out.
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

# =============================================================================
# APPLICATIONS
# =============================================================================
INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django_extensions",  # For runserver_plus

    # Third-party
    "rest_framework",
    "rest_framework.authtoken",
    "corsheaders",
    "django_celery_results",
    "django_celery_beat",
    "channels",
    "channels_redis",

    # Local apps
    "accounts",
    "lead",
    "campaign",
    "interaction",
    "daleai",
    "receptionist",
]

# =============================================================================
# MIDDLEWARE
# =============================================================================
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    # Must wrap corsheaders.CorsMiddleware, not follow it: corsheaders
    # short-circuits OPTIONS preflight requests internally (builds its own
    # HttpResponse and returns without calling the next middleware at all),
    # so anything placed after it never sees preflight requests.
    "receptionist.middleware.PublicWidgetCorsMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

# =============================================================================
# URLS & ASGI
# =============================================================================
ROOT_URLCONF = "project.urls"
WSGI_APPLICATION = "project.wsgi.application"
ASGI_APPLICATION = "project.asgi.application"

# =============================================================================
# TEMPLATES — THIS IS THE CRITICAL FIX
# =============================================================================
TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [FRONTEND_DIR / "templates"],        # ← Points to your frontend/templates/ folder
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

# The app connects through Supabase's Supavisor pooler (DATABASE_URL points
# at <region>.pooler.supabase.com, not db.<project>.supabase.co directly).
# conn_health_checks=True matters specifically for long-lived processes that
# never go through Django's request/response cycle - a Celery worker, most
# importantly, see project/celery.py's worker_process_init/task_postrun
# handlers. Django normally only validates/refreshes a persistent connection
# via the request_started/request_finished signals, which a Celery worker
# never fires; without this, a worker can hold a connection the pooler has
# silently dropped or recycled underneath it, and every subsequent task
# fails until the worker is restarted (root cause of the "tenant/user not
# found" errors a persistent worker hit against this pooler).
DATABASES = {
    "default": dj_database_url.config(
        default=os.environ.get("DATABASE_URL"),
        conn_max_age=600,
        conn_health_checks=True,
        # An explicit ?sslmode= in DATABASE_URL (for example verify-full) wins;
        # otherwise production requires TLS.
        ssl_require=("sslmode=" not in (os.environ.get("DATABASE_URL") or "")
                     and os.environ.get("DATABASE_SSL_REQUIRE", "false" if DEBUG else "true").lower() == "true"),
    )
}

# Merge (never replace) the connection options: dj_database_url puts
# sslmode there (from ssl_require, or ?sslmode= in DATABASE_URL), and
# replacing the dict silently dropped it, so production never required TLS
# to the database (production readiness audit SEC-13).
# DB_STATEMENT_TIMEOUT_MS stops one runaway query holding a connection
# (PERF-02); 0 = no limit. Set it for web processes (for example 30000),
# not for migrations or long Celery jobs (PRODUCTION_DEPLOYMENT_RUNBOOK.md).
DATABASES["default"].setdefault("OPTIONS", {}).update({
    "client_encoding": "utf8",
    "options": f"-c statement_timeout={int(os.environ.get('DB_STATEMENT_TIMEOUT_MS', '0'))}",
})

# Required if this pooler endpoint is ever in (or switched to) PgBouncer-style
# transaction/statement pooling mode - server-side cursors can't safely
# survive a connection being handed to a different client transaction by
# transaction. Harmless and inert under session pooling, where this
# environment's DATABASE_URL (port 5432 on the pooler host) currently is -
# kept on regardless since that mode can't be verified from inside this
# repository and the cost of leaving it on is negligible.
DISABLE_SERVER_SIDE_CURSORS = True
# =============================================================================
# AUTH & PASSWORDS
# =============================================================================
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 8}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# =============================================================================
# REST FRAMEWORK
# =============================================================================
REST_FRAMEWORK = {
    # SessionAuthentication deliberately left out: every real client here
    # (web dashboard + mobile app) authenticates via the Token header, never
    # a session cookie. Including it meant that once a browser tab had ever
    # logged in (CustomAuthToken calls django_login() so the Settings page's
    # Active Sessions list has something real to show), DRF would pick up
    # that leftover sessionid cookie on any later POST/PUT/PATCH/DELETE -
    # including on unrelated AllowAny endpoints like /register/ - and enforce
    # CSRF on it, which this token-only frontend never sends a token for.
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "accounts.authentication.DeviceTokenAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_PAGINATION_CLASS": "rest_framework.pagination.LimitOffsetPagination",
    "PAGE_SIZE": 100,
    # DRF's throttle classes (see receptionist/views.py's ChatGlobalIPThrottle
    # et al) identify a client by X-Forwarded-For when NUM_PROXIES is unset -
    # with no trusted-proxy count configured, DRF trusts that header as-is,
    # which means any direct client can simply send a different X-Forwarded-For
    # value on every request and get treated as a different "IP" each time,
    # completely bypassing every IP-based throttle (confirmed live: 70
    # requests, 70 different forged headers, 70/70 succeeded against a 60/min
    # cap). Defaulting to 0 trusted proxies means REMOTE_ADDR (the actual TCP
    # peer, which a client cannot forge) is used instead - safe for direct
    # exposure or a plain TCP/L4 load balancer. If production sits behind a
    # real HTTP reverse proxy or CDN that appends to X-Forwarded-For (nginx,
    # Cloudflare, a cloud HTTP load balancer), NUM_TRUSTED_PROXIES must be set
    # to the exact number of such hops - ask whoever manages that ingress,
    # it cannot be guessed from this repository. Getting it wrong in the
    # other direction (set too high, or set when there's no proxy at all)
    # reopens the same spoofing bypass this fixes.
    "NUM_PROXIES": int(os.environ.get("NUM_TRUSTED_PROXIES", "0")),
}

# Per-IP limits on the public account endpoints (accounts/throttles.py).
# Coarse caps: the per-username sign-in lockout is the main defence. Raise
# them (JSON in AUTH_THROTTLE_RATES_JSON) if customers sit behind
# carrier-grade NAT and legitimately share one address.
AUTH_THROTTLE_RATES = {
    "auth_login": "30/min",
    "auth_register": "30/hour",
    "auth_reset": "10/hour",
    "auth_verify": "30/hour",
    "auth_social": "30/min",
}
if os.environ.get("AUTH_THROTTLE_RATES_JSON"):
    import json as _json
    AUTH_THROTTLE_RATES.update(_json.loads(os.environ["AUTH_THROTTLE_RATES_JSON"]))

# =============================================================================
# CORS
# =============================================================================

# Explicitly set CORS_ALLOWED_ORIGINS for dev
CORS_ALLOWED_ORIGINS = [
    "http://localhost:8000",
    "http://127.0.0.1:8000",
    "http://localhost:3000",
    "http://127.0.0.1:3000",
    "http://localhost:5173",
    "http://localhost:5050",   # Flutter web dev server (flutter run -d chrome --web-port 5050)
    "https://localhost:8000"
]
# Production and Flutter web origins, exact and comma-separated (for example
# "https://app.example.com"). No wildcards: the widget's public endpoints
# already allow any origin through PublicWidgetCorsMiddleware, and staff
# APIs must only answer the origins that host LeadGenius's own clients.
_extra_cors = [o.strip().rstrip("/") for o in os.environ.get("EXTRA_CORS_ALLOWED_ORIGINS", "").split(",") if o.strip()]
if any("*" in o for o in _extra_cors):
    raise RuntimeError("EXTRA_CORS_ALLOWED_ORIGINS must list exact origins; wildcards are not allowed.")
CORS_ALLOWED_ORIGINS += _extra_cors

CORS_ALLOW_CREDENTIALS = True

# =============================================================================
# CACHE
# =============================================================================
# Shared across every Gunicorn worker/thread (and every instance once this
# scales horizontally) - without this, Django falls back to LocMemCache,
# which is per-process memory. That silently breaks two things the moment
# more than one worker is running: the chat throttles (ChatVisitorThrottle/
# ChatBusinessThrottle/ChatGlobalIPThrottle, receptionist/views.py - DRF's
# SimpleRateThrottle reads/writes django.core.cache.cache) and the Groq
# circuit-breaker ("ai-unavailable:{provider}:..." keys, receptionist/ai_client.py) -
# each worker would keep its own counters, so a visitor throttled by worker
# A could simply get routed to worker B and sail through.
#
# Reuses the same Redis instance already required for Celery/Channels
# (REDIS_URL) rather than standing up separate cache infrastructure -
# KEY_PREFIX keeps cache keys from colliding with Celery's/Channels' own
# distinctly-namespaced keys in that shared database. Local dev/tests keep
# Django's in-memory default (no Redis needs to be running to `manage.py
# test` or `runserver` locally) unless DEBUG is off, matching this file's
# existing DEBUG-conditioned pattern (see DATABASE_SSL_REQUIRE above).
# IGNORE_EXCEPTIONS means a Redis outage degrades throttling/circuit-breaker
# behavior (requests proceed un-throttled) rather than 500ing every chat
# request - the same fail-open posture tasks.enqueue() already uses for a
# down Celery broker. Django's own built-in redis cache backend
# (django.core.cache.backends.redis.RedisCache) has no such option - any
# Redis error raises straight through - so this uses django-redis
# specifically for IGNORE_EXCEPTIONS, confirmed against the version
# pinned in requirements.txt.
if DEBUG:
    CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
else:
    CACHES = {
        "default": {
            "BACKEND": "django_redis.cache.RedisCache",
            "LOCATION": os.environ.get("REDIS_URL", "redis://localhost:6379/0"),
            "KEY_PREFIX": "djcache",
            "OPTIONS": {
                "CLIENT_CLASS": "django_redis.client.DefaultClient",
                "IGNORE_EXCEPTIONS": True,
            },
        }
    }

# =============================================================================
# CHANNELS (WebSockets)
# =============================================================================
CHANNEL_LAYERS = {
    "default": {
        "BACKEND": "channels_redis.core.RedisChannelLayer",
        "CONFIG": {
            "hosts": [os.environ.get("REDIS_URL", "redis://localhost:6379/1")],
        },
    },
}

# =============================================================================
# CELERY
# =============================================================================
CELERY_BROKER_URL = os.environ.get("REDIS_URL", "redis://localhost:6379/0")
CELERY_RESULT_BACKEND = "django-db"
CELERY_TIMEZONE = "UTC"
CELERY_TASK_DEFAULT_QUEUE = "leadgenius"
CELERY_TASK_PUBLISH_RETRY = False
CELERY_BROKER_CONNECTION_TIMEOUT = 3
CELERY_TASK_SERIALIZER = "json"
CELERY_RESULT_SERIALIZER = "json"
CELERY_ACCEPT_CONTENT = ["json"]
# LeadGenius 3.0 Phase 2 (docs/CRM.md): follow-up alerts. Plain schedule
# entries; django_celery_beat's DatabaseScheduler (if used) imports them too.
# Phase 3 (docs/AGENT_INTELLIGENCE.md): ask a fast model about customer
# messages the deterministic intent rules could not classify. Off by
# default so every chat turn stays a single model call.
AI_INTENT_MODEL_FALLBACK = os.environ.get('AI_INTENT_MODEL_FALLBACK', 'false').lower() in ('1', 'true', 'yes')

CELERY_BEAT_SCHEDULE = {
    "crm-follow-up-alerts": {"task": "receptionist.tasks.crm_follow_up_alerts", "schedule": 300.0},
    "crm-daily-summaries": {"task": "receptionist.tasks.crm_daily_summaries", "schedule": 3600.0},
    "channel-delivery-sweep": {"task": "receptionist.tasks.channel_sweep", "schedule": 300.0},
    # Notices the chat on a new business's website without anyone checking.
    "watch-new-installs": {"task": "receptionist.tasks.watch_new_installs", "schedule": 3600.0},
    # Proves Beat and a worker are both alive; /ready/ reports its age.
    "background-heartbeat": {"task": "receptionist.tasks.heartbeat", "schedule": 60.0},
}

# =============================================================================
# STATIC & MEDIA
# =============================================================================
STATIC_URL = "/static/"
STATICFILES_DIRS = [
    FRONTEND_DIR / "static",
]
STATIC_ROOT = BASE_DIR / "staticfiles"
# The legacy STATICFILES_STORAGE setting (a single string) stopped being
# honored once STORAGES (the dict form) exists anywhere in scope - Django
# falls back to its own default STORAGES['staticfiles'] (plain
# StaticFilesStorage, no hashing/manifest/compression) whenever STORAGES
# itself isn't explicitly set, silently ignoring STATICFILES_STORAGE below
# it. Confirmed live: collectstatic was producing unhashed, uncompressed
# files with no staticfiles.json manifest at all, despite this file
# appearing to configure WhiteNoise's manifest storage correctly - the
# whitenoise middleware still served the files fine (it doesn't need the
# manifest), just without cache-busting hashed filenames or precompression.
STORAGES = {
    "default": {
        "BACKEND": "django.core.files.storage.FileSystemStorage",
    },
    "staticfiles": {
        "BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage",
    },
}

MEDIA_URL = "/media/"
MEDIA_ROOT = BASE_DIR / "media"

# =============================================================================
# EMAIL
# =============================================================================
# Defaults to printing emails to the runserver console - real SMTP
# credentials (e.g. a transactional provider) get plugged in via env vars
# once there's a real production domain to send from. Password-reset and
# email-verification links themselves are built from the request
# (request.build_absolute_uri), matching how Stripe's success/cancel URLs
# are already built elsewhere in this file, rather than a separate
# hardcoded frontend base URL.
# Production default is the dummy backend (sends nothing, logs nothing):
# the console backend writes whole messages - password-reset and
# verification links included - to stdout, i.e. into the platform's logs,
# where anyone with log access could use them (production readiness audit
# SEC-05). Set EMAIL_BACKEND and EMAIL_* to send real mail.
EMAIL_BACKEND = os.environ.get("EMAIL_BACKEND", "django.core.mail.backends.console.EmailBackend" if DEBUG
                               else "django.core.mail.backends.dummy.EmailBackend")
EMAIL_HOST = os.environ.get("EMAIL_HOST", "")
EMAIL_PORT = int(os.environ.get("EMAIL_PORT", "587"))
EMAIL_HOST_USER = os.environ.get("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = os.environ.get("EMAIL_HOST_PASSWORD", "")
EMAIL_USE_TLS = os.environ.get("EMAIL_USE_TLS", "True").lower() == "true"
DEFAULT_FROM_EMAIL = os.environ.get("DEFAULT_FROM_EMAIL", "LeadGenius <supportleadgenius@gmail.com>")

# =============================================================================
# STRIPE
# =============================================================================
STRIPE_PUBLIC_KEY = os.environ.get("STRIPE_PUBLIC_KEY")
STRIPE_SECRET_KEY = os.environ.get("STRIPE_SECRET_KEY")
STRIPE_WEBHOOK_SECRET = os.environ.get("STRIPE_WEBHOOK_SECRET")
STRIPE_CURRENCY = os.environ.get("STRIPE_DEFAULT_CURRENCY", "aud")
# No fixed per-plan Price IDs anymore - accounts/pricing.py computes the
# price and CreateCheckoutSession passes it to Stripe as an inline
# price_data line item, so there's nothing to pre-create in the dashboard.

# =============================================================================
# BREVO & GROQ
# =============================================================================
BREVO_MASTER_API_KEY = os.environ.get("BREVO_MASTER_API_KEY")
GROQ_API_KEY = os.environ.get("GROQ_API_KEY")
RECEPTIONIST_FAST_MODEL = os.environ.get("RECEPTIONIST_FAST_MODEL", "openai/gpt-oss-20b")
RECEPTIONIST_FALLBACK_MODEL = os.environ.get("RECEPTIONIST_FALLBACK_MODEL", "openai/gpt-oss-120b")
# Milestone 3: the stronger model used first for complex customer questions
# (comparisons, several questions at once) - see ai_policy.chat_task.
RECEPTIONIST_COMPLEX_MODEL = os.environ.get("RECEPTIONIST_COMPLEX_MODEL", RECEPTIONIST_FALLBACK_MODEL)
RECEPTIONIST_AI_TIMEOUT_SECONDS = float(os.environ.get("RECEPTIONIST_AI_TIMEOUT_SECONDS", "5"))

# Knowledge retrieval (receptionist/knowledge/, docs/RAG_ARCHITECTURE.md).
# Reranker: "cross_encoder" runs a local model through fastembed (no external
# service, no per-query cost); "none" ranks by combined hybrid evidence.
# Off by default: measured on business Q&A, ms-marco-MiniLM-L-6-v2 added
# ~100 ms/message and wrongly vetoed correct short/tabular passages (see
# docs/RAG_ARCHITECTURE.md, "Reranking"). Re-evaluate with a stronger model.
RAG_RERANKER_PROVIDER = os.environ.get("RAG_RERANKER_PROVIDER", "none")
RAG_RERANKER_MODEL = os.environ.get("RAG_RERANKER_MODEL", "Xenova/ms-marco-MiniLM-L-6-v2")
RAG_CRAWL_MAX_PAGES = int(os.environ.get("RAG_CRAWL_MAX_PAGES", "20"))
RAG_MAX_CHUNKS_PER_BUSINESS = int(os.environ.get("RAG_MAX_CHUNKS_PER_BUSINESS", "2000"))
RAG_MAX_INDEXED_CHUNKS = int(os.environ.get("RAG_MAX_INDEXED_CHUNKS", "5000"))
RAG_CONTEXT_CHAR_BUDGET = int(os.environ.get("RAG_CONTEXT_CHAR_BUDGET", "6000"))

# =============================================================================
# AI PROVIDERS (multi-provider chat completion routing)
# =============================================================================
# ALL provider credentials live here, server-side, only - see
# receptionist/ai_client.py (the actual HTTP call + per-provider circuit
# breaker) and receptionist/ai_providers.py (picks a provider/model chain
# per LeadGenius workload). Mobile and web NEVER hold any of these keys -
# both only ever call this Django backend, which is the only thing that
# talks to an AI provider. A key left unset here simply means that
# provider is skipped (see generate_chat_response) - every provider below
# is optional except Groq, the existing primary for live receptionist
# chat.
#
# Four providers are actively wired into AI_WORKLOADS below, chosen after
# auditing every real AI call site in the codebase (not because keys for
# eight existed):
#   Groq      - unchanged primary for real-time chat; already in
#               production use, fastest proven option for the most
#               latency-sensitive, highest-volume workload.
#   Cerebras  - secondary for real-time chat: genuinely independent
#               inference infrastructure (different hardware entirely,
#               not just a different account on the same underlying
#               silicon), comparably fast, OpenAI-compatible.
#   SambaNova - tertiary/emergency for real-time chat, and secondary for
#               background workloads: notably hosts the exact same
#               openai/gpt-oss-120b model Groq's own fallback tier uses,
#               so even full-emergency chat replies stay consistent in
#               behavior rather than "some other model answered."
#   Gemini    - primary for background (non-latency-critical, Celery-
#               only) structured extraction and copywriting: a genuinely
#               different model family/cloud from the open-weight trio
#               above, strong at structured JSON output, and this is
#               exactly the kind of workload where that quality/
#               diversity trade-off matters more than shaving
#               milliseconds off a background task nobody is waiting on.
#
# Deliberately NOT integrated (credentials may exist but are unused) -
# see the architecture write-up for the full per-provider reasoning:
#   OpenRouter/Hugging Face - both are themselves meta-routers that
#     proxy to other providers (including some of the four above) rather
#     than independent inference infrastructure; a direct key to the
#     underlying provider is strictly better (one fewer hop, one fewer
#     point of failure) than reaching the same backend through a proxy.
#   Mistral/NVIDIA - reasonable providers, but four well-chosen ones
#     already give real-time chat a 3-deep independent fallback chain and
#     background workloads a genuinely different model family; a 5th+
#     provider was judged to add operational complexity (another key to
#     rotate, another circuit breaker to reason about) without a
#     LeadGenius workload that actually needs it right now. Both are one
#     env-var block away from being added the same way as the four
#     above, should a real need appear.
#   GitHub Personal Access Token - not an AI inference credential at all;
#     explicitly excluded from this architecture.
CEREBRAS_API_KEY = os.environ.get("CEREBRAS_API_KEY")
SAMBANOVA_API_KEY = os.environ.get("SAMBANOVA_API_KEY")
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY")

# Model ids for the non-Groq steps below are env-configurable on purpose
# (Phase 11: change a model without a code deploy) - defaults were
# current against each provider's own docs as of this writing, but model
# catalogs move fast; verify before relying on a default in production.
_AI_CEREBRAS_CHAT_MODEL = os.environ.get("AI_CEREBRAS_CHAT_MODEL", "gpt-oss-120b")
_AI_SAMBANOVA_CHAT_MODEL = os.environ.get("AI_SAMBANOVA_CHAT_MODEL", "gpt-oss-120b")
_AI_GEMINI_MODEL = os.environ.get("AI_GEMINI_MODEL", "gemini-2.5-flash")

# Each workload: an ordered list of (provider, model) steps, tried in
# order until one succeeds (receptionist/ai_providers.py). model=None
# means "use whatever model the caller asked for" - only receptionist_
# chat's Groq step does this, preserving chatbot.py's existing TIER1_FAST/
# TIER2_ESCALATED model choice as real product logic rather than baking
# a single hardcoded model in here.
# Milestone 3 (docs/AI_PROVIDERS.md): opt-in providers. Both require each
# business's explicit approval before any of its data is sent, and stay
# unavailable until their key (and for OpenAI, a model id) is set.
OPENAI_API_KEY = os.environ.get("OPENAI_API_KEY")
ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY")
# OpenAI provider (docs/AI_PROVIDERS.md, "OpenAI"). gpt-6-luna is the API
# id of "GPT-6 Luna" (developers.openai.com, checked 2026-12-07): cheap, fast
# and, on Chat Completions with reasoning effort "none", tool-capable. Empty
# AI_OPENAI_MODEL switches OpenAI off. Reasoning effort is sent only to
# OpenAI's reasoning models; anything other than "none" makes GPT-6 Luna
# ineligible for tool calls (ai_registry).
AI_OPENAI_MODEL = os.environ.get("AI_OPENAI_MODEL", "gpt-6-luna").strip()
AI_OPENAI_REASONING_EFFORT = os.environ.get("AI_OPENAI_REASONING_EFFORT", "none").strip() or "none"
AI_ANTHROPIC_MODEL = os.environ.get("AI_ANTHROPIC_MODEL", "claude-haiku-5-5")
# Providers every business uses unless it blocks them (the four already in
# use before Milestone 3, so existing behaviour is unchanged). Providers
# that require explicit approval are never approved by this setting.
AI_DEFAULT_APPROVED_PROVIDERS = [p.strip() for p in os.environ.get(
    "AI_DEFAULT_APPROVED_PROVIDERS", "groq,cerebras,sambanova,gemini").split(",") if p.strip()]
# async: one Celery message per AI request (default, off the reply path);
# sync: write inline; off: do not record.
AI_USAGE_RECORDING = os.environ.get("AI_USAGE_RECORDING", "async")
# JSON overrides so prices/models can change without a deploy (ai_registry).
AI_MODEL_PRICING_JSON = os.environ.get("AI_MODEL_PRICING_JSON", "")
AI_EXTRA_MODELS_JSON = os.environ.get("AI_EXTRA_MODELS_JSON", "")

AI_WORKLOADS = {
    # Real-time website receptionist replies (receptionist/chatbot.py,
    # on the request path - see the request/transaction-latency work
    # this shipped alongside). Real-time tasks stop starting new attempts
    # 20s into a request (ai_registry deadline_seconds) and shorten the
    # last attempt's read timeout to fit, so the worst case stays ~20s,
    # under Gunicorn's GUNICORN_TIMEOUT (30s default, see Procfile) with
    # headroom for the rest of the request.
    'receptionist_chat': [
        ('groq', None),
        # Groq rate-limits per model, so its larger model is the first
        # fallback (skipped for outages and auth failures, which affect the
        # whole provider - see ai_providers).
        ('groq', RECEPTIONIST_FALLBACK_MODEL),
        # AI reliability overhaul (2026-12-06): Gemini is the first other
        # provider. Default-approved, tool calling verified live, ~1.5-2 s per
        # call with thinking off. Cerebras and SambaNova stay after it; their
        # dev keys failed live (402 payment required, 401 invalid key) and the
        # router's account/auth circuit skips them for 5 minutes at a time.
        ('gemini', _AI_GEMINI_MODEL),
        ('cerebras', _AI_CEREBRAS_CHAT_MODEL),
        ('sambanova', _AI_SAMBANOVA_CHAT_MODEL),
    ],
    # Structured JSON extraction / simple classification, both strictly
    # off the request path (Celery tasks only - receptionist/chatbot.py's
    # extract_lead_info via tasks.capture_lead_from_conversation, and
    # lead/services.py's LeadScoringService) - no user is waiting, so
    # model-family diversity from the chat trio above is worth more here
    # than shaving latency.
    'background_extraction': [
        ('gemini', _AI_GEMINI_MODEL),
        ('sambanova', _AI_SAMBANOVA_CHAT_MODEL),
    ],
    # Outbound campaign message personalization (campaign/tasks.py, also
    # Celery-only). Kept as its own named workload rather than merged
    # into background_extraction purely so it can be re-pointed at a
    # different model later (e.g. if copy quality ever needs a stronger
    # writer model) without touching the extraction workload's config.
    'background_generation': [
        ('gemini', _AI_GEMINI_MODEL),
        ('sambanova', _AI_SAMBANOVA_CHAT_MODEL),
    ],
}

# OpenAI's place in the chains: after Groq and Gemini, before Cerebras and
# SambaNova (whose dev keys failed live). OpenAI still needs each business's
# explicit approval (ai_policy), so for businesses that have not approved it
# this step is skipped as "not_approved" and nothing changes.
if AI_OPENAI_MODEL:
    for _workload in ('receptionist_chat', 'background_extraction', 'background_generation'):
        _chain = AI_WORKLOADS[_workload]
        _after = max((i for i, (p, _m) in enumerate(_chain) if p == 'gemini'), default=len(_chain) - 1)
        _chain.insert(_after + 1, ('openai', AI_OPENAI_MODEL))

# AI_WORKLOADS_JSON reorders or replaces chains without a code change:
# {"receptionist_chat": [["groq", null], ["openai", "gpt-6-luna"], ["gemini", "gemini-2.5-flash"]]}.
# null means "the model the caller chose" (only meaningful for Groq). An
# invalid value is ignored and logged at startup; the defaults above stay.
_AI_WORKLOADS_JSON = os.environ.get("AI_WORKLOADS_JSON", "").strip()
if _AI_WORKLOADS_JSON:
    try:
        _overrides = json.loads(_AI_WORKLOADS_JSON)
        _parsed = {}
        for _name, _steps in _overrides.items():
            _parsed[_name] = [(str(_p), (str(_m) if _m else None)) for _p, _m in _steps]
            if not _parsed[_name]:
                raise ValueError(f"empty chain {_name}")
        AI_WORKLOADS.update(_parsed)
    except (ValueError, TypeError, AttributeError) as _exc:
        import logging as _logging
        _logging.getLogger(__name__).error("AI_WORKLOADS_JSON ignored: %s", _exc)

# =============================================================================
# LEADPULSE / WEB PUSH (Phase 5)
# =============================================================================
# Django never sends the push itself - LEADPULSE_URL does that. Django only
# needs the public key (to hand to browsers subscribing) and knows nothing
# about the private key.
VAPID_PUBLIC_KEY = os.environ.get("VAPID_PUBLIC_KEY")
LEADPULSE_URL = os.environ.get("LEADPULSE_URL", "http://localhost:9000")

# =============================================================================
# SOCIAL SIGN-IN (Google / Apple)
# =============================================================================
# Both flows verify a signed identity token from the provider's own JWKS
# rather than doing a server-side OAuth code exchange, so no client secret
# is needed here. The Client ID / Services ID below is only used as the
# expected "aud" claim when checking the token's signature.
#
# Google: create an OAuth 2.0 Client ID (Web application) at
#   https://console.cloud.google.com/apis/credentials
#   and add this site's origin under "Authorized JavaScript origins".
# Apple: create a Services ID configured for "Sign in with Apple" at
#   https://developer.apple.com/account/resources/identifiers/list/serviceId
#   and register this site's domain + return URL.
GOOGLE_OAUTH_CLIENT_ID = os.environ.get("GOOGLE_OAUTH_CLIENT_ID", "")
APPLE_OAUTH_CLIENT_ID = os.environ.get("APPLE_OAUTH_CLIENT_ID", "")

# Webflow "Data Client" OAuth app - register one at Webflow's developer
# dashboard to get real values; the connector is fully built and tested
# against mocked responses without them, but can't authorize a real site.
WEBFLOW_CLIENT_ID = os.environ.get("WEBFLOW_CLIENT_ID", "")
WEBFLOW_CLIENT_SECRET = os.environ.get("WEBFLOW_CLIENT_SECRET", "")

# Fernet key (Fernet.generate_key()) encrypting OAuth access tokens at rest
# for connectors that need the plaintext again later (unlike WordPress's
# hash-only credential). Generate once per environment, never commit it.
CREDENTIAL_ENCRYPTION_KEY = os.environ.get("CREDENTIAL_ENCRYPTION_KEY", "")

# =============================================================================
# PHASE 4: CHANNELS (docs/OMNICHANNEL.md)
# =============================================================================
# Channel attachments are private: stored outside MEDIA_ROOT and served only
# through the scoped download endpoint.
CHANNEL_ATTACHMENT_ROOT = os.environ.get("CHANNEL_ATTACHMENT_ROOT", str(BASE_DIR / "private_media" / "channel_attachments"))
CHANNEL_MAX_ATTACHMENT_BYTES = int(os.environ.get("CHANNEL_MAX_ATTACHMENT_BYTES", str(10 * 1024 * 1024)))
# The public https address providers call (webhook URLs shown to owners and
# used to check Twilio signatures). Empty = derived from the request.
PUBLIC_WEBHOOK_BASE_URL = os.environ.get("PUBLIC_WEBHOOK_BASE_URL", "").rstrip("/")
# Phase 5 (docs/CUSTOMER_EXPERIENCE.md §21): the public https address customer
# pages are served from, used for links in customer emails/SMS. Empty = links
# are built from the incoming request (sign-in) or left out (notifications).
PUBLIC_SITE_URL = os.environ.get("PUBLIC_SITE_URL", "").rstrip("/")
# Optional malware scanning of uploaded files with a ClamAV daemon (clamd).
# "none" (default) = files are type-checked only and marked NOT_SCANNED.
# "clamd" = every file is scanned before it can be downloaded; when the
# scanner is unreachable files are held (SCAN_PENDING), never treated as safe.
ATTACHMENT_SCANNER = os.environ.get("ATTACHMENT_SCANNER", "none").lower()
CLAMD_HOST = os.environ.get("CLAMD_HOST", "clamav")
CLAMD_PORT = int(os.environ.get("CLAMD_PORT", "3310"))
CLAMD_TIMEOUT = float(os.environ.get("CLAMD_TIMEOUT", "20"))
META_GRAPH_VERSION = os.environ.get("META_GRAPH_VERSION", "v25.0")
# Provider API hosts (overridable so the adapters can be exercised against a
# local stand-in; never changed in production).
MAILGUN_API_BASE = os.environ.get("MAILGUN_API_BASE", "")
META_GRAPH_BASE = os.environ.get("META_GRAPH_BASE", "https://graph.facebook.com")
INSTAGRAM_GRAPH_BASE = os.environ.get("INSTAGRAM_GRAPH_BASE", "https://graph.instagram.com")
TWILIO_API_BASE = os.environ.get("TWILIO_API_BASE", "https://api.twilio.com")
CHANNEL_WEBHOOK_MAX_AGE_SECONDS = 15 * 60

# =============================================================================
# LOGGING - everything to stdout, where the platform collects it
# =============================================================================
# Without this, Django's defaults send unhandled-exception tracebacks
# (django.request) only to mail_admins when DEBUG is off - and no ADMINS are
# configured - so a production 500 left no trace anywhere unless Sentry was
# set up. INFO logs from the app were dropped too (production readiness
# audit OPS-01). LOG_LEVEL adjusts the app's level; tracebacks always log.
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "plain": {"format": "%(asctime)s %(levelname)s %(name)s %(process)d %(message)s"},
    },
    "handlers": {
        "stdout": {"class": "logging.StreamHandler", "formatter": "plain"},
    },
    "root": {"handlers": ["stdout"], "level": os.environ.get("LOG_LEVEL", "WARNING" if DEBUG else "INFO")},
    "loggers": {
        "django.request": {"handlers": ["stdout"], "level": "ERROR", "propagate": False},
        "django.security": {"handlers": ["stdout"], "level": "WARNING", "propagate": False},
    },
}

# =============================================================================
# ERROR MONITORING (Sentry) - inert unless SENTRY_DSN is set
# =============================================================================
# No existing monitoring/observability integration was found in this
# project (no LOGGING config beyond Django's own defaults, nothing else in
# requirements.txt) - this is deliberately the smallest thing that
# actually closes the "console-only logging" gap, not a new observability
# stack. Capturing unhandled exceptions from both the web process and
# Celery tasks (same DSN, same Sentry project - no separate Celery setup
# needed) is what Phase 10 asked for; nothing here does performance
# tracing or session replay. Local dev and any environment that never
# sets SENTRY_DSN behaves exactly as before this was added.
SENTRY_DSN = os.environ.get("SENTRY_DSN", "")
if SENTRY_DSN:
    import sentry_sdk
    from sentry_sdk.integrations.celery import CeleryIntegration
    from sentry_sdk.integrations.django import DjangoIntegration

    sentry_sdk.init(
        dsn=SENTRY_DSN,
        environment=os.environ.get("SENTRY_ENVIRONMENT", "development" if DEBUG else "production"),
        integrations=[DjangoIntegration(), CeleryIntegration(monitor_beat_tasks=False)],
        # Error capture only - no performance/APM tracing, which Phase 10
        # didn't ask for and which adds its own cost and complexity.
        traces_sample_rate=0.0,
        # Visitor chat messages, lead contact details, Stripe webhook
        # payloads - none of that belongs leaving the app in an error
        # report. send_default_pii=False is already sentry-sdk's default;
        # set explicitly so it can't silently change on a library upgrade.
        # max_request_body_size="never" additionally stops request bodies
        # (which is exactly where a visitor's chat message or a webhook
        # payload would be) from being attached to captured events at all.
        send_default_pii=False,
        max_request_body_size="never",
    )

# =============================================================================
# INTERNATIONALIZATION
# =============================================================================
LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# =============================================================================
# DEVELOPMENT PORT
# =============================================================================
DEV_PORT = os.environ.get("DEV_PORT", "8000")