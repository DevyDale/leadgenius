"""
POST /api/receptionist/guide/   {"message": str, "page": str, "history": [{"role": "user"|"dale", "text": str}]}

Dale, the in-app LeadGenius guide (receptionist/dale_guide.py). Signed-in
users only, throttled per user. Returns {"reply": str|null, "source":
"instant"|"ai"|"unavailable"}; on "unavailable" the app shows its scripted
answer instead, so Dale still replies when every AI provider is down.
"""
from rest_framework.decorators import api_view, permission_classes, throttle_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import UserRateThrottle

from accounts.tenancy import accessible_tenants

from . import dale_guide


class DaleGuideThrottle(UserRateThrottle):
    scope = 'dale_guide'
    rate = '30/min'


@api_view(['POST'])
@permission_classes([IsAuthenticated])
@throttle_classes([DaleGuideThrottle])
def dale_guide_view(request):
    message = request.data.get('message')
    if not isinstance(message, str) or not message.strip():
        return Response({'error': 'Type a question for Dale.'}, status=400)
    page = request.data.get('page')
    # Usage is recorded against the user's own workspace when they own one,
    # otherwise the first workspace they belong to.
    tenants = accessible_tenants(request.user)
    tenant = tenants.filter(owner=request.user).first() or tenants.order_by('pk').first()
    return Response(dale_guide.answer(message, page=page if isinstance(page, str) else '',
                                      history=request.data.get('history'), tenant=tenant))
