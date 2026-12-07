"""Brute-force protection for the public authentication endpoints
(docs/PRODUCTION_READINESS_AUDIT.md, finding SEC-03).

Two layers:

* Per-IP request throttles (DRF, shared cache) on every unauthenticated
  account endpoint: sign-in, registration, password reset, email
  verification and social sign-in. The client IP comes from DRF's get_ident,
  which honours NUM_TRUSTED_PROXIES (project/settings.py) and so cannot be
  forged with X-Forwarded-For.
* A per-username lockout on password sign-in that counts FAILED attempts
  only (a wrong password or a wrong two-factor code). After
  LOGIN_FAILURE_LIMIT failures within LOGIN_FAILURE_WINDOW seconds the
  username is refused until the window passes; a successful sign-in clears
  the count. This stops password guessing and two-factor code guessing that
  is spread across many IP addresses.

The cache is Redis in production (shared by every worker). In development
it is per-process memory, which still limits a single process.
"""
import hashlib

from django.conf import settings
from django.core.cache import cache
from rest_framework.throttling import SimpleRateThrottle

LOGIN_FAILURE_LIMIT = 10
LOGIN_FAILURE_WINDOW = 15 * 60


class _AuthIPThrottle(SimpleRateThrottle):
    """Rates come from settings.AUTH_THROTTLE_RATES (a throttle is built
    per request, so the setting is read each time), so
    an operator can loosen them for a network behind carrier-grade NAT (many
    mobile users sharing one address) without a code change."""

    def get_rate(self):
        return settings.AUTH_THROTTLE_RATES[self.scope]

    def get_cache_key(self, request, view):
        return self.cache_format % {'scope': self.scope, 'ident': self.get_ident(request)}



class LoginIPThrottle(_AuthIPThrottle):
    scope = 'auth_login'


class RegisterIPThrottle(_AuthIPThrottle):
    scope = 'auth_register'


class PasswordResetIPThrottle(_AuthIPThrottle):
    scope = 'auth_reset'


class VerifyIPThrottle(_AuthIPThrottle):
    scope = 'auth_verify'


class SocialIPThrottle(_AuthIPThrottle):
    scope = 'auth_social'


def _failure_key(username):
    digest = hashlib.sha256(str(username or '').strip().lower().encode()).hexdigest()
    return f'auth-login-failures:{digest}'


def login_locked(username):
    return (cache.get(_failure_key(username)) or 0) >= LOGIN_FAILURE_LIMIT


def record_login_failure(username):
    key = _failure_key(username)
    # add() starts the window on the first failure; incr() keeps its expiry.
    if not cache.add(key, 1, LOGIN_FAILURE_WINDOW):
        try:
            cache.incr(key)
        except ValueError:          # expired between add() and incr()
            cache.add(key, 1, LOGIN_FAILURE_WINDOW)


def clear_login_failures(username):
    cache.delete(_failure_key(username))
