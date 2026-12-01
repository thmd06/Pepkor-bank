"""Bank account creation and account number allocation."""
from secrets import randbelow

from django.db import IntegrityError, transaction

from .models import BankAccount

class AccountCreationError(Exception):
    """An account could not be created."""


def _generate_account_number() -> str:
    return f"{randbelow(10**12):012d}"


@transaction.atomic
def create_account(*, user, account_type=BankAccount.AccountType.CHEQUE, display_name="",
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

    return account
