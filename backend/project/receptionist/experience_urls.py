"""/api/public/ - the customer page API (docs/CUSTOMER_EXPERIENCE.md §14)."""
from django.urls import path

from . import experience_views as v

urlpatterns = [
    path('images/<int:image_id>/', v.public_image),
    path('b/<slug:slug>/', v.page),
    path('b/<slug:slug>/catalogue/', v.catalogue),
    path('b/<slug:slug>/catalogue/<int:entry_id>/', v.catalogue_item),
    path('b/<slug:slug>/requests/', v.submit_request),
    path('b/<slug:slug>/sign-in/', v.sign_in),
    path('b/<slug:slug>/sign-in/confirm/', v.sign_in_confirm),
    path('b/<slug:slug>/portal/', v.portal_home),
    path('b/<slug:slug>/portal/sign-out/', v.portal_sign_out),
    path('b/<slug:slug>/portal/profile/', v.portal_profile),
    path('b/<slug:slug>/portal/contacts/', v.portal_contacts),
    path('b/<slug:slug>/portal/preferences/', v.portal_preferences),
    path('b/<slug:slug>/portal/privacy/', v.portal_privacy),
    path('b/<slug:slug>/portal/requests/<str:reference>/', v.portal_request),
    path('b/<slug:slug>/portal/requests/<str:reference>/cancel/', v.portal_request_cancel),
    path('b/<slug:slug>/portal/conversations/<int:conversation_id>/', v.portal_conversation),
]
