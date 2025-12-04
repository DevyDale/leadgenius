from lead.views import LeadGeniusBaseViewSet # Import the base viewset
from .models import Campaign
from .serializers import CampaignSerializer # Defined below

class CampaignViewSet(LeadGeniusBaseViewSet):
    """API for authenticated users to view and create their campaigns."""
    queryset = Campaign.objects.all().order_by('-created_at')
    serializer_class = CampaignSerializer