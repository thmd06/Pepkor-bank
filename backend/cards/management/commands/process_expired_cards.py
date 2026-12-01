from django.core.management.base import BaseCommand
from django.utils import timezone

from cards.models import Card, LIVE_STATUSES
from cards.services import mark_expired, unexpired


class Command(BaseCommand):
    help = "Record expiration of simulated cards through the current local month."

    def handle(self, *args, **options):
        today = timezone.localdate()
        candidates = list(Card.objects.filter(status__in=LIVE_STATUSES).exclude(
            unexpired(today),
        ).order_by("pk").values_list("pk", flat=True))
        count = sum(mark_expired(pk, today) for pk in candidates)
        self.stdout.write(f"Expired {count} simulated cards.")
