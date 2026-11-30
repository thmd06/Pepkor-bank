"""Independent PIN credentials and one-time legacy authenticator migration."""
import base64
import re

import pyotp
from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.contrib.auth.hashers import check_password, make_password
from django.db import transaction
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables

from .models import RecoveryCode, SecurityThrottle, User
from .security import SecurityError, audit, digest, reserve


@sensitive_variables("code", "seed")
def accept_legacy_factor(user, code, address):
    """Called with the user locked, exclusively during migration."""
    if not user.totp_secret:
        return False
    if re.fullmatch(r"[a-fA-F0-9-]{20,24}", code):
        value = digest("recovery-code", f"{user.pk}:{code.replace('-', '').lower()}")
        return bool(RecoveryCode.objects.filter(user=user, digest=value, used_at__isnull=True)
                    .update(used_at=timezone.now()))
    if not re.fullmatch(r"[0-9]{6}", code):
        return False
    key = settings.TOTP_ENCRYPTION_KEY or base64.urlsafe_b64encode(bytes.fromhex(
        digest("totp-encryption", "fernet-v1"),
    ))
    try:
        owner, seed = Fernet(key).decrypt(user.totp_secret.encode()).decode().split(":", 1)
        if owner != str(user.pk):
            return False
        step = pyotp.TOTP(seed).verify_and_get_timecode(code, for_time=timezone.now(), valid_window=1)
    except (InvalidToken, ValueError, pyotp.OTPVerificationError):
        return False
    if step <= user.totp_last_step:
        return False
    user.totp_last_step = step
    user.save(update_fields=["totp_last_step"])
    return True


def _pin_value(user, pin):
    return digest("transaction-pin", f"{user.pk}:{pin}")


@sensitive_variables("pin")
def encode_pin(user, pin):
    if not re.fullmatch(r"[0-9]{6}", pin) or len(set(pin)) == 1 or pin in {"123456", "654321"}:
        raise SecurityError("Choose six digits and avoid simple sequences or repeated digits.")
    return make_password(_pin_value(user, pin))


def store_pin(user, encoded, address):
    user.transaction_pin_hash = encoded
    user.save(update_fields=["transaction_pin_hash"])
    SecurityThrottle.objects.filter(pk=digest("throttle", f"pin-user:{user.pk}")).delete()
    audit("transaction_pin_changed", user=user, address=address)


@sensitive_variables("password", "pin", "factor")
@transaction.atomic
def change_transaction_pin(*, user, password, pin, factor="", address=None):
    """Password-only PIN changes are limited to customers with two-step disabled."""
    current = User.objects.select_for_update().get(pk=user.pk)
    if (not current.is_active or not current.contacts_verified or current.two_step_method
            or current.is_staff or current.totp_secret or not check_password(password, current.password)):
        raise SecurityError("Confirm the change through Security settings.")
    store_pin(current, encode_pin(current, pin), address)


@sensitive_variables("pin")
def verify_transaction_pin(*, user, pin, address):
    if not user.transaction_pin_hash:
        raise SecurityError("Set a transaction PIN in Security before moving funds.")
    reserve(("pin-user", user.pk, 5, 900), ("pin-ip", address, 60, 900))
    if not re.fullmatch(r"[0-9]{6}", pin) or not check_password(
        _pin_value(user, pin), user.transaction_pin_hash,
    ):
        audit("transaction_pin_failed", user=user, address=address)
        raise SecurityError("The transaction PIN is incorrect.")
    SecurityThrottle.objects.filter(pk=digest("throttle", f"pin-user:{user.pk}")).delete()
    return user.transaction_pin_hash
