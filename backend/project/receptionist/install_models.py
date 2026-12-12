"""
Install invites: the owner names the person who runs their website, and
LeadGenius emails that person a private page with the exact steps for their
platform, the code, and a live check (receptionist/install_public.py). The
owner does nothing else; when the chat appears on the site the owner is told.

The token is the only key to the page. It opens one business's install
steps (public information: the widget code is visible on any site using it)
and nothing else, and it stops working after EXPIRES_DAYS.
"""
import secrets
from datetime import timedelta

from django.conf import settings
from django.db import models
from django.utils import timezone


def _token():
    return secrets.token_urlsafe(24)


class InstallInvite(models.Model):
    EXPIRES_DAYS = 30
    PER_DAY = 10

    business = models.ForeignKey('Business', on_delete=models.CASCADE, related_name='install_invites')
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name='+')
    email = models.EmailField()
    name = models.CharField(max_length=120, blank=True)
    note = models.CharField(max_length=500, blank=True)
    platform = models.CharField(max_length=20, blank=True)
    token = models.CharField(max_length=64, unique=True, default=_token)
    sent_at = models.DateTimeField(null=True, blank=True)
    opened_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at', '-pk']

    @property
    def expired(self):
        return self.created_at and timezone.now() > self.created_at + timedelta(days=self.EXPIRES_DAYS)

    def __str__(self):
        return f'Install invite {self.pk} for business {self.business_id}'
