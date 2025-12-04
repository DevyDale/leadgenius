# accounts/signals.py
import secrets
from django.db.models.signals import post_save
from django.dispatch import receiver
from django.contrib.auth import get_user_model
from rest_framework.authtoken.models import Token
from .models import Tenant

User = get_user_model()

@receiver(post_save, sender=User)
def create_auth_token(sender, instance=None, created=False, **kwargs):
    """Signal: Creates a DRF Auth Token for the user upon creation."""
    # This token is used by the frontend to authenticate API requests after login.
    if created:
        Token.objects.create(user=instance)

@receiver(post_save, sender=Tenant)
def generate_tenant_api_key(sender, instance=None, created=False, **kwargs):
    """Signal: Generates the unique API key for the Tenant upon creation."""
    if created and not instance.api_key:
        instance.api_key = secrets.token_hex(32)
        
        # Prevent an infinite loop by temporarily disconnecting the signal
        post_save.disconnect(generate_tenant_api_key, sender=Tenant)
        instance.save()
        post_save.connect(generate_tenant_api_key, sender=Tenant)