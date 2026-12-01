"""Card PIN and staff permissions."""
import re

from django.contrib.auth.hashers import check_password, make_password
from django.views.decorators.debug import sensitive_variables

from transactions.services import TransactionError, lock_holder
from users.models import SecurityThrottle
from users.security import RateLimited, digest, reserve


class CardError(TransactionError):
    pass


def staff_allowed(actor, permission):
    return (actor.is_authenticated and actor.is_active and actor.is_staff and actor.contacts_verified
            and not actor.totp_secret and actor.has_perm(f"cards.{permission}"))


def lock_staff(actor, permission):
    if not staff_allowed(actor, permission):
        raise CardError("You do not have permission for this card operation.")
    current = lock_holder(actor)
    if not staff_allowed(current, permission):
        raise CardError("You do not have permission for this card operation.")
    return current


def _keyed_pin(card, pin):
    return digest("physical-card-pin", f"{card.demo_id}:{pin}")


def clear_pin_failures(card):
    SecurityThrottle.objects.filter(pk=digest("throttle", f"physical-card-pin:{card.pk}")).delete()


@sensitive_variables("pin")
def card_pin_valid(card, pin, address):
    """Check a physical PIN inside the locked card decision transaction."""
    try:
        reserve(("physical-card-pin", card.pk, 5, 900), ("physical-pin-ip", address, 30, 900))
    except RateLimited:
        return False
    if not re.fullmatch(r"[0-9]{4}", pin) or not card.pin_hash:
        return False
    candidate = _keyed_pin(card, pin) if card.pin_keyed else pin
    if not check_password(candidate, card.pin_hash):
        return False
    if not card.pin_keyed:
        store_card_pin(card, pin)
    else:
        clear_pin_failures(card)
    return True


@sensitive_variables("pin")
def store_card_pin(card, pin):
    if not re.fullmatch(r"[0-9]{4}", pin):
        raise CardError("Enter a four-digit card PIN.")
    card.pin_hash = make_password(_keyed_pin(card, pin))
    card.pin_keyed = True
    card.save(update_fields=["pin_hash", "pin_keyed", "updated_at"])
    clear_pin_failures(card)
