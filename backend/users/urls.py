"""
users/urls.py
─────────────
URL patterns for authentication.
Included into core/urls.py at the root level (no prefix).
"""
from django.urls import path

from . import views

app_name = "users"

urlpatterns = [
    path("register/", views.register_view, name="register"),
    path("login/",    views.login_view,    name="login"),
    path("logout/",   views.logout_view,   name="logout"),
]
