# project/celery.py

import os
from celery import Celery
from celery.signals import task_postrun, worker_process_init

# Set the default Django settings module for the 'celery' program.
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'project.settings')

app = Celery('project') # The main project name is used here

# Using a string here means the worker doesn't have to serialize
# the configuration object to child processes.
# - namespace='CELERY' means all celery-related configuration keys
#   should start with CELERY_ in settings.py.
app.config_from_object('django.conf:settings', namespace='CELERY')

# Load task modules from all registered Django app configs.
app.autodiscover_tasks()


@worker_process_init.connect
def _start_each_worker_process_with_no_inherited_db_connection(**kwargs):
    """
    A prefork worker is forked from a parent process that may already have
    an open DB connection (e.g. from Django app startup) - fork() gives the
    child a copy of that same live TCP/TLS socket, and multiple processes
    (parent + every sibling child) then try to use what the OS still treats
    as one shared connection, corrupting it from the pooler's point of view.
    Closing it immediately in the new process forces a clean, independent
    connection the first time this worker actually needs one. Safe to run
    unconditionally even for the solo/threads pools, which don't fork.
    """
    from django.db import connections
    connections.close_all()


@task_postrun.connect
def _validate_db_connection_after_every_task(**kwargs):
    """
    Django only validates/refreshes a persistent connection (CONN_MAX_AGE,
    CONN_HEALTH_CHECKS) via the request_started/request_finished signals -
    a normal web request gets this for free, a Celery task never fires
    those signals at all. Without this, a long-running worker can hold the
    same connection object for its entire lifetime; if Supabase's pooler
    silently drops or recycles the underlying connection, every task after
    that point fails until the worker process is restarted. This mirrors
    request_finished so each task ends the same way a request would.
    """
    from django.db import close_old_connections
    close_old_connections()


@app.task(bind=True)
def debug_task(self):
    print(f'Request: {self.request!r}')