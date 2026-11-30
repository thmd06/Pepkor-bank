from django.core.management.base import BaseCommand
from django.utils import timezone

from accounts.models import FixedDeposit
from accounts.products import mature_fixed_deposit
from transactions.services import TransactionError


class Command(BaseCommand):
    help = "Post simulated fixed deposit interest and pay out due deposits."

    def handle(self, *args, **options):
        today = timezone.localdate()
        posted = deferred = 0
        for pk in FixedDeposit.objects.filter(matured_at__isnull=True, matures_on__lte=today).values_list("pk", flat=True):
            try:
                posted += mature_fixed_deposit(pk, today)
            except TransactionError:
                deferred += 1
                self.stderr.write(f"Maturity deferred for deposit record {pk}.")
        self.stdout.write(f"Matured {posted} deposits. Deferred {deferred}.")
