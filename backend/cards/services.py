"""Owner-authorized simulated card lifecycle, limits and controls."""
import hashlib
import json
import re
import uuid
from decimal import Decimal

from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables

from accounts.models import BankAccount
from notifications.models import Notification
from notifications.services import send_notification
from transactions.services import CENT, lock_holder, pin_proof, retry_on_sqlite_contention
from users.models import User
from users.security import RateLimited, audit, reserve

from .models import Card, CardEvent, LIMIT_CEILING, LIVE_STATUSES
from .security import CardError, lock_staff, store_card_pin

ST = Card.CardStatus
FORM = Card.FormFactor
DELIVERY = {ST.REQUESTED: ST.PROCESSING, ST.PROCESSING: ST.DISPATCHED, ST.DISPATCHED: ST.DELIVERED}
LIMIT_FIELDS = {
    "per_transaction_limit": "Per transaction",
    "daily_purchase_limit": "Daily purchases",
    "monthly_purchase_limit": "Monthly purchases",
    "daily_atm_limit": "Daily ATM",
    "international_limit": "Monthly international",
}
CONTROL_FIELDS = {
    "online_transactions_enabled": "Online purchases",
    "pos_enabled": "Physical point of sale",
    "international_enabled": "International payments",
    "atm_enabled": "ATM withdrawals",
    "contactless_enabled": "Contactless purchases",
}
PHYSICAL_CONTROLS = {"pos_enabled", "atm_enabled", "contactless_enabled"}


def fingerprint(*values):
    return hashlib.sha256(json.dumps(values, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def eligible_accounts(user):
    return user.bank_accounts.filter(status=BankAccount.AccountStatus.ACTIVE, currency="ZAR",
                                     account_type__in=(BankAccount.AccountType.CHEQUE, BankAccount.AccountType.SAVINGS,
                                                       BankAccount.AccountType.BUSINESS))


def unexpired(today):
    return Q(expiry_year__gt=today.year) | Q(expiry_year=today.year, expiry_month__gte=today.month)


def locked_card(pk, owner=None):
    cards = Card.objects.select_for_update()
    if owner is not None:
        cards = cards.filter(user=owner)
    card = cards.filter(pk=pk).first()
    if card is None or (owner is not None and card.account.user_id != owner.pk):
        raise CardError("This card is unavailable.")
    return card


def record_event(card, action, *, actor=None, address=None, notice=""):
    CardEvent.objects.create(card=card, actor=actor, action=action, state=card.status)
    audit("card_" + action, user=card.user, actor=actor, address=address)
    if notice:
        transaction.on_commit(lambda: send_notification(
            user=card.user, notification_type=Notification.NotificationType.CARD,
            title="Card activity", message=notice, related_object_type="card", related_object_id=card.pk,
        ), robust=True)


def _state(card, target, action, actor=None, address=None):
    card.status = target
    fields = ["status", "updated_at"]
    if action == "activated":
        card.activated_at = timezone.now()
        fields.append("activated_at")
    card.save(update_fields=fields)
    record_event(card, action, actor=actor, address=address, notice=f"A simulated card was {action.replace('_', ' ')}.")
    return card


def _eligible_account(user, pk):
    account = eligible_accounts(user).select_for_update().filter(pk=pk).first()
    if account is None:
        raise CardError("Choose an eligible active account you own.")
    return account


def _nickname(nickname):
    name = nickname.strip()
    if len(name) > 32 or any(ord(char) < 32 for char in name) or len(re.findall(r"[0-9]", name)) > 4:
        raise CardError("Use a nickname of up to 32 characters and at most four digits.")
    return name


def _replay(user, key, payload):
    if not isinstance(key, uuid.UUID):
        raise CardError("Use a valid request reference.")
    existing = Card.objects.filter(user=user, request_key=key).first()
    if existing and existing.request_digest != payload:
        raise CardError("That request already used different card details.")
    return existing


def _allocate(user, account, form, nickname, zone, key, payload, address, original=None, reason=""):
    cards = user.cards.filter(form_factor=form, status__in=LIVE_STATUSES).filter(unexpired(timezone.localdate()))
    if original:
        cards = cards.exclude(pk=original.pk)
    if form == FORM.PHYSICAL:
        cards = cards.filter(account=account)
    limit = settings.CARD_MAX_VIRTUAL if form == FORM.VIRTUAL else settings.CARD_MAX_PHYSICAL
    if cards.count() >= limit:
        raise CardError("You have reached the available card limit.")
    identity = uuid.uuid4()
    today = timezone.localdate()
    virtual = form == FORM.VIRTUAL
    card = Card.objects.create(
        user=user, account=account, demo_id=identity, request_key=key, request_digest=payload,
        form_factor=form, status=ST.ACTIVE if virtual else ST.REQUESTED, nickname=nickname, delivery_zone=zone,
        last_four_digits=identity.hex[-4:].upper(), expiry_month=today.month,
        expiry_year=today.year + settings.CARD_VALIDITY_YEARS, activated_at=timezone.now() if virtual else None,
        online_transactions_enabled=virtual, pos_enabled=not virtual, contactless_enabled=False,
        replacement_of=original, replacement_reason=reason,
    )
    action = "physical_requested" if not virtual else "virtual_created"
    record_event(card, action, actor=user, address=address,
                 notice="A simulated physical debit card was requested." if not virtual else "A virtual debit card is ready.")
    return card


@retry_on_sqlite_contention
@sensitive_variables("pin", "proof")
def issue_card(*, user, account_id, form_factor, nickname, delivery_zone, key, pin, address):
    proof = pin_proof(user, pin, address)
    nickname = _nickname(nickname)
    if form_factor not in FORM.values or (form_factor == FORM.PHYSICAL and delivery_zone not in Card.DeliveryZone.values):
        raise CardError("Choose a card type and a simulated delivery option.")
    zone = delivery_zone if form_factor == FORM.PHYSICAL else ""
    payload = fingerprint("issue", account_id, form_factor, nickname, zone)
    with transaction.atomic():
        user = lock_holder(user, proof)
        existing = _replay(user, key, payload)
        if existing:
            return existing
        account = _eligible_account(user, account_id)
        return _allocate(user, account, form_factor, nickname, zone, key, payload, address)


@retry_on_sqlite_contention
@sensitive_variables("pin", "proof")
def change_state(*, user, card_id, action, address, pin=""):
    if action not in {"freeze", "activate", "unfreeze", "cancel", "acknowledge"}:
        raise CardError("Invalid card action.")
    proof = pin_proof(user, pin, address) if action in {"activate", "unfreeze", "cancel"} else None
    with transaction.atomic():
        user = lock_holder(user, proof)
        card = locked_card(card_id, user)
        transitions = {
            "freeze": ({ST.ACTIVE}, ST.BLOCKED, "frozen"),
            "activate": ({ST.DELIVERED, ST.INACTIVE}, ST.ACTIVE, "activated"),
            "unfreeze": ({ST.BLOCKED}, ST.ACTIVE, "unfrozen"),
            "cancel": (set(LIVE_STATUSES) | {ST.EXPIRED}, ST.CANCELLED, "cancelled"),
            "acknowledge": ({ST.DELIVERED}, ST.INACTIVE, "delivery_acknowledged"),
        }
        allowed, target, event = transitions[action]
        if card.status not in allowed or (action != "cancel" and card.has_expired()):
            raise CardError("This card cannot perform that action in its current state.")
        if action in {"activate", "unfreeze"}:
            _eligible_account(user, card.account_id)
            if card.card_type != Card.CardType.DEBIT:
                raise CardError("Only simulated debit cards support activation.")
        return _state(card, target, event, user, address)


@retry_on_sqlite_contention
@transaction.atomic
def staff_action(*, actor, card_id, action, address=None):
    permission = {"delivery": "advance_delivery", "freeze": "freeze_customer_card"}.get(action)
    if not permission:
        raise CardError("Invalid staff card action.")
    actor = lock_staff(actor, permission)
    card = locked_card(card_id)
    if action == "delivery" and card.form_factor == FORM.PHYSICAL and card.status in DELIVERY and not card.has_expired():
        state = DELIVERY[card.status]
        return _state(card, state, state.lower(), actor, address)
    if action == "freeze" and card.status == ST.ACTIVE and not card.has_expired():
        return _state(card, ST.SUSPENDED, "suspended", actor, address)
    raise CardError("This card cannot perform that action in its current state.")


@retry_on_sqlite_contention
@sensitive_variables("pin", "proof")
def replace_card(*, user, card_id, reason, key, pin, address):
    if reason not in Card.ReplacementReason.values:
        raise CardError("Choose a replacement reason.")
    proof = pin_proof(user, pin, address)
    payload = fingerprint("replace", card_id, reason)
    with transaction.atomic():
        user = lock_holder(user, proof)
        existing = _replay(user, key, payload)
        if existing:
            return existing
        old = locked_card(card_id, user)
        if old.status not in (*LIVE_STATUSES, ST.EXPIRED) or old.card_type != Card.CardType.DEBIT:
            raise CardError("This card has already been retired or is ineligible.")
        expired = old.has_expired() or old.status == ST.EXPIRED
        if expired != (reason == Card.ReplacementReason.EXPIRED):
            raise CardError("Use renewal only for an expired card.")
        account = _eligible_account(user, old.account_id)
        card = _allocate(user, account, old.form_factor, old.nickname,
                         (old.delivery_zone or Card.DeliveryZone.DEPOT) if old.form_factor == FORM.PHYSICAL else "",
                         key, payload, address, old, reason)
        _state(old, ST.REPLACED, "replaced", user, address)
        return card


def _configurable(card):
    if not card.security_available:
        raise CardError("This card is unavailable for security changes.")


@retry_on_sqlite_contention
@sensitive_variables("pin", "proof", "new_pin")
def configure_card(*, user, card_id, action, data, pin, address, new_pin=""):
    proof = pin_proof(user, pin, address)
    with transaction.atomic():
        user = lock_holder(user, proof)
        card = locked_card(card_id, user)
        _configurable(card)
        _eligible_account(user, card.account_id)
        if action == "pin":
            if card.form_factor != FORM.PHYSICAL:
                raise CardError("Only physical cards have a card PIN.")
            store_card_pin(card, new_pin)
            event = "pin_changed"
        elif action == "controls":
            for field in CONTROL_FIELDS:
                value = data.get(field, False)
                if type(value) is not bool or (value and card.form_factor == FORM.VIRTUAL and field in PHYSICAL_CONTROLS):
                    raise CardError("This control is unavailable for the card.")
                setattr(card, field, value)
            card.nickname = _nickname(data["nickname"])
            card.save(update_fields=[*CONTROL_FIELDS, "nickname", "updated_at"])
            event = "controls_changed"
        elif action == "limits":
            for field in LIMIT_FIELDS:
                value = data[field]
                if field == "international_limit" and value is None:
                    setattr(card, field, None)
                    continue
                if (not isinstance(value, Decimal) or not value.is_finite() or not 0 <= value <= LIMIT_CEILING
                        or value != value.quantize(CENT)):
                    raise CardError("Enter limits between R0 and R1,000,000 in cents.")
                setattr(card, field, value)
            card.save(update_fields=[*LIMIT_FIELDS, "updated_at"])
            event = "limits_changed"
        else:
            raise CardError("Invalid card configuration.")
        record_event(card, event, actor=user, address=address, notice="Card security settings were updated.")
        return card


@retry_on_sqlite_contention
@sensitive_variables("pin", "proof")
def reveal_identifier(*, user, card_id, pin, address):
    try:
        reserve(("card-reveal-user", user.pk, 6, 900), ("card-reveal-ip", address, 30, 900))
    except RateLimited as exc:
        raise CardError(str(exc)) from exc
    proof = pin_proof(user, pin, address)
    with transaction.atomic():
        user = lock_holder(user, proof)
        card = locked_card(card_id, user)
        _configurable(card)
        record_event(card, "details_revealed", actor=user, address=address)
        return card.demo_identifier


@retry_on_sqlite_contention
@transaction.atomic
def mark_expired(card_id, today):
    owner_id = Card.objects.filter(pk=card_id).values_list("user_id", flat=True).first()
    if owner_id is None:
        return False
    User.objects.select_for_update().get(pk=owner_id)
    card = locked_card(card_id)
    if card.status in LIVE_STATUSES and card.has_expired(today):
        _state(card, ST.EXPIRED, "expired")
        return True
    return False


def freeze_for_account_closure(account):
    for card in account.cards.select_for_update().filter(status=ST.ACTIVE).order_by("pk"):
        _state(card, ST.BLOCKED, "frozen_with_account", account.user)
