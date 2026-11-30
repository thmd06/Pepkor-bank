"""Track Django database sessions by a digest of their bearer key."""
from datetime import timedelta

from django.conf import settings
from django.contrib.auth import logout
from django.contrib.auth.signals import user_logged_in, user_logged_out
from django.dispatch import receiver
from django.shortcuts import redirect
from django.utils import timezone
from django.utils.cache import add_never_cache_headers

from .models import BrowserSession
from .security import audit, client_ip, digest


def session_digest(request):
    return digest("session", request.session.session_key or "")


@receiver(user_logged_in, dispatch_uid="users.track_browser_session")
def track_login(sender, request, user, **kwargs):
    if request.session.session_key is None:
        request.session.cycle_key()
    expires = timezone.now() + timedelta(seconds=settings.SESSION_COOKIE_AGE)
    request.session.set_expiry(expires)
    request.security_session = BrowserSession.objects.create(
        user=user, key_digest=session_digest(request), security_version=user.security_version,
        ip_address=client_ip(request), user_agent=request.META.get("HTTP_USER_AGENT", "")[:255],
        expires_at=expires,
    )
    audit("login_completed", user=user, address=client_ip(request))


@receiver(user_logged_out, dispatch_uid="users.revoke_browser_session")
def track_logout(sender, request, user, **kwargs):
    if user is not None and request.session.session_key:
        changed = BrowserSession.objects.filter(
            user=user, key_digest=session_digest(request), revoked_at__isnull=True,
        ).update(revoked_at=timezone.now())
        if changed:
            audit("logout", user=user, address=client_ip(request))


class SecuritySessionMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        authenticated = request.user.is_authenticated
        if authenticated:
            user = request.user
            request.security_session = BrowserSession.objects.filter(
                user=user, key_digest=session_digest(request), revoked_at__isnull=True,
                security_version=user.security_version, expires_at__gt=timezone.now(),
            ).first()
            if not request.security_session:
                logout(request)
            elif not user.contacts_verified or user.totp_secret:
                logout(request)
                return redirect("users:login")
        response = self.get_response(request)
        if authenticated:
            add_never_cache_headers(response)
        return response
