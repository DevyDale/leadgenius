# Makes sure project.celery.app (configured with CELERY_* settings) is the
# app @shared_task binds to everywhere - without this, anything that imports
# Django via `project` but never explicitly does `from project.celery import app`
# (i.e. any normal web request, as opposed to `celery -A project worker`)
# gets Celery's bare default app instead, which has no broker configured.
from .celery import app as celery_app

__all__ = ("celery_app",)
