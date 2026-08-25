"""
core/urls.py
────────────
Root URL configuration for PepkorBank.
"""
from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path
from django.views.generic import RedirectView

urlpatterns = [
    # Root — redirect to dashboard (login_required will bounce to /login/ if needed)
    path("", RedirectView.as_view(url="/dashboard/", permanent=False)),

    # Admin
    path("admin/", admin.site.urls),

    # Auth — register, login, logout
    path("", include("users.urls")),

    # Dashboard
    path("", include("dashboard.urls")),

    # Transactions — deposit, withdraw, transfer, history
    path("", include("transactions.urls")),

    # Cards
    path("", include("cards.urls")),

    # Loans
    path("", include("loans.urls")),

    # Notifications
    path("", include("notifications.urls")),
]

# Serve uploaded media files in development
if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)