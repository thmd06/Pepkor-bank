from decimal import Decimal

from django.db.models import Count, Q
from django.utils import timezone

from .authorization import ZA, spending_windows
from .models import Card, CardPayment, LIVE_STATUSES
from .services import unexpired


def customer_summary(user):
    now = timezone.now()
    _, month = spending_windows(now)
    current = unexpired(timezone.localdate(now, ZA))
    status = Card.CardStatus
    cards = user.cards.filter(account__user=user)
    totals = cards.aggregate(
        active=Count("pk", filter=Q(status=status.ACTIVE) & current),
        frozen=Count("pk", filter=Q(status__in=(status.BLOCKED, status.SUSPENDED)) & current),
        expired=Count("pk", filter=Q(status=status.EXPIRED) | (Q(status__in=LIVE_STATUSES) & ~current)),
    )
    payments = CardPayment.objects.filter(card__in=cards)
    amounts = payments.filter(status=CardPayment.Status.CAPTURED, created_at__gte=month,
                              created_at__lte=now).exclude(channel=CardPayment.Channel.ATM).values_list("amount", flat=True)
    return totals | {"spent": sum(amounts, Decimal("0.00")), "recent": payments.select_related("card")[:4]}
