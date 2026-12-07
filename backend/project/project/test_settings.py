"""Isolated tests: no production database, Redis, email, or AI credentials."""
from .settings import *
DATABASES = {'default': {'ENGINE': 'django.db.backends.sqlite3', 'NAME': ':memory:'}}
DEBUG = True
SECURE_SSL_REDIRECT = False
ALLOWED_HOSTS = ['testserver', 'localhost', '127.0.0.1']
PASSWORD_HASHERS = ['django.contrib.auth.hashers.MD5PasswordHasher']
EMAIL_BACKEND = 'django.core.mail.backends.locmem.EmailBackend'
CELERY_TASK_ALWAYS_EAGER = False
CELERY_TASK_EAGER_PROPAGATES = True
CELERY_BROKER_URL = 'memory://'
CELERY_RESULT_BACKEND = 'cache+memory://'
GROQ_API_KEY = ''
LEADPULSE_URL = ''

# Legacy lead services read credentials directly from the environment.
for _test_credential in ("NEVERBOUNCE_API_KEY", "HUNTER_API_KEY", "CLEARBIT_API_KEY", "GROQ_API_KEY"):
    os.environ[_test_credential] = ""

# Retrieval tests are deterministic: no cross-encoder model download; reranking
# is exercised with an injected provider in receptionist/test_rag.py.
RAG_RERANKER_PROVIDER = "none"

# AI usage is written inline in tests so it can be asserted; real providers
# are never called (no keys) and opt-in providers stay unconfigured.
AI_USAGE_RECORDING = "sync"
OPENAI_API_KEY = ""
ANTHROPIC_API_KEY = ""

# The whole suite signs up and signs in from one address with a shared cache,
# so the per-IP auth caps are lifted here. accounts.tests applies the
# production rates explicitly (override_settings) to test the throttles.
AUTH_THROTTLE_RATES = {scope: "10000/min" for scope in AUTH_THROTTLE_RATES}
