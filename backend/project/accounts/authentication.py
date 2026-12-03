from datetime import timedelta

from django.utils import timezone
from rest_framework.authentication import TokenAuthentication
from rest_framework.exceptions import AuthenticationFailed

from .models import DeviceToken


class DeviceTokenAuthentication(TokenAuthentication):
    def authenticate_credentials(self, key):
        token = DeviceToken.objects.select_related('user').filter(key=key).first()
        if token is None:
            # Existing clients keep working until their legacy token is revoked.
            return super().authenticate_credentials(key)
        if not token.user.is_active:
            raise AuthenticationFailed('User inactive or deleted.')
        now = timezone.now()
        if token.last_activity < now - timedelta(minutes=1):
            DeviceToken.objects.filter(pk=token.pk).update(last_activity=now)
        return token.user, token
