"""Bank account creation and account number allocation."""
import logging
from secrets import randbelow

from django.db import IntegrityError, transaction

from .models import BankAccount

logger = logging.getLogger(__name__)


class AccountCreationError(Exception):
    """An account could not be created."""


def _generate_account_number() -> str:
    return f"{randbelow(10**12):012d}"


@transaction.atomic
def create_account(*, user, account_type=BankAccount.AccountType.CHEQUE, display_name="", issue_debit=True,
                   opening_key=None):
    for _ in range(10):
        number = _generate_account_number()
        try:
            with transaction.atomic():
                account = BankAccount.objects.create(
                    user=user, account_number=number, account_type=account_type, display_name=display_name,
                    opening_key=opening_key,
                )
        except IntegrityError as exc:
            if not BankAccount.objects.filter(account_number=number).exists():
                raise AccountCreationError("Bank account could not be created.") from exc
        else:
            break
    else:
        raise AccountCreationError("Could not allocate a bank account number. Please try again.")

    # Card issuance is an existing optional part of account creation.
    if issue_debit:
        try:
            from cards.services import issue_card
            issue_card(user=user, account=account)
        except Exception:
            logger.warning("Card issuance failed for account id=%s", account.pk)
    return account
