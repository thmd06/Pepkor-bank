from datetime import date, timedelta

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from accounts.interest import process_savings_interest
from accounts.models import BankAccount
from transactions.services import TransactionError


class Command(BaseCommand):
    help = "Accrue completed days and post completed savings interest periods."

    def add_arguments(self, parser):
        parser.add_argument("--through", type=date.fromisoformat)

    def handle(self, *args, **options):
        through = options["through"] or timezone.localdate() - timedelta(days=1)
        if through >= timezone.localdate():
            raise CommandError("Select a completed local day.")
        accounts = BankAccount.objects.filter(
            status=BankAccount.AccountStatus.ACTIVE, account_type=BankAccount.AccountType.SAVINGS,
        ).values_list("pk", flat=True)
        total = deferred = 0
        for pk in accounts:
            try:
                total += process_savings_interest(pk, through)
            except TransactionError:
                deferred += 1
                self.stderr.write(f"Savings processing deferred for account record {pk}.")
        self.stdout.write(f"Accrued {total} account-days. Deferred {deferred} accounts.")
