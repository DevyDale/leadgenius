from lead.views import LeadGeniusBaseViewSet
from .models import Interaction
from .serializers import InteractionSerializer # Defined below

class InteractionViewSet(LeadGeniusBaseViewSet):
    """API to view the history of communications for a specific Lead/Tenant."""
    queryset = Interaction.objects.all().order_by('-timestamp')
    serializer_class = InteractionSerializer
    # Allow viewing but prevent creating/updating directly via API
    http_method_names = ['get'] 
    
    # We may want to filter further by lead_id or campaign_id later