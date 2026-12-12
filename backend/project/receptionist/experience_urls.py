"""/api/public/ - the customer page API (docs/CUSTOMER_EXPERIENCE.md §14)."""
from django.urls import path

from . import experience_views as v, install_public as ip, restaurant_views as rv

urlpatterns = [
    # The install page emailed to a business's web person (install_public.py).
    path('install/<str:token>/', ip.invite_detail),
    path('install/<str:token>/check/', ip.invite_check),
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
    # Phase 6 restaurant (docs/RESTAURANT_OPERATIONS.md §23)
    path('b/<slug:slug>/restaurant/', rv.public_restaurant),
    path('b/<slug:slug>/menu/', rv.public_menu),
    path('b/<slug:slug>/availability/', rv.public_availability),
    path('b/<slug:slug>/reservations/', rv.public_reserve),
    path('b/<slug:slug>/waitlist/', rv.public_waitlist),
    path('b/<slug:slug>/orders/quote/', rv.public_order_quote),
    path('b/<slug:slug>/orders/', rv.public_order),
    path('b/<slug:slug>/portal/reservations/<str:reference>/', rv.portal_reservation),
    path('b/<slug:slug>/portal/reservations/<str:reference>/<str:op>/', rv.portal_reservation),
    path('b/<slug:slug>/portal/orders/<str:reference>/', rv.portal_order),
    path('b/<slug:slug>/portal/orders/<str:reference>/<str:op>/', rv.portal_order),
    path('b/<slug:slug>/portal/waitlist/<int:entry_id>/cancel/', rv.portal_waitlist_cancel),
]
