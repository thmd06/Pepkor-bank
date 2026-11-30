"""Saved beneficiaries and PIN-authorized payment mandates."""
import hashlib
import json
import re
import uuid
from datetime import timedelta

from dateutil.relativedelta import relativedelta
from django.db import transaction
from django.utils import timezone

from accounts.models import BankAccount
from transactions.services import (
    TransactionError, Types, _validated_amount, lock_holder, pin_proof, post_authorized, retry_on_sqlite_contention,
)
from users.models import User
from users.security import audit

from .models import Beneficiary, PaymentExecution, PaymentMandate

ST = PaymentMandate.Status
FREQ = PaymentMandate.Frequency
LIVE = (ST.PENDING, ST.PAUSED)


def eligible_accounts(user):
    return user.bank_accounts.filter(status=BankAccount.AccountStatus.ACTIVE, currency="ZAR").exclude(
        account_type__in=[BankAccount.AccountType.GOAL, BankAccount.AccountType.FIXED],
    )


def _beneficiary(user, pk, *, lock=False):
    rows = Beneficiary.objects
    if lock:
        rows = rows.select_for_update()
    result = rows.filter(pk=pk, user=user, removed_at__isnull=True).first()
    if not result:
        raise TransactionError("This beneficiary is unavailable.")
    return result


@transaction.atomic
def save_beneficiary(*, user, name, reference="", favourite=False, pk=None, account_number=""):
    user = lock_holder(user)
    name, reference = name.strip(), reference.strip()
    if not name or len(name) > 100 or len(reference) > 100:
        raise TransactionError("Enter a beneficiary name and reference within the length limits.")
    if pk is not None:
        beneficiary = _beneficiary(user, pk, lock=True)
    else:
        if not re.fullmatch(r"[0-9]{12}", account_number):
            raise TransactionError("Enter a 12-digit account number.")
        account = BankAccount.objects.select_for_update().filter(account_number=account_number).first()
        if not account or not account.is_active or account.is_restricted or account.currency != "ZAR":
            raise TransactionError("The destination account is unavailable.")
        beneficiary = Beneficiary.objects.filter(user=user, account=account).first()
        if beneficiary and beneficiary.removed_at is None:
            raise TransactionError("You already saved this beneficiary.")
        if beneficiary is None:
            beneficiary = Beneficiary(user=user, account=account)
    beneficiary.name = name
    beneficiary.reference = reference
    beneficiary.favourite = favourite
    beneficiary.removed_at = None
    beneficiary.save()
    return beneficiary


@transaction.atomic
def remove_beneficiary(user, pk):
    user = lock_holder(user)
    beneficiary = _beneficiary(user, pk, lock=True)
    beneficiary.removed_at = timezone.now()
    beneficiary.save(update_fields=["removed_at"])
    PaymentMandate.objects.filter(beneficiary=beneficiary, status__in=LIVE).update(status=ST.CANCELLED)


def pay_beneficiary(*, user, beneficiary_id, source_id, amount, reference, key, pin, address):
    proof = pin_proof(user, pin, address)
    with transaction.atomic():
        user = lock_holder(user, proof)
        beneficiary = _beneficiary(user, beneficiary_id, lock=True)
        source = eligible_accounts(user).filter(pk=source_id).first()
        if not source:
            raise TransactionError("The source account is unavailable.")
        reference = reference.strip() or beneficiary.reference or beneficiary.name
        if len(reference) > 100:
            raise TransactionError("Use a reference of 100 characters or fewer.")
        return post_authorized(actor=user, key=key, source=source, target=beneficiary.account,
                               kind=Types.PAYMENT, amount=amount, description=reference)


def _payment_terms(data):
    amount = _validated_amount(data["amount"])
    date = data["next_run_at"]
    frequency = data["frequency"]
    interval, ends, count = data.get("interval_days"), data.get("ends_on"), data.get("max_executions")
    if not timezone.is_aware(date) or date <= timezone.now():
        raise TransactionError("Choose a future South African date and time.")
    if frequency not in FREQ.values:
        raise TransactionError("Choose a payment frequency.")
    if frequency == FREQ.CUSTOM and (interval is None or not 2 <= interval <= 365):
        raise TransactionError("Choose a custom interval from 2 to 365 days.")
    if frequency != FREQ.CUSTOM:
        interval = None
    if frequency == FREQ.ONCE:
        ends, count = None, None
    if ends and ends < timezone.localtime(date).date():
        raise TransactionError("The end date must include the first payment.")
    if count is not None and count < 1:
        raise TransactionError("The maximum execution count must be positive.")
    return {"amount": amount, "next_run_at": date, "frequency": frequency,
            "interval_days": interval, "ends_on": ends, "max_executions": count,
            "anchor_day": timezone.localtime(date).day}


def authorize_payment(*, user, beneficiary_id, source_id, pin, address, key, data, mandate_id=None):
    proof = pin_proof(user, pin, address)
    with transaction.atomic():
        user = lock_holder(user, proof)
        beneficiary = _beneficiary(user, beneficiary_id, lock=True)
        accounts = {account.pk: account for account in BankAccount.objects.select_for_update().filter(
            pk__in=(source_id, beneficiary.account_id),
        ).order_by("pk")}
        source, target = accounts.get(source_id), accounts.get(beneficiary.account_id)
        if (not source or not target or source.user_id != user.pk or source.pk == target.pk
                or any(not account.is_active or account.is_restricted or account.currency != "ZAR"
                       for account in (source, target))):
            raise TransactionError("Choose valid source and destination accounts.")
        reference = data["reference"].strip() or beneficiary.reference or beneficiary.name
        if len(reference) > 100:
            raise TransactionError("Use a reference of 100 characters or fewer.")
        payload = {name: str(data.get(name)) for name in
                   ("next_run_at", "frequency", "interval_days", "ends_on", "max_executions")}
        payload.update(amount=str(_validated_amount(data["amount"])), reference=reference, beneficiary=beneficiary_id,
                       source=source_id)
        fingerprint = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
        if mandate_id is None:
            existing = PaymentMandate.objects.filter(user=user, request_key=key).first()
            if existing:
                if existing.request_digest != fingerprint:
                    raise TransactionError("This form already authorized different payment details.")
                return existing
            mandate = PaymentMandate(user=user, request_key=key, request_digest=fingerprint)
        else:
            mandate = PaymentMandate.objects.select_for_update().filter(
                user=user, pk=mandate_id, status__in=LIVE,
            ).exclude(frequency=FREQ.ONCE).first()
            if not mandate:
                raise TransactionError("This recurring payment cannot be changed.")
        terms = _payment_terms(data)
        if terms["max_executions"] and terms["max_executions"] <= mandate.execution_count:
            raise TransactionError("The new limit must exceed the number of executions already recorded.")
        for name, value in terms.items():
            setattr(mandate, name, value)
        mandate.reference = reference
        mandate.source = source
        mandate.beneficiary = beneficiary
        mandate.authorized_at = timezone.now()
        mandate.save()
        audit("payment_mandate_authorized", user=user, address=address)
        return mandate


def _next_slot(mandate, previous):
    local = timezone.localtime(previous)
    if mandate.frequency == FREQ.MONTHLY:
        return local + relativedelta(months=1, day=mandate.anchor_day)
    days = {FREQ.DAILY: 1, FREQ.WEEKLY: 7, FREQ.CUSTOM: mandate.interval_days}[mandate.frequency]
    return local + timedelta(days=days)


def _ended(mandate, slot, now):
    return ((mandate.max_executions is not None and mandate.execution_count >= mandate.max_executions)
            or (mandate.ends_on is not None and max(timezone.localtime(slot).date(),
                                                    timezone.localtime(now).date()) > mandate.ends_on))


def manage_payment(*, user, pk, action, address, pin=""):
    if action not in {"cancel", "pause", "resume"}:
        raise TransactionError("Choose a valid payment action.")
    proof = pin_proof(user, pin, address) if action == "resume" else None
    with transaction.atomic():
        user = lock_holder(user, proof)
        mandate = PaymentMandate.objects.select_for_update().filter(user=user, pk=pk, status__in=LIVE).first()
        if not mandate:
            raise TransactionError("This payment is unavailable.")
        if action == "cancel":
            mandate.status = ST.CANCELLED
        elif action == "pause" and mandate.status == ST.PENDING and mandate.frequency != FREQ.ONCE:
            mandate.status = ST.PAUSED
        elif action == "resume" and mandate.status == ST.PAUSED and mandate.frequency != FREQ.ONCE:
            now = timezone.now()
            while mandate.next_run_at <= now and not _ended(mandate, mandate.next_run_at, now):
                mandate.next_run_at = _next_slot(mandate, mandate.next_run_at)
            mandate.status = ST.COMPLETED if _ended(mandate, mandate.next_run_at, now) else ST.PENDING
        else:
            raise TransactionError("This payment cannot use that action.")
        mandate.save(update_fields=["status", "next_run_at"])
        audit(f"payment_mandate_{action}", user=user, address=address)


@retry_on_sqlite_contention
@transaction.atomic
def execute_due_payment(pk, now):
    owner_id = PaymentMandate.objects.filter(pk=pk).values_list("user_id", flat=True).first()
    if not owner_id:
        return None
    user = User.objects.select_for_update().get(pk=owner_id)
    mandate = PaymentMandate.objects.select_for_update().filter(
        pk=pk, status=ST.PENDING, next_run_at__lte=now,
    ).first()
    if not mandate:
        return None
    slot = mandate.next_run_at
    if _ended(mandate, slot, now):
        mandate.status = ST.COMPLETED
        mandate.save(update_fields=["status"])
        return None
    entry, failure = None, ""
    try:
        with transaction.atomic():
            user = lock_holder(user)
            beneficiary = _beneficiary(user, mandate.beneficiary_id, lock=True)
            key = uuid.uuid5(uuid.NAMESPACE_URL, f"pepkorbank:payment:{pk}:{slot.isoformat()}")
            entry = post_authorized(actor=user, key=key, source=mandate.source, target=beneficiary.account,
                                    kind=Types.PAYMENT, amount=mandate.amount, description=mandate.reference)
    except TransactionError as exc:
        failure = str(exc)
    occurrence = PaymentExecution.objects.create(mandate=mandate, scheduled_for=slot, entry=entry,
                                                  failure_reason=failure)
    mandate.execution_count += 1
    if mandate.frequency == FREQ.ONCE:
        mandate.status = ST.COMPLETED if entry else ST.FAILED
    else:
        mandate.next_run_at = _next_slot(mandate, slot)
        if not entry:
            mandate.status = ST.PAUSED
        if _ended(mandate, mandate.next_run_at, now):
            mandate.status = ST.COMPLETED if entry else ST.FAILED
    mandate.save(update_fields=["status", "next_run_at", "execution_count"])
    return occurrence


def process_due_payments(*, now=None, limit=100):
    now = now or timezone.now()
    due = list(PaymentMandate.objects.filter(status=ST.PENDING, next_run_at__lte=now).values_list("pk", flat=True)[:limit])
    completed = failed = 0
    for pk in due:
        execution = execute_due_payment(pk, now)
        if execution:
            completed += bool(execution.entry_id)
            failed += not execution.entry_id
    return completed, failed
