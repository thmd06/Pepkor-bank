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
    path("login/factor/", views.login_factor_view, name="login_factor"),
    path("verify-contacts/", views.verify_contacts_view, name="verify_contacts"),
    path("verify-email/", views.verify_contacts_view, name="verify_email"),
    path("login/migrate/", views.legacy_migration_view, name="legacy_migration"),
    path("login/migrate/method/", views.legacy_method_view, name="legacy_method"),
    path("password-recovery/", views.password_recovery_view, name="password_recovery"),
    path("password-recovery/confirm/", views.reset_confirm_view, name="recovery_confirm"),
    path("security/", views.security_view, name="security"),
    path("security/session/<uuid:session_id>/revoke/", views.revoke_session_view, name="revoke_session"),
    path("security/two-step/", views.security_change_view, {"action": "method"}, name="two_step"),
    path("security/email/", views.security_change_view, {"action": "email"}, name="change_email"),
    path("security/phone/", views.security_change_view, {"action": "sms"}, name="change_phone"),
    path("security/confirm/", views.security_confirm_view, name="security_confirm"),
    path("security/transaction-pin/", views.security_change_view, {"action": "pin"}, name="transaction_pin"),
]
