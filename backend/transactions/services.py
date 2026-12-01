"""Authorize, post and audit simulated money movement."""
import hashlib
import json
import sqlite3
import uuid
from datetime import datetime, time, timedelta
from decimal import Decimal
from functools import wraps
from time import sleep

from django.db import OperationalError, connection, transaction
from django.utils import timezone
from django.utils.crypto import constant_time_compare
from django.views.decorators.debug import sensitive_variables

from accounts.models import BankAccount
from users.factors import verify_transaction_pin
from users.models import User
from users.security import SecurityError, audit

from .models import FinancialOperation, Transaction

Types = Transaction.TransactionType
CENT = Decimal("0.01")
MAX_BALANCE = Decimal("9999999999999.99")


class TransactionError(Exception):
    """The money movement could not be completed."""


def _validated_amount(amount):
    if not isinstance(amount, Decimal) or not amount.is_finite() or not CENT <= amount <= MAX_BALANCE:
        raise TransactionError("Enter a positive amount within the supported range.")
    if amount != amount.quantize(CENT):
        raise TransactionError("Enter an amount with at most two decimal places.")
    return amount.quantize(CENT)


def _check_daily_limit(account, amount):
    start = datetime.combine(timezone.localdate(), time.min, tzinfo=timezone.get_current_timezone())
    spent = sum(Transaction.objects.filter(
        account=account, transaction_type__in=[Types.TRANSFER, Types.WITHDRAWAL, Types.PAYMENT],
        status=Transaction.TransactionStatus.COMPLETED,
        created_at__gte=start, created_at__lt=start + timedelta(days=1),
    ).values_list("amount", flat=True), Decimal("0.00"))
    if spent + amount > account.daily_transfer_limit:
        remaining = max(Decimal("0.00"), account.daily_transfer_limit - spent)
        raise TransactionError(f"Daily transfer limit exceeded. R {remaining:,.2f} remains for today.")


def _notify(tx):
    from notifications.services import notify_transaction
    for delay in (0.01, 0.03, 0.06, 0.12, None):
        try:
            with transaction.atomic():
                notify_transaction(
                    user=tx.account.user, amount=tx.amount,
                    transaction_type=tx.get_transaction_type_display(),
                    balance_after=tx.balance_after, reference=tx.reference_number,
                )
            return
        except OperationalError as exc:
            if not _sqlite_contention(exc) or delay is None or connection.in_atomic_block:
                raise
            sleep(delay)


def _entry(account, *, amount, change, kind, description, other=None, loan=None, card=None):
    before = account.balance
    account.balance += change
    if not 0 <= account.balance <= MAX_BALANCE:
        raise TransactionError("The resulting balance is outside the supported range.")
    account.save(update_fields=["balance", "updated_at"])
    return Transaction.objects.create(
        account=account, recipient_account=other, related_loan=loan, related_card=card,
        transaction_type=kind, status=Transaction.TransactionStatus.COMPLETED, amount=amount,
        description=description, balance_before=before, balance_after=account.balance,
    )


def _post(*, actor, key, account_id, owner_id, kind, amount, description, recipient="", loan=None, product="", card=None):
    """Post inside an atomic block after taking the actor (and optional loan) lock."""
    fingerprint = hashlib.sha256(json.dumps(
        [kind, account_id, recipient, str(amount), description, loan.pk if loan else None]
        + ([product] if product else []) + ([card.pk] if card else []),
        ensure_ascii=False, separators=(",", ":"),
    ).encode()).hexdigest()
    existing = FinancialOperation.objects.filter(actor=actor, idempotency_key=key).select_related("entry").first()
    if existing:
        if not constant_time_compare(existing.request_digest, fingerprint):
            raise TransactionError("This request was already used with different transaction details.")
        return existing.entry

    account_ids = [account_id]
    if recipient:
        target_id = BankAccount.objects.filter(account_number=recipient).values_list("pk", flat=True).first()
        if target_id is None:
            raise TransactionError("The recipient account is unavailable.")
        if target_id == account_id:
            raise TransactionError("Cannot transfer to the same account.")
        account_ids.append(target_id)
    locked = {row.pk: row for row in BankAccount.objects.select_for_update().filter(
        pk__in=account_ids,
    ).order_by("pk")}
    source = locked.get(account_id)
    if not source or source.user_id != owner_id or not source.is_active or source.currency != "ZAR":
        raise TransactionError("The source account is unavailable.")
    target = None
    if recipient:
        target = locked.get(target_id)
        if not target or not target.is_active or target.currency != source.currency:
            raise TransactionError("The recipient account is unavailable.")
    if source.is_restricted or (target and target.is_restricted):
        if not product or (target and source.user_id != target.user_id):
            raise TransactionError("Use the relevant savings product page to move these funds.")
        expected = {
            "goal_add": (False, BankAccount.AccountType.GOAL),
            "goal_close": (BankAccount.AccountType.GOAL, False),
            "fixed_open": (False, BankAccount.AccountType.FIXED),
            "fixed_payout": (BankAccount.AccountType.FIXED, False),
            "fixed_interest": (BankAccount.AccountType.FIXED, None),
        }
        types = (source.account_type if source.is_restricted else False,
                 target.account_type if target and target.is_restricted else False if target else None)
        if expected.get(product) != types:
            raise TransactionError("This savings product operation is invalid.")
    credit = kind in (Types.DEPOSIT, Types.INTEREST, Types.CARD_REFUND)
    if not credit:
        if source.balance < amount:
            raise TransactionError(f"Insufficient funds. Available balance is R {source.balance:,.2f}.")
        if kind != Types.CARD_PAYMENT and product not in {"goal_close", "fixed_payout"}:
            _check_daily_limit(source, amount)

    entry = _entry(
        source, amount=amount, change=amount if credit else -amount, kind=kind,
        description=description or (f"Transfer to {recipient}" if target else Types(kind).label),
        other=target, loan=loan, card=card,
    )
    counter = None
    if target:
        counter = _entry(
            target, amount=amount, change=amount, kind=Types.DEPOSIT, other=source,
            description=f"Transfer from {source.account_number}",
        )
    FinancialOperation.objects.create(
        actor=actor, idempotency_key=key, request_digest=fingerprint,
        entry=entry, counter_entry=counter, related_loan=loan,
    )
    transaction.on_commit(lambda: _notify(entry), robust=True)
    if counter:
        transaction.on_commit(lambda: _notify(counter), robust=True)
    return entry


def _sqlite_contention(error):
    code = getattr(error.__cause__, "sqlite_errorcode", None)
    return (connection.vendor == "sqlite" and code is not None
            and (code & 0xFF) in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED))


def retry_on_sqlite_contention(operation):
    @wraps(operation)
    def run(*args, **kwargs):
        for delay in (0.01, 0.03, 0.06, 0.12, None):
            try:
                return operation(*args, **kwargs)
            except OperationalError as exc:
                if not _sqlite_contention(exc):
                    raise
                if delay is None or connection.in_atomic_block:
                    raise TransactionError("The database is busy. Retry the same request.") from exc
                sleep(delay)
    return run


@sensitive_variables("pin", "pin_hash")
def execute(*, actor, key, account_id, kind, amount, pin, address, description="", recipient=""):
    """Authorize a customer request and return its ledger entry on first use or retry."""
    if not actor.is_authenticated or not actor.is_active or not actor.contacts_verified or actor.totp_secret:
        raise TransactionError("Sign in with a verified email and phone to move funds.")
    if kind not in {Types.DEPOSIT, Types.WITHDRAWAL, Types.TRANSFER} or not isinstance(key, uuid.UUID):
        raise TransactionError("The transaction request is invalid.")
    if kind == Types.TRANSFER and (len(recipient) != 12 or not recipient.isascii() or not recipient.isdigit()):
        raise TransactionError("Enter a 12-digit recipient account number.")
    if kind != Types.TRANSFER and recipient:
        raise TransactionError("The transaction request is invalid.")
    if len(description) > 200:
        raise TransactionError("Use a description of 200 characters or fewer.")
    amount = _validated_amount(amount)

    # Confirm the PIN before starting the financial write transaction.
    pin_hash = None
    for delay in (0.01, 0.03, 0.06, 0.12, None):
        try:
            if pin_hash is None:
                pin_hash = verify_transaction_pin(user=actor, pin=pin, address=address)
            with transaction.atomic():
                current = User.objects.select_for_update().filter(
                    pk=actor.pk, is_active=True, email_verified_at__isnull=False,
                    phone_verified_at__isnull=False, totp_secret="",
                    security_version=actor.security_version,
                ).first()
                if not current or not constant_time_compare(current.transaction_pin_hash, pin_hash):
                    raise TransactionError("Your account security changed. Start the transaction again.")
                return _post(
                    actor=current, key=key, account_id=account_id, owner_id=current.pk, kind=kind,
                    amount=amount, description=description, recipient=recipient,
                )
        except SecurityError as exc:
            raise TransactionError(str(exc)) from exc
        except OperationalError as exc:
            if not _sqlite_contention(exc):
                raise
            if delay is None or connection.in_atomic_block:
                raise TransactionError("The database is busy. Retry this same transaction.") from exc
            sleep(delay)
        except TransactionError:
            audit("transaction_rejected", user=actor, address=address)
            raise


def post_loan_disbursement(*, actor, loan):
    """Post the existing staff-approved disbursement while its loan is locked."""
    if not connection.in_atomic_block:
        raise TransactionError("Loan disbursement must run in the loan approval transaction.")
    if not actor.is_active or not actor.is_staff or not actor.has_perm("loans.disburse_loan"):
        raise TransactionError("You do not have permission to disburse loans.")
    key = uuid.uuid5(uuid.NAMESPACE_URL, f"pepkorbank:loan-disbursement:{loan.pk}")
    if FinancialOperation.objects.filter(related_loan=loan).exists():
        raise TransactionError("This loan has already been disbursed.")
    return _post(
        actor=actor, key=key, account_id=loan.account_id, owner_id=loan.user_id, kind=Types.DEPOSIT,
        amount=_validated_amount(loan.principal_amount),
        description=f"{loan.get_loan_type_display()} disbursement (Loan #{loan.pk})", loan=loan,
    )


def pin_proof(actor, pin, address):
    if not actor.is_authenticated or not actor.is_active or not actor.contacts_verified or actor.totp_secret:
        raise TransactionError("Sign in with verified contact details.")
    try:
        return verify_transaction_pin(user=actor, pin=pin, address=address)
    except SecurityError as exc:
        raise TransactionError(str(exc)) from exc


def lock_holder(actor, proof=None):
    """Reload a verified holder inside the caller's financial transaction."""
    current = User.objects.select_for_update().filter(
        pk=actor.pk, is_active=True, email_verified_at__isnull=False,
        phone_verified_at__isnull=False, totp_secret="", security_version=actor.security_version,
    ).first()
    if not current or (proof is not None and not constant_time_compare(current.transaction_pin_hash, proof)):
        raise TransactionError("Your account security changed. Please sign in again.")
    return current


def post_authorized(*, actor, key, source, kind, amount, description, target=None, product=""):
    """Post an instruction already authorized and locked by its banking service."""
    if not connection.in_atomic_block or kind not in {Types.TRANSFER, Types.PAYMENT, Types.INTEREST}:
        raise TransactionError("Invalid authorized posting.")
    if (kind == Types.INTEREST) == bool(target):
        raise TransactionError("Invalid authorized posting destination.")
    return _post(actor=actor, key=key, account_id=source.pk, owner_id=actor.pk, kind=kind,
                 amount=_validated_amount(amount), description=description,
                 recipient=target.account_number if target else "", product=product)


def post_card_entry(*, actor, card, key, kind, amount, description):
    """Post a simulated card decision after its service has locked the card."""
    if not connection.in_atomic_block or kind not in (Types.CARD_PAYMENT, Types.CARD_REFUND):
        raise TransactionError("Invalid card posting.")
    if kind == Types.CARD_PAYMENT and (actor.pk != card.user_id or not actor.contacts_verified):
        raise TransactionError("Card payment authorization is required.")
    if kind == Types.CARD_REFUND and (not actor.is_active or not actor.is_staff
                                     or not actor.has_perm("cards.refund_card_payment")):
        raise TransactionError("Card refund authorization is required.")
    return _post(actor=actor, key=key, account_id=card.account_id, owner_id=card.user_id,
                 kind=kind, amount=_validated_amount(amount), description=description, card=card)
