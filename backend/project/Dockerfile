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
