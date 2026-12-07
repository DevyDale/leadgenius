FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends libpq-dev gcc \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt pyotp

COPY . .

# Static files are collected into the image at build time. Every web
# machine serves them from STATIC_ROOT through WhiteNoise, so they must be
# in the image itself: a release/pre-deploy command runs on a temporary
# machine whose files never reach the web machines (docs/
# PRODUCTION_DEPLOYMENT_GUIDE.md). collectstatic needs no database and no
# real secret; the throwaway key below exists only for this build step.
RUN DEBUG=False SECRET_KEY=collectstatic-build-only DATABASE_URL=sqlite:////tmp/build.sqlite3 \
    python manage.py collectstatic --noinput

# Run as an unprivileged user (production readiness audit SEC-09). The code
# stays owned by root and read-only to the app; only the upload folders are
# writable (Beat keeps its schedule in /tmp, see fly.toml). UID 1000 matches
# the usual Linux developer account for the bind-mounted dev stack.
RUN useradd --uid 1000 --create-home --shell /usr/sbin/nologin app \
    && mkdir -p /app/media /app/private_media \
    && chown -R app:app /app/media /app/private_media
USER app

EXPOSE 8000

# gthread (real OS threads, not gevent): the codebase already assumes real
# threads for Groq calls (receptionist/ai_client.py's per-thread
# requests.Session via threading.local()), and this avoids needing
# gevent's psycopg2 monkey-patch (psycogreen, not a dependency here) to
# keep database calls non-blocking. Chat requests spend most of their
# wall-clock time waiting on Groq's network I/O (receptionist/chatbot.py),
# which releases the GIL - so threads within a worker genuinely overlap
# that wait instead of queuing behind it. WEB_CONCURRENCY/GUNICORN_THREADS
# default to a modest, economical starting point (2 workers x 4 threads =
# 8 requests in flight) rather than a guess at eventual scale; both are
# environment-configurable so DigitalOcean sizing doesn't need a code
# change. "exec" replaces this shell with gunicorn so it becomes PID 1 and
# receives SIGTERM directly for a clean shutdown.
CMD ["sh", "-c", "exec gunicorn project.wsgi:application --bind 0.0.0.0:${PORT:-8000} --workers ${WEB_CONCURRENCY:-2} --threads ${GUNICORN_THREADS:-4} --worker-class gthread --timeout ${GUNICORN_TIMEOUT:-30}"]
