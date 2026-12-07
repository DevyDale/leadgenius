"""
Per-turn stage timings (AI reliability overhaul, 2026-12).

chatbot.answer_question opens a collector for one customer turn; retrieval,
AI calls and tool runs add their elapsed time to it. The totals are stored
on AgentActivity.stages, so the owner dashboard can show where the time in
a slow reply went. Outside an open collector, add() does nothing.
Only durations and counts are recorded, never prompts or content.
"""
import contextvars
import functools
import time
from contextlib import contextmanager

_current = contextvars.ContextVar('receptionist_turn_stages', default=None)


def begin():
    return _current.set({})


def end(token):
    stages = _current.get() or {}
    _current.reset(token)
    return stages


def add(stage, ms):
    stages = _current.get()
    if stages is None:
        return
    stages[f'{stage}_ms'] = stages.get(f'{stage}_ms', 0) + max(0, int(ms))
    stages[f'{stage}_calls'] = stages.get(f'{stage}_calls', 0) + 1


@contextmanager
def stage(name):
    started = time.perf_counter()
    try:
        yield
    finally:
        add(name, (time.perf_counter() - started) * 1000)


def timed(name):
    def decorate(func):
        @functools.wraps(func)
        def wrapper(*args, **kwargs):
            with stage(name):
                return func(*args, **kwargs)
        return wrapper
    return decorate
