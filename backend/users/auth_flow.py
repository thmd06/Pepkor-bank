"""Short-lived, password-bound onboarding and security workflows."""
import uuid
from datetime import timedelta
from functools import partial

from django.contrib.auth import login
from django.contrib.auth.hashers import check_password
from django.contrib.auth.password_validation import validate_password
from django.db import transaction, IntegrityError
from django.utils import timezone
from django.utils.crypto import constant_time_compare
from django.views.decorators.debug import sensitive_variables

from .contacts import contact_value, find_contact, preferred_channel
from .delivery import security_notice
from .factors import accept_legacy_factor, encode_pin, store_pin
from .models import BrowserSession, RecoveryCode, User
from .otp import consume_code, issue_code
from .security import SecurityError, audit, client_ip, reserve
from .session_security import session_digest


def start_login(request, user, destination=""):
    request.session.cycle_key()
    request.session["sign_in"] = new_context(user) | {"next": destination}


def new_context(user):
    return {"id": user.pk if user else None, "scope": str(uuid.uuid4()),
            "auth": user.get_session_auth_hash() if user else "",
            "version": user.security_version if user else None,
            "until": (timezone.now() + timedelta(minutes=20)).timestamp()}


def pending_user(context, *, lock=False):
    if not context or not context["id"] or context["until"] <= timezone.now().timestamp():
        return None
    users = User.objects.select_for_update() if lock else User.objects
    user = users.filter(pk=context["id"], is_active=True, security_version=context["version"]).first()
    return user if user and constant_time_compare(user.get_session_auth_hash(), context["auth"]) else None


@sensitive_variables("code")
def prove_legacy(request, context, code):
    address = client_ip(request)
    reserve(("legacy-account", context["id"], 10, 900), ("legacy-ip", address, 30, 900))
    with transaction.atomic():
        user = pending_user(context, lock=True)
        accepted = bool(user and accept_legacy_factor(user, code, address))
        audit("legacy_factor_accepted" if accepted else "legacy_factor_failed", user=user, address=address)
        if accepted:
            context["legacy_proven"] = True
            request.session["sign_in"] = context
        return accepted


@sensitive_variables("code")
def finish_legacy_migration(request, context, code):
    with transaction.atomic():
        user = pending_user(context, lock=True)
        channel = context.get("migration_channel")
        if (not user or not user.contacts_verified or not user.totp_secret
                or not context.get("legacy_proven") or channel not in {"email", "sms"}):
            return False
        if not _accept(request, user, context, channel, contact_value(user, channel), "migrate", code):
            return False
        user.totp_secret = ""
        user.totp_last_step = -1
        user.two_step_method = channel
        user.security_version += 1
        user.save(update_fields=["totp_secret", "totp_last_step", "two_step_method", "security_version"])
        RecoveryCode.objects.filter(user=user).delete()
        user.browser_sessions.filter(revoked_at__isnull=True).update(revoked_at=timezone.now())
        audit("legacy_mfa_migrated", user=user, address=client_ip(request))
        transaction.on_commit(partial(security_notice, "email", user.email))
        request.session.flush()
        login(request, user)
        return True


def request_code(request, user, context, channel, destination, purpose):
    eligible = bool(destination)
    if user and eligible and purpose in {"onboard", "replace"}:
        owner = find_contact(channel, destination)
        eligible = not owner or owner.pk == user.pk
    issue_code(user=user, channel=channel, destination=destination, purpose=purpose,
               scope=context["scope"], address=client_ip(request), eligible=eligible)


def _accept(request, user, context, channel, destination, purpose, code):
    return consume_code(user=user, channel=channel, destination=destination, purpose=purpose,
                        scope=context["scope"], code=code, address=client_ip(request))


@sensitive_variables("code")
def verify_onboarding(request, context, channel, code):
    with transaction.atomic():
        user = pending_user(context, lock=True)
        destination = context.get(f"target_{channel}")
        if (not user or (user.totp_secret and not context.get("legacy_proven"))
                or contact_value(user, channel) or not destination):
            return False
        if not _accept(request, user, context, channel, destination, "onboard", code):
            return False
        return _save_contact(user, channel, destination, request)


def _save_contact(user, channel, destination, request):
    value_field, date_field = (("email", "email_verified_at") if channel == "email"
                               else ("phone_number", "phone_verified_at"))
    try:
        with transaction.atomic():
            setattr(user, value_field, destination)
            setattr(user, date_field, timezone.now())
            user.save(update_fields=[value_field, date_field])
    except IntegrityError:
        return False
    audit(f"contact_{channel}_verified", user=user, address=client_ip(request))
    return True


@sensitive_variables("code")
def complete_sign_in(request, context, code=None):
    with transaction.atomic():
        user = pending_user(context, lock=True)
        if not user or not user.contacts_verified or user.totp_secret:
            return False
        if user.two_step_method or user.is_staff:
            channel = preferred_channel(user)
            if code is None or not _accept(request, user, context, channel, contact_value(user, channel), "login", code):
                return False
        request.session.flush()
        login(request, user)
        return True


@sensitive_variables("code", "password")
def reset_password(request, context, code, password):
    with transaction.atomic():
        user = pending_user(context, lock=True)
        channel = context["channel"]
        destination = context["target"]
        if not user or contact_value(user, channel).lower() != destination.lower():
            _accept(request, None, context, channel, destination, "reset", code)
            return False
        # The savepoint lets an invalid new password preserve the correctly supplied code.
        with transaction.atomic():
            if not _accept(request, user, context, channel, destination, "reset", code):
                return False
            validate_password(password, user=user)
            user.set_password(password)
            user.security_version += 1
            user.save(update_fields=["password", "security_version"])
            user.browser_sessions.filter(revoked_at__isnull=True).update(revoked_at=timezone.now())
            audit("password_reset", user=user, address=client_ip(request))
            if user.email_verified_at:
                transaction.on_commit(partial(security_notice, "email", user.email))
            return True


@sensitive_variables("data")
def start_security_change(request, action, data):
    address = client_ip(request)
    reserve(("security-password-ip", address, 30, 900), ("security-password-user", request.user.pk, 8, 900))
    user = request.user
    if not check_password(data["password"], user.password):
        audit("security_password_failed", user=user, address=address)
        raise SecurityError("Check your password and try again.")
    if action == "method" and not data["value"] and user.is_staff:
        raise SecurityError("Staff sign-in requires a second step.")
    value = encode_pin(user, data["value"]) if action == "pin" else data["value"]
    channel = preferred_channel(user)
    context = new_context(user) | {"action": action, "value": value, "channel": channel,
                                   "session": str(request.security_session.pk), "stage": "old"}
    request_code(request, user, context, channel, contact_value(user, channel), "security")
    request.session["security_change"] = context


@sensitive_variables("code")
def confirm_security_change(request, context, code):
    if context["session"] != str(request.security_session.pk):
        return False
    with transaction.atomic():
        user = pending_user(context, lock=True)
        if not user or user.pk != request.user.pk:
            return False
        action, value, channel = context["action"], context["value"], context["channel"]
        old_email = user.email
        if context["stage"] == "old":
            if not _accept(request, user, context, channel, contact_value(user, channel), "security", code):
                return False
            if action in {"email", "sms"}:
                context["stage"] = "new"
                request.session["security_change"] = context
                return None
        elif not _accept(request, user, context, action, value, "replace", code):
            return False
        if action in {"email", "sms"} and not _save_contact(user, action, value, request):
            return False
        if action == "pin":
            store_pin(user, value, client_ip(request))
        elif action == "method":
            user.two_step_method = value
            user.save(update_fields=["two_step_method"])
        _rotate_after_change(request, user)
        audit("contact_settings_changed", user=user, address=client_ip(request))
        transaction.on_commit(partial(security_notice, "email", old_email))
        return True


def _rotate_after_change(request, user):
    current = BrowserSession.objects.select_for_update().filter(
        pk=request.security_session.pk, user=user, revoked_at__isnull=True,
        security_version=user.security_version,
    ).first()
    if current is None:
        raise SecurityError("Your session ended. Sign in again.")
    user.security_version += 1
    user.save(update_fields=["security_version"])
    user.browser_sessions.exclude(pk=current.pk).filter(revoked_at__isnull=True).update(revoked_at=timezone.now())
    request.session.cycle_key()
    current.key_digest = session_digest(request)
    current.security_version = user.security_version
    current.save(update_fields=["key_digest", "security_version"])
