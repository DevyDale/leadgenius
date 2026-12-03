
from rest_framework import serializers
from .models import UserTOTP, IntegrationConfig, AccountDeletionRequest

# 2FA
class TOTPSetupSerializer(serializers.Serializer):
    secret = serializers.CharField()
    uri = serializers.CharField()

class TOTPVerifySerializer(serializers.Serializer):
    token = serializers.CharField()

# Session
class SessionSerializer(serializers.Serializer):
    session_key = serializers.CharField()
    is_current = serializers.BooleanField(default=False)
    user_agent = serializers.CharField()
    ip = serializers.CharField()
    last_activity = serializers.DateTimeField()

# Integrations
class IntegrationConfigSerializer(serializers.ModelSerializer):
    class Meta:
        model = IntegrationConfig
        fields = ['id', 'name', 'config', 'enabled']

# Account Deletion
class AccountDeletionRequestSerializer(serializers.ModelSerializer):
    class Meta:
        model = AccountDeletionRequest
        fields = ['id', 'requested_at', 'confirmed', 'deleted_at']
# accounts/serializers.py
from rest_framework import serializers
from django.contrib.auth import get_user_model
from .models import Tenant

User = get_user_model()

class TenantRegistrationSerializer(serializers.Serializer):
    """
    Handles user signup and collects the required tenant name.
    """
    username = serializers.CharField(max_length=150)
    email = serializers.EmailField()
    password = serializers.CharField(write_only=True, style={'input_type': 'password'})
    tenant_name = serializers.CharField(max_length=100)
    # Gate from terms.html's "How These Documents Are Used at Signup": one
    # required checkbox for Terms of Service + Privacy Policy at account
    # creation. Must be explicitly true - omission or false both reject.
    terms_accepted = serializers.BooleanField(write_only=True)

    def validate_username(self, value):
        if User.objects.filter(username=value).exists():
            raise serializers.ValidationError("This username is already taken.")
        return value

    def validate_email(self, value):
        if User.objects.filter(email=value).exists():
            raise serializers.ValidationError("This email is already in use.")
        return value

    def validate_terms_accepted(self, value):
        if not value:
            raise serializers.ValidationError("You must agree to the Terms of Service and Privacy Policy to create an account.")
        return value

class TenantLoginSerializer(serializers.Serializer):
    """
    Returns the essential user and tenant data after successful token login.
    """
    username = serializers.CharField()
    token = serializers.CharField()
    tenant_name = serializers.CharField()
    tenant_id = serializers.IntegerField()
    api_key = serializers.CharField()