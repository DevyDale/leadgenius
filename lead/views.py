# lead/views.py

from rest_framework import viewsets, mixins, status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response

# --- MISSING IMPORTS ---
from accounts.models import Tenant            # 1. Tenant model is needed for the webhook view
from accounts.permissions import IsTenantUser # 2. IsTenantUser permission class is needed
# -----------------------

from .models import Lead
from .serializers import LeadSerializer, LeadCaptureSerializer


# --- Base Viewset for Filtering (Tenant Isolation) ---

class LeadGeniusBaseViewSet(viewsets.ModelViewSet):
    """
    Base class for all internal viewsets. It applies the Tenant filter automatically.
    """
    permission_classes = [IsTenantUser] 

    def get_queryset(self):
        # IMPROVEMENT: Use the filter to ensure we only get active tenants (as per IsTenantUser)
        tenant = self.request.user.tenants.filter(is_active=True).first()
        
        if not tenant:
            # If the user is authenticated but has no active tenant, return empty
            return self.queryset.model.objects.none()
            
        # Filter the queryset by the current user's Tenant
        return super().get_queryset().filter(tenant=tenant).order_by('-created_at')

    def perform_create(self, serializer):
        # Automatically assign the new object to the user's active Tenant
        tenant = self.request.user.tenants.filter(is_active=True).first()
        
        # If tenant is None, the serializer won't save, but we should handle it defensively
        if not tenant:
            # In a real app, this should raise a permission denied, but the serializer handles errors
            raise status.HTTP_403_FORBIDDEN
            
        serializer.save(tenant=tenant)


# --- Internal Dashboard View ---

class LeadViewSet(LeadGeniusBaseViewSet):
    """API for authenticated users to view, create, and manage their leads."""
    queryset = Lead.objects.all() # We don't need .order_by here as the base view does it
    serializer_class = LeadSerializer


# --- External Lead Capture API (Webhook Endpoint) ---

@api_view(['POST'])
@permission_classes([]) # No user authentication needed, only API key
def external_lead_capture(request):
    """
    Endpoint for external systems to send leads using a Tenant API Key.
    """
    # 1. Extract the API Key from the Authorization header
    auth_header = request.META.get('HTTP_AUTHORIZATION', '')
    api_key = auth_header.split('Token ')[-1]
    
    # Check if the key looks valid before hitting the DB
    if not api_key or len(api_key) < 10: 
        return Response({"detail": "Invalid or missing API Key."}, status=status.HTTP_401_UNAUTHORIZED)
    
    # 2. Find the Tenant associated with the API Key
    try:
        tenant = Tenant.objects.get(api_key=api_key, is_active=True)
    except Tenant.DoesNotExist:
        return Response({"detail": "Invalid or inactive API Key."}, status=status.HTTP_401_UNAUTHORIZED)

    # 3. Process the data
    serializer = LeadCaptureSerializer(data=request.data)
    if serializer.is_valid():
        # Auto-assign the lead to the identified Tenant and set the source
        lead = serializer.save(tenant=tenant, source='API/Webhook') 
        
        # NOTE: The lead/signals.py will now trigger the Celery task (assign_new_lead_to_campaign)
        
        # Return the saved data
        return Response(LeadSerializer(lead).data, status=status.HTTP_201_CREATED)
    
    return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)