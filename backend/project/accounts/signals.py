# accounts/signals.py — CLEAN, SIMPLE, MULTI-TENANT READY
import secrets
from django.db.models.signals import post_save
from django.dispatch import receiver
from django.contrib.auth import get_user_model
from rest_framework.authtoken.models import Token
from .models import Tenant

User = get_user_model()

# Create auth token on user creation
@receiver(post_save, sender=User)
def create_auth_token(sender, instance=None, created=False, **kwargs):
    if created:
        Token.objects.create(user=instance)

# Generate API key for tenant (for webhooks)
@receiver(post_save, sender=Tenant)
def generate_tenant_api_key(sender, instance=None, created=False, **kwargs):
    if created and not instance.api_key:
        instance.api_key = secrets.token_hex(32)
        post_save.disconnect(generate_tenant_api_key, sender=Tenant)
        instance.save()
        post_save.connect(generate_tenant_api_key, sender=Tenant)

# REMOVED: Brevo sub-account creation
# You don’t need it. You’re a SaaS, not a Brevo reseller.