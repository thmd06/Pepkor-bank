"""
core/urls.py
────────────
Root URL configuration for PepkorBank.
"""
from django.conf import settings
from django.contrib import admin
from django.urls import include, path
from django.views.generic import RedirectView
from users.views import admin_login_view, logout_view, profile_picture_view

urlpatterns = [
    # Root — redirect to dashboard (login_required will bounce to /login/ if needed)
    path("", RedirectView.as_view(url="/dashboard/", permanent=False)),

    # Admin
    path("admin/login/", admin_login_view),
    path("admin/logout/", logout_view),
    path("admin/", admin.site.urls),
    path(f"{settings.MEDIA_URL.strip('/')}/profile_pictures/<path:filename>", profile_picture_view),

    # Auth — register, login, logout
    path("", include("users.urls")),

    # Dashboard
    path("", include("dashboard.urls")),

    # Transactions — deposit, withdraw, transfer, history
    path("", include("transactions.urls")),
    path("", include("accounts.urls")),
    path("", include("banking.urls")),

    # Cards
    path("", include("cards.urls")),

    # Loans
    path("", include("loans.urls")),

    # Notifications
    path("", include("notifications.urls")),
]
