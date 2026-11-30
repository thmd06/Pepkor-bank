from django.core.management.base import BaseCommand, CommandError

from banking.services import process_due_payments


class Command(BaseCommand):
    help = "Apply due simulated payment mandates through the audited ledger."

    def add_arguments(self, parser):
        parser.add_argument("--limit", type=int, default=100)

    def handle(self, *args, **options):
        if not 1 <= options["limit"] <= 1000:
            raise CommandError("Choose a batch of 1 to 1000 mandates.")
        posted, failed = process_due_payments(limit=options["limit"])
        self.stdout.write(f"Posted {posted} payments. Recorded {failed} failures.")
