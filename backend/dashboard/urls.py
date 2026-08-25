"""
dashboard/urls.py
─────────────────
URL patterns for the dashboard.
"""
from django.urls import path

from . import views

app_name = "dashboard"

urlpatterns = [
    path("dashboard/", views.dashboard_view, name="home"),
]
