"""Authenticate and atomically capture simulated merchant payments."""
from datetime import datetime, time
from decimal import Decimal
from uuid import UUID, NAMESPACE_URL, uuid5
from zoneinfo import ZoneInfo

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables

from accounts.models import BankAccount
from transactions.services import (
    TransactionError, Types, _validated_amount, lock_holder, pin_proof, post_card_entry, retry_on_sqlite_contention,
)

from .models import Card, CardPayment, CardRefund
from .security import CardError, card_pin_valid, lock_staff
from .services import LIMIT_FIELDS, fingerprint, locked_card, record_event

ZA = ZoneInfo("Africa/Johannesburg")
ZERO = Decimal("0.00")
CHANNEL = CardPayment.Channel
DECLINE = CardPayment.Decline
MERCHANTS = {
    "market": ("Demo Orchard Market", CardPayment.Category.GROCERIES),
    "diner": ("Demo Corner Diner", CardPayment.Category.RESTAURANTS),
    "transit": ("Demo City Transit", CardPayment.Category.TRANSPORT),
    "fuel": ("Demo Valley Fuel", CardPayment.Category.FUEL),
    "shop": ("Demo Harbour Goods", CardPayment.Category.SHOPPING),
    "cinema": ("Demo Star Cinema", CardPayment.Category.ENTERTAINMENT),
    "utilities": ("Demo Home Utilities", CardPayment.Category.UTILITIES),
    "pharmacy": ("Demo Grove Pharmacy", CardPayment.Category.HEALTHCARE),
    "atm": ("Demo PepkorBank ATM", CardPayment.Category.OTHER),
    "studio": ("Demo Craft Studio", CardPayment.Category.OTHER),
}
CHANNEL_CONTROLS = {
    CHANNEL.ONLINE: "online_transactions_enabled", CHANNEL.POS: "pos_enabled",
    CHANNEL.ATM: "atm_enabled", CHANNEL.CONTACTLESS: "contactless_enabled",
}


def spending_windows(now):
    local = timezone.localtime(now, ZA)
    day = datetime.combine(local.date(), time.min, tzinfo=ZA)
    return day, day.replace(day=1)


def spending_used(card, now):
    day, month = spending_windows(now)
    values = dict.fromkeys(LIMIT_FIELDS, ZERO)
    rows = card.payments.filter(
        status=CardPayment.Status.CAPTURED, created_at__gte=month, created_at__lte=now,
    ).values_list("amount", "channel", "international", "created_at")
    for amount, channel, international, when in rows:
        if international:
            values["international_limit"] += amount
        if channel == CHANNEL.ATM:
            if when >= day:
                values["daily_atm_limit"] += amount
            continue
        values["monthly_purchase_limit"] += amount
        if when >= day:
            values["daily_purchase_limit"] += amount
    return values


def spending_overview(card, now):
    used = spending_used(card, now)
    for field, label in LIMIT_FIELDS.items():
        limit = getattr(card, field)
        amount = used[field]
        yield {
            "name": label, "limit": limit, "used": amount,
            "remaining": max(ZERO, limit - amount) if limit is not None else None,
            "period": ("Each authorization" if field == "per_transaction_limit"
                       else "Local month" if field in {"monthly_purchase_limit", "international_limit"}
                       else "Local day"),
        }


def _decline(card, amount, currency, channel, international, now, card_pin, address):
    st = Card.CardStatus
    if card.status in (st.CANCELLED, st.REPLACED):
        return DECLINE.TERMINAL
    if card.status == st.EXPIRED or card.has_expired(timezone.localdate(now, ZA)):
        return DECLINE.EXPIRY
    if card.status in (st.BLOCKED, st.SUSPENDED):
        return DECLINE.FROZEN
    if card.status != st.ACTIVE or card.card_type != Card.CardType.DEBIT:
        return DECLINE.INACTIVE
    account = card.account
    if not account.is_active or account.is_restricted or account.user_id != card.user_id or account.currency != "ZAR":
        return DECLINE.ACCOUNT
    if amount is None:
        return DECLINE.AMOUNT
    if currency != "ZAR":
        return DECLINE.CURRENCY
    if (not getattr(card, CHANNEL_CONTROLS[channel])
            or (card.form_factor == Card.FormFactor.VIRTUAL and channel != CHANNEL.ONLINE)):
        return DECLINE.CHANNEL
    if international and not card.international_enabled:
        return DECLINE.INTERNATIONAL
    if channel in (CHANNEL.POS, CHANNEL.ATM) and not card_pin_valid(card, card_pin, address):
        return DECLINE.SECURITY
    used = spending_used(card, now)
    fields = ["per_transaction_limit"]
    fields += ["daily_atm_limit"] if channel == CHANNEL.ATM else ["daily_purchase_limit", "monthly_purchase_limit"]
    if international and card.international_limit is not None:
        fields.append("international_limit")
    if any(used[field] + amount > getattr(card, field) for field in fields):
        return DECLINE.LIMIT
    if account.balance < amount:
        return DECLINE.FUNDS
    return ""


@retry_on_sqlite_contention
@sensitive_variables("pin", "card_pin", "proof")
def authorize_payment(*, actor, card_id, key, merchant_reference, merchant_code, amount, currency, channel,
                      international, pin, card_pin="", address=None):
    if not settings.CARD_ENABLE_SIMULATOR:
        raise CardError("The card simulator is unavailable.")
    if (not isinstance(key, UUID) or not isinstance(merchant_reference, UUID)
            or merchant_code not in MERCHANTS or channel not in CHANNEL.values
            or currency not in {"ZAR", "USD", "EUR"} or type(international) is not bool):
        raise CardError("Enter valid simulated payment details.")
    if (merchant_code == "atm") != (channel == CHANNEL.ATM):
        raise CardError("Choose an ATM merchant for ATM withdrawals.")
    proof = pin_proof(actor, pin, address)
    try:
        valid_amount = _validated_amount(amount)
    except TransactionError:
        valid_amount = None
    merchant, category = MERCHANTS[merchant_code]
    payload = fingerprint(merchant_code, str(merchant_reference), str(valid_amount if valid_amount is not None else amount),
                          currency, channel, international)
    with transaction.atomic():
        actor = lock_holder(actor, proof)
        card = locked_card(card_id, actor)
        existing = card.payments.filter(request_key=key).first()
        if existing:
            if existing.request_digest != payload:
                raise CardError("That request already used different payment details.")
            return existing
        if CardPayment.objects.filter(merchant=merchant, merchant_reference=merchant_reference).exists():
            raise CardError("That merchant reference has already been used.")
        card.account = BankAccount.objects.select_for_update().get(pk=card.account_id)
        # The decision row and any resulting ledger entry commit together.
        now = timezone.now()
        reason = _decline(card, valid_amount, currency, channel, international, now, card_pin, address)
        payment = _save_decision(card, merchant, merchant_reference, key, payload,
                                 category, valid_amount, currency, channel, international, now, reason)
        if not reason:
            payment.entry = post_card_entry(
                actor=actor, card=card, key=uuid5(NAMESPACE_URL, f"pepkorbank:card-payment:{payment.reference}"),
                kind=Types.CARD_PAYMENT, amount=valid_amount, description=f"Simulated card payment · {merchant}",
            )
            payment.status = CardPayment.Status.CAPTURED
            payment.decline_reason = ""
            payment.save(update_fields=["entry", "status", "decline_reason"])
            card.last_used_at = now
            card.save(update_fields=["last_used_at", "updated_at"])
        record_event(card, "payment_declined" if reason else "payment_approved", actor=actor, address=address)
        return payment


def _save_decision(card, merchant, merchant_reference, key, payload, category, amount, currency,
                   channel, international, now, reason):
    try:
        with transaction.atomic():
            return CardPayment.objects.create(
                card=card, merchant=merchant, merchant_reference=merchant_reference, request_key=key,
                request_digest=payload, category=category, amount=amount, currency=currency,
                channel=channel, international=international, created_at=now,
                status=CardPayment.Status.DECLINED, decline_reason=reason or DECLINE.SECURITY,
            )
    except IntegrityError:
        if CardPayment.objects.filter(merchant=merchant, merchant_reference=merchant_reference).exists():
            raise CardError("That merchant reference has already been used.") from None
        raise


@retry_on_sqlite_contention
@transaction.atomic
def refund_payment(*, actor, payment_id, key, amount, reason, address=None):
    actor = lock_staff(actor, "refund_card_payment")
    if not isinstance(key, UUID) or reason not in CardRefund.Reason.values:
        raise CardError("Choose a valid simulated refund reason.")
    amount = _validated_amount(amount)
    card_id = CardPayment.objects.filter(pk=payment_id).values_list("card_id", flat=True).first()
    if card_id is None:
        raise CardError("This payment is unavailable.")
    card = locked_card(card_id)
    payment = card.payments.select_for_update().filter(pk=payment_id, status=CardPayment.Status.CAPTURED).first()
    if payment is None or payment.entry.account_id != card.account_id:
        raise CardError("This payment cannot be refunded.")
    existing = payment.refunds.filter(request_key=key).first()
    if existing:
        if (existing.amount, existing.reason) != (amount, reason):
            raise CardError("That request already used different refund details.")
        return existing
    refunded = sum(payment.refunds.values_list("amount", flat=True), ZERO)
    if amount > payment.amount - refunded or (reason == CardRefund.Reason.REVERSAL and
                                               (refunded or amount != payment.amount)):
        raise CardError("The refund exceeds the eligible amount or is not a full reversal.")
    entry = post_card_entry(
        actor=actor, card=card, key=uuid5(NAMESPACE_URL, f"pepkorbank:card-refund:{payment.reference}:{key}"),
        kind=Types.CARD_REFUND, amount=amount, description=f"Simulated card refund · {payment.merchant}",
    )
    refund = CardRefund.objects.create(payment=payment, actor=actor, request_key=key,
                                       amount=amount, reason=reason, entry=entry)
    record_event(card, "refunded", actor=actor, address=address)
    return refund
