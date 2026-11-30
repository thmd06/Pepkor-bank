"""Shared request identity, audit events, and database-backed rate limits."""
from datetime import timedelta
from ipaddress import ip_address, ip_network

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from django.utils.crypto import salted_hmac

from .models import SecurityEvent, SecurityThrottle


class SecurityError(Exception):
    """An account security action could not be completed."""


class RateLimited(SecurityError):
    pass


def digest(purpose, value):
    return salted_hmac(f"pepkorbank.{purpose}", value, algorithm="sha256").hexdigest()


def _address(value):
    address = ip_address(value)
    if getattr(address, "scope_id", None):
        raise ValueError("Scoped addresses are not supported")
    return getattr(address, "ipv4_mapped", None) or address


def client_ip(request):
    try:
        peer = _address(request.META.get("REMOTE_ADDR", ""))
    except ValueError:
        return None
    try:
        trusted = tuple(ip_network(value) for value in settings.TRUSTED_PROXY_NETWORKS)
        if not any(peer in network for network in trusted):
            return str(peer)
        chain = request.META.get("HTTP_X_FORWARDED_FOR", "").split(",")
        if len(chain) <= 16:
            for value in reversed(chain):
                address = _address(value.strip())
                if not any(address in network for network in trusted):
                    return str(address)
    except ValueError:
        pass
    return str(peer)


def network_for(address):
    if address is None:
        return "unknown"
    return str(ip_network(f"{address}/{24 if ':' not in address else 64}", strict=False))


def audit(event, *, user=None, actor=None, address=None):
    SecurityEvent.objects.create(user=user, actor=actor, event=event, ip_address=address)


def audit_throttled_login(address):
    try:
        reserve(("audit-login-throttled", address, 3, 900))
    except RateLimited:
        return
    audit("login_throttled", address=address)


@transaction.atomic
def reserve(*limits):
    """Charge each (scope, identity, maximum, seconds) before expensive work."""
    now = timezone.now()
    counters = []
    for key, maximum, seconds in sorted(
        (digest("throttle", f"{scope}:{identity}"), maximum, seconds)
        for scope, identity, maximum, seconds in limits
    ):
        row, _ = SecurityThrottle.objects.select_for_update().get_or_create(
            pk=key, defaults={"reset_at": now + timedelta(seconds=seconds)},
        )
        if row.reset_at <= now:
            row.count = 0
            row.reset_at = now + timedelta(seconds=seconds)
        if row.count >= maximum:
            raise RateLimited("Too many attempts. Please wait and try again.")
        counters.append(row)
    for row in counters:
        row.count += 1
        row.save(update_fields=["count", "reset_at"])
