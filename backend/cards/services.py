"""
cards/services.py — Business logic for card management.
All functions are atomic where they write to the database.
"""
import logging
import random
from datetime import datetime
from decimal import Decimal

from django.contrib.auth.hashers import check_password, make_password
from django.db import transaction
from django.utils import timezone

from accounts.models import BankAccount
from .models import Card

logger = logging.getLogger(__name__)


class CardError(Exception):
    pass


def _generate_last_four() -> str:
    return str(random.randint(1000, 9999))


def _default_expiry():
    """Cards expire 3 years from now."""
    now = timezone.now()
    return now.month, now.year + 3


@transaction.atomic
def issue_card(
    *,
    user,
    account: BankAccount,
    card_type: str = Card.CardType.DEBIT,
    card_network: str = Card.CardNetwork.VISA,
) -> Card:
    """
    Issue a new card for the given account.
    Called automatically on account creation (INACTIVE status).
    """
    if not account.is_active:
        raise CardError("Cannot issue a card for an inactive account.")

    month, year = _default_expiry()

    card = Card.objects.create(
        user=user,
        account=account,
        card_type=card_type,
        card_network=card_network,
        status=Card.CardStatus.INACTIVE,
        last_four_digits=_generate_last_four(),
        expiry_month=month,
        expiry_year=year,
    )

    logger.info(
        "Card issued: id=%s user=%s account_id=%s type=%s",
        card.pk, user.pk, account.pk, card_type,
    )
    return card


@transaction.atomic
def activate_card(*, card: Card) -> Card:
    """Activate an INACTIVE card."""
    if not card.account.is_active:
        raise CardError("The linked account is inactive.")
    if card.status != Card.CardStatus.INACTIVE:
        raise CardError(
            f"Card cannot be activated — current status is {card.get_status_display()}."
        )
    card.status = Card.CardStatus.ACTIVE
    card.activated_at = timezone.now()
    card.save(update_fields=["status", "activated_at", "updated_at"])
    logger.info("Card activated: id=%s", card.pk)
    return card


@transaction.atomic
def block_card(*, card: Card) -> Card:
    """User-initiated freeze — ACTIVE → BLOCKED."""
    if card.status != Card.CardStatus.ACTIVE:
        raise CardError(
            f"Only active cards can be blocked — current status is {card.get_status_display()}."
        )
    card.status = Card.CardStatus.BLOCKED
    card.save(update_fields=["status", "updated_at"])
    logger.info("Card blocked: id=%s", card.pk)
    return card


@transaction.atomic
def unblock_card(*, card: Card) -> Card:
    """User-initiated unfreeze — BLOCKED → ACTIVE."""
    if not card.account.is_active:
        raise CardError("The linked account is inactive.")
    if card.status != Card.CardStatus.BLOCKED:
        raise CardError(
            f"Only blocked cards can be unblocked — current status is {card.get_status_display()}."
        )
    card.status = Card.CardStatus.ACTIVE
    card.save(update_fields=["status", "updated_at"])
    logger.info("Card unblocked: id=%s", card.pk)
    return card


@transaction.atomic
def toggle_contactless(*, card: Card) -> Card:
    if card.status not in (Card.CardStatus.ACTIVE, Card.CardStatus.INACTIVE):
        raise CardError("Card must be active to change settings.")
    card.contactless_enabled = not card.contactless_enabled
    card.save(update_fields=["contactless_enabled", "updated_at"])
    return card


@transaction.atomic
def toggle_online(*, card: Card) -> Card:
    if card.status not in (Card.CardStatus.ACTIVE, Card.CardStatus.INACTIVE):
        raise CardError("Card must be active to change settings.")
    card.online_transactions_enabled = not card.online_transactions_enabled
    card.save(update_fields=["online_transactions_enabled", "updated_at"])
    return card


@transaction.atomic
def toggle_international(*, card: Card) -> Card:
    if card.status not in (Card.CardStatus.ACTIVE, Card.CardStatus.INACTIVE):
        raise CardError("Card must be active to change settings.")
    card.international_enabled = not card.international_enabled
    card.save(update_fields=["international_enabled", "updated_at"])
    return card


@transaction.atomic
def set_pin(*, card: Card, new_pin: str) -> Card:
    """Set or change the card PIN. PIN must be exactly 4 digits."""
    if not new_pin.isdigit() or len(new_pin) != 4:
        raise CardError("PIN must be exactly 4 digits.")
    if card.status not in (Card.CardStatus.ACTIVE, Card.CardStatus.INACTIVE):
        raise CardError("Cannot set PIN on a card with status: " + card.get_status_display())
    card.pin_hash = make_password(new_pin)
    card.save(update_fields=["pin_hash", "updated_at"])
    logger.info("PIN set for card id=%s", card.pk)
    return card


def verify_pin(*, card: Card, pin: str) -> bool:
    """Return True if the supplied PIN matches the stored hash."""
    if not card.pin_hash:
        return False
    return check_password(pin, card.pin_hash)
