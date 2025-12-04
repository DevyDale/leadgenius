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

    def validate_username(self, value):
        if User.objects.filter(username=value).exists():
            raise serializers.ValidationError("This username is already taken.")
        return value
    
    def validate_email(self, value):
        if User.objects.filter(email=value).exists():
            raise serializers.ValidationError("This email is already in use.")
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