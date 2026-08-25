"""
accounts/services.py
────────────────────
Business logic for bank account management.
Views and other services call these functions — no logic lives in views.
"""
import logging
import random
import string

from django.db import transaction

from .models import BankAccount

logger = logging.getLogger(__name__)


class AccountCreationError(Exception):
    """Raised when account creation fails for a known reason."""
    pass


def _generate_account_number() -> str:
    for _ in range(10):
        number = "".join(random.choices(string.digits, k=12))
        if not BankAccount.objects.filter(account_number=number).exists():
            return number
    raise AccountCreationError(
        "Could not generate a unique account number. Please try again."
    )


@transaction.atomic
def create_account(*, user, account_type: str = BankAccount.AccountType.CHEQUE) -> BankAccount:
    try:
        account = BankAccount.objects.create(
            user=user,
            account_number=_generate_account_number(),
            account_type=account_type,
            status=BankAccount.AccountStatus.ACTIVE,
            currency="ZAR",
        )
    except AccountCreationError:
        raise
    except Exception as exc:
        logger.error("Account creation failed for user %s: %s", user.pk, exc)
        raise AccountCreationError(
            "Bank account could not be created. Please contact support."
        ) from exc

    logger.info(
        "New account created: account_number=%s user=%s type=%s",
        account.account_number, user.pk, account_type,
    )

    # Auto-issue a debit card for the new account
    try:
        from cards.services import issue_card
        issue_card(user=user, account=account)
    except Exception as exc:
        logger.error("Card issuance failed for account %s: %s", account.account_number, exc)
        # Don't block account creation if card issuance fails

    return account