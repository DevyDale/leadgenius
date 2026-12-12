"""
Dale's conversation history: each signed-in user's own chats with the
in-app guide, kept on the server so they follow the user between the web
dashboard and the mobile app.

Private to the user who wrote them (no one else, not even the workspace
owner, can list or open them). A user can delete one chat or all of them;
only the most recent MAX_THREADS chats are kept.
"""
from django.conf import settings
from django.db import models


class DaleThread(models.Model):
    MAX_THREADS = 50
    MAX_MESSAGES = 200

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='dale_threads')
    business = models.ForeignKey('Business', null=True, blank=True, on_delete=models.SET_NULL, related_name='+',
                                 help_text='The business the user was looking at when the chat started.')
    title = models.CharField(max_length=120)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True, db_index=True)

    class Meta:
        ordering = ['-updated_at', '-pk']

    def __str__(self):
        return f'Dale chat {self.pk}: {self.title}'


class DaleMessage(models.Model):
    ROLE_CHOICES = [('user', 'User'), ('dale', 'Dale')]

    thread = models.ForeignKey(DaleThread, on_delete=models.CASCADE, related_name='messages')
    role = models.CharField(max_length=10, choices=ROLE_CHOICES)
    text = models.TextField(blank=True)
    # instant (greeting) | ai | unavailable (no AI answer; the app showed its script)
    source = models.CharField(max_length=20, blank=True)
    page = models.CharField(max_length=40, blank=True)
    links = models.JSONField(default=list, blank=True, help_text='[{page, label}] pages Dale suggested opening.')
    lookups = models.JSONField(default=list, blank=True, help_text='What Dale looked up to answer (tool names).')
    cards = models.JSONField(default=list, blank=True, db_default=[],
                             help_text='Structured cards shown with the reply (receptionist/guide/intents.py).')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['created_at', 'pk']


class GuideState(models.Model):
    """
    What the guide remembers for one user in one business: walkthroughs
    finished, recommendations dismissed (until when), features explained,
    and whether the guide may make suggestions unasked. Separate from the
    chats above: deleting chat history never resets setup progress, and the
    setup checklist itself is always derived from real records.
    """
    MAX_EXPLAINED = 100

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='guide_states')
    business = models.ForeignKey('Business', null=True, blank=True, on_delete=models.CASCADE, related_name='+')
    completed_walkthroughs = models.JSONField(default=list, blank=True)
    dismissed = models.JSONField(default=dict, blank=True, help_text='{recommendation id: ISO time it may return}')
    explained = models.JSONField(default=list, blank=True, help_text='Feature ids the guide has explained.')
    proactive = models.BooleanField(default=True, help_text='May the guide show suggestions without being asked?')
    active_walkthrough = models.JSONField(null=True, blank=True, help_text='{id, step} of an unfinished walkthrough.')
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['user', 'business'], name='guide_state_user_business')]


class GuideEvent(models.Model):
    """
    One thing that happened with the guide, for measuring whether it helps:
    which feature or walkthrough, and how it ended. Never message text,
    contact details or record contents. Kept for RETENTION_DAYS.
    """
    RETENTION_DAYS = 180
    EVENTS = (
        'opened', 'question', 'feedback', 'explain', 'navigate', 'spotlight_missing',
        'walkthrough_started', 'walkthrough_step', 'walkthrough_completed', 'walkthrough_skipped',
        'walkthrough_exited', 'recommendation_clicked', 'recommendation_dismissed', 'action_confirmed',
        'action_verified', 'action_failed', 'diagnose_run', 'nudge_shown', 'nudge_clicked', 'nudge_dismissed',
        'error',
    )

    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                             related_name='+')
    business = models.ForeignKey('Business', null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    event = models.CharField(max_length=30, db_index=True)
    subject = models.CharField(max_length=60, blank=True, help_text='Feature, walkthrough, action or intent id.')
    page = models.CharField(max_length=40, blank=True)
    platform = models.CharField(max_length=10, blank=True)  # web | app
    outcome = models.CharField(max_length=20, blank=True)
    duration_ms = models.PositiveIntegerField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ['-created_at']
