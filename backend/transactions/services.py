"""
transactions/services.py — Business logic for all financial operations.
All functions are atomic. Never call these from templates — views only.
"""
import logging
from decimal import Decimal

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from accounts.models import BankAccount
from .models import Transaction

logger = logging.getLogger(__name__)


class TransactionError(Exception):
    pass


def _assert_account_active(account: BankAccount):
    if not account.is_active:
        raise TransactionError(
            f"Account {account.account_number} is not active."
        )


def _check_daily_transfer_total(account: BankAccount, amount: Decimal):
    """
    Sum all TRANSFER/WITHDRAWAL transactions completed today and
    ensure adding `amount` won't exceed the daily limit.
    """
    today_start = timezone.now().replace(hour=0, minute=0, second=0, microsecond=0)
    spent_today = (
        Transaction.objects.filter(
            account=account,
            transaction_type__in=[
                Transaction.TransactionType.TRANSFER,
                Transaction.TransactionType.WITHDRAWAL,
            ],
            status=Transaction.TransactionStatus.COMPLETED,
            created_at__gte=today_start,
        ).aggregate(total=Sum("amount"))["total"]
        or Decimal("0.00")
    )

    if spent_today + amount > account.daily_transfer_limit:
        remaining = account.daily_transfer_limit - spent_today
        raise TransactionError(
            f"Daily transfer limit exceeded. "
            f"You have R {remaining:,.2f} remaining for today."
        )


def _fire_transaction_notification(user, tx: Transaction):
    """Fire a notification for a completed transaction. Silently skips on error."""
    try:
        from notifications.services import notify_transaction
        notify_transaction(
            user=user,
            amount=tx.amount,
            transaction_type=tx.get_transaction_type_display(),
            balance_after=tx.balance_after,
            reference=tx.reference_number,
        )
    except Exception as exc:
        logger.warning("Notification failed for tx %s: %s", tx.reference_number, exc)


@transaction.atomic
def deposit(*, account: BankAccount, amount: Decimal, description: str = "") -> Transaction:
    """Credit `amount` into `account`. Returns the completed Transaction."""
    if amount <= Decimal("0.00"):
        raise TransactionError("Deposit amount must be greater than zero.")

    _assert_account_active(account)

    # Lock the row to prevent race conditions
    account = BankAccount.objects.select_for_update().get(pk=account.pk)
    account.balance += amount
    account.save(update_fields=["balance", "updated_at"])

    tx = Transaction.objects.create(
        account=account,
        transaction_type=Transaction.TransactionType.DEPOSIT,
        status=Transaction.TransactionStatus.COMPLETED,
        amount=amount,
        description=description or "Deposit",
        balance_after=account.balance,
    )

    logger.info(
        "DEPOSIT account=%s amount=%s balance_after=%s ref=%s",
        account.account_number, amount, account.balance, tx.reference_number,
    )

    _fire_transaction_notification(account.user, tx)
    return tx


@transaction.atomic
def withdraw(*, account: BankAccount, amount: Decimal, description: str = "") -> Transaction:
    """Debit `amount` from `account`. Returns the completed Transaction."""
    if amount <= Decimal("0.00"):
        raise TransactionError("Withdrawal amount must be greater than zero.")

    _assert_account_active(account)

    account = BankAccount.objects.select_for_update().get(pk=account.pk)

    if account.balance < amount:
        raise TransactionError(
            f"Insufficient funds. Available balance: R {account.balance:,.2f}."
        )

    _check_daily_transfer_total(account, amount)

    account.balance -= amount
    account.save(update_fields=["balance", "updated_at"])

    tx = Transaction.objects.create(
        account=account,
        transaction_type=Transaction.TransactionType.WITHDRAWAL,
        status=Transaction.TransactionStatus.COMPLETED,
        amount=amount,
        description=description or "Withdrawal",
        balance_after=account.balance,
    )

    logger.info(
        "WITHDRAWAL account=%s amount=%s balance_after=%s ref=%s",
        account.account_number, amount, account.balance, tx.reference_number,
    )

    _fire_transaction_notification(account.user, tx)
    return tx


@transaction.atomic
def transfer(
    *,
    from_account: BankAccount,
    to_account: BankAccount,
    amount: Decimal,
    description: str = "",
) -> Transaction:
    """
    Move `amount` from `from_account` to `to_account`.
    Creates two Transaction records (debit + credit).
    Returns the debit Transaction.
    """
    if amount <= Decimal("0.00"):
        raise TransactionError("Transfer amount must be greater than zero.")

    if from_account.pk == to_account.pk:
        raise TransactionError("Cannot transfer to the same account.")

    _assert_account_active(from_account)
    _assert_account_active(to_account)

    # Lock both rows in consistent order to avoid deadlocks
    pks = sorted([from_account.pk, to_account.pk])
    accounts = {
        a.pk: a
        for a in BankAccount.objects.select_for_update().filter(pk__in=pks)
    }
    from_account = accounts[from_account.pk]
    to_account   = accounts[to_account.pk]

    if from_account.balance < amount:
        raise TransactionError(
            f"Insufficient funds. Available balance: R {from_account.balance:,.2f}."
        )

    _check_daily_transfer_total(from_account, amount)

    # Debit sender
    from_account.balance -= amount
    from_account.save(update_fields=["balance", "updated_at"])

    # Credit recipient
    to_account.balance += amount
    to_account.save(update_fields=["balance", "updated_at"])

    desc = description or f"Transfer to {to_account.account_number}"

    # Debit record (the one we return)
    debit_tx = Transaction.objects.create(
        account=from_account,
        recipient_account=to_account,
        transaction_type=Transaction.TransactionType.TRANSFER,
        status=Transaction.TransactionStatus.COMPLETED,
        amount=amount,
        description=desc,
        balance_after=from_account.balance,
    )

    # Credit record on recipient side
    credit_tx = Transaction.objects.create(
        account=to_account,
        recipient_account=from_account,
        transaction_type=Transaction.TransactionType.DEPOSIT,
        status=Transaction.TransactionStatus.COMPLETED,
        amount=amount,
        description=f"Transfer from {from_account.account_number}",
        balance_after=to_account.balance,
    )

    logger.info(
        "TRANSFER from=%s to=%s amount=%s ref=%s",
        from_account.account_number, to_account.account_number,
        amount, debit_tx.reference_number,
    )

    _fire_transaction_notification(from_account.user, debit_tx)
    _fire_transaction_notification(to_account.user, credit_tx)
    return debit_tx
