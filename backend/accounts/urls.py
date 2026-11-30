from django.urls import path

from . import views

app_name = "accounts"

urlpatterns = [
    path("accounts/", views.account_list, name="list"),
    path("accounts/open/", views.account_open, name="open"),
    path("accounts/<int:pk>/", views.account_detail, name="detail"),
    path("accounts/<int:pk>/rename/", views.account_rename, name="rename"),
    path("accounts/<int:pk>/close/", views.account_close, name="close"),
    path("savings/goals/", views.goal_list, name="goals"),
    path("savings/goals/new/", views.goal_edit, name="goal_add"),
    path("savings/goals/<int:pk>/", views.goal_detail, name="goal"),
    path("savings/goals/<int:pk>/edit/", views.goal_edit, name="goal_edit"),
    path("savings/goals/<int:pk>/contribute/", views.goal_money, {"action": "contribute"}, name="goal_contribute"),
    path("savings/goals/<int:pk>/close/", views.goal_money, {"action": "close"}, name="goal_close"),
    path("fixed-deposits/", views.fixed_list, name="fixed_list"),
    path("fixed-deposits/open/", views.fixed_open, name="fixed_open"),
    path("fixed-deposits/<int:pk>/", views.fixed_detail, name="fixed"),
]
