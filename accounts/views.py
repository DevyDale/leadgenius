# accounts/views.py
from rest_framework import generics, status, permissions
from rest_framework.response import Response
from rest_framework.decorators import api_view, permission_classes
from django.contrib.auth import get_user_model
from django.db import transaction
from rest_framework.authtoken.views import ObtainAuthToken
from rest_framework.authtoken.models import Token

from .models import Tenant
from .serializers import TenantRegistrationSerializer, TenantLoginSerializer

User = get_user_model()

class TenantRegistrationView(generics.CreateAPIView):
    """
    Registers a new User and automatically creates a linked Tenant record.
    """
    serializer_class = TenantRegistrationSerializer
    permission_classes = [permissions.AllowAny]

    @transaction.atomic 
    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        
        # 1. Create the User (Signal will automatically create AuthToken)
        user = User.objects.create_user(
            username=serializer.validated_data['username'],
            email=serializer.validated_data['email'],
            password=serializer.validated_data['password']
        )
        
        # 2. Create the linked Tenant (Signal will automatically generate API Key)
        Tenant.objects.create(
            name=serializer.validated_data['tenant_name'],
            owner=user,
        )
        
        return Response(
            {"detail": "Registration successful. Use /api/auth/login/ to get your token."}, 
            status=status.HTTP_201_CREATED
        )

class CustomAuthToken(ObtainAuthToken):
    """
    Customizes the login response to include Tenant and API Key details.
    """
    def post(self, request, *args, **kwargs):
        # 1. Standard DRF token creation
        response = super(CustomAuthToken, self).post(request, *args, **kwargs)
        token = Token.objects.get(key=response.data['token'])
        user = token.user
        
        # 2. Retrieve Tenant Data
        try:
            tenant = user.tenants.first() # Assumes one user per tenant for MVP
        except Tenant.DoesNotExist:
            return Response({"error": "User is not linked to any Tenant."}, 
                            status=status.HTTP_403_FORBIDDEN)
        
        # 3. Format Response
        login_data = {
            'username': user.username,
            'token': token.key,
            'tenant_name': tenant.name,
            'tenant_id': tenant.id,
            'api_key': tenant.api_key, # Return the API key for external setup
        }
        
        serializer = TenantLoginSerializer(login_data)
        return Response(serializer.data)