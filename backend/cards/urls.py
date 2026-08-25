from django.urls import path
from . import views

app_name = "cards"

urlpatterns = [
    path("cards/",                                views.card_list_view,           name="list"),
    path("cards/<int:card_pk>/",                  views.card_detail_view,         name="detail"),
    path("cards/<int:card_pk>/activate/",         views.activate_card_view,       name="activate"),
    path("cards/<int:card_pk>/block/",            views.block_card_view,          name="block"),
    path("cards/<int:card_pk>/unblock/",          views.unblock_card_view,        name="unblock"),
    path("cards/<int:card_pk>/toggle-contactless/",    views.toggle_contactless_view,  name="toggle_contactless"),
    path("cards/<int:card_pk>/toggle-online/",         views.toggle_online_view,       name="toggle_online"),
    path("cards/<int:card_pk>/toggle-international/",  views.toggle_international_view,name="toggle_international"),
    path("cards/<int:card_pk>/set-pin/",          views.set_pin_view,             name="set_pin"),
]