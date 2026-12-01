from django.urls import path

from . import views
from .models import Card

app_name = "cards"

urlpatterns = [
    path("cards/", views.card_list_view, name="list"),
    path("cards/create/", views.issue_view, {"form_factor": Card.FormFactor.VIRTUAL}, name="create"),
    path("cards/request/", views.issue_view, {"form_factor": Card.FormFactor.PHYSICAL}, name="request"),
    path("cards/history/", views.history_view, name="history"),
    path("cards/history/<uuid:reference>/", views.transaction_view, name="transaction"),
    path("cards/staff/refund/<uuid:reference>/", views.staff_refund_view, name="staff_refund"),
    path("cards/<int:card_pk>/", views.card_detail_view, name="detail"),
    path("cards/<int:card_pk>/activate/", views.state_view, {"action": "activate"}, name="activate"),
    path("cards/<int:card_pk>/block/", views.quick_state_view, {"action": "freeze"}, name="block"),
    path("cards/<int:card_pk>/unblock/", views.state_view, {"action": "unfreeze"}, name="unblock"),
    path("cards/<int:card_pk>/cancel/", views.state_view, {"action": "cancel"}, name="cancel"),
    path("cards/<int:card_pk>/replace/", views.replace_view, name="replace"),
    path("cards/<int:card_pk>/tracking/", views.tracking_view, name="tracking"),
    path("cards/<int:card_pk>/acknowledge/", views.quick_state_view, {"action": "acknowledge"}, name="acknowledge"),
    path("cards/<int:card_pk>/security/", views.security_view, name="security"),
    path("cards/<int:card_pk>/limits/", views.configure_view, {"action": "limits"}, name="limits"),
    path("cards/<int:card_pk>/controls/", views.configure_view, {"action": "controls"}, name="controls"),
    path("cards/<int:card_pk>/set-pin/", views.configure_view, {"action": "pin"}, name="set_pin"),
    path("cards/<int:card_pk>/simulate/", views.simulator_view, name="simulate"),
]
