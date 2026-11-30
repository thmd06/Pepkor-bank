"""Customer reporting queries and ledger annotations."""
from datetime import datetime, time, timedelta

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from .models import Category, TransactionLabel

BUILT_IN = (
    "Groceries", "Transport", "Shopping", "Entertainment", "Utilities", "Education",
    "Healthcare", "Salary", "Transfers", "Savings", "Other",
)
SORTS = {
    "newest": ("-created_at", "-pk"), "oldest": ("created_at", "pk"),
    "low": ("amount", "-created_at", "-pk"), "high": ("-amount", "-created_at", "-pk"),
}


def local_boundaries(start, end):
    tz = timezone.get_current_timezone()
    return (
        datetime.combine(start, time.min, tzinfo=tz) if start else None,
        datetime.combine(end + timedelta(days=1), time.min, tzinfo=tz) if end else None,
    )


def customer_history(user, filters):
    from .models import Transaction
    rows = Transaction.objects.filter(account__user=user).select_related("account", "recipient_account", "label__category")
    query = filters.get("query")
    if query:
        accounts = user.beneficiaries.filter(Q(name__icontains=query) | Q(reference__icontains=query)).values("account_id")
        rows = rows.filter(Q(reference_number__icontains=query) | Q(description__icontains=query)
                           | Q(recipient_account_id__in=accounts))
    start, end = local_boundaries(filters.get("start"), filters.get("end"))
    options = {
        "created_at__gte": start, "created_at__lt": end,
        "account": filters.get("account"), "transaction_type": filters.get("kind"),
        "status": filters.get("status"), "amount__gte": filters.get("min_amount"),
        "amount__lte": filters.get("max_amount"),
    }
    return rows.filter(**{key: value for key, value in options.items() if value not in (None, "")}).order_by(
        *SORTS[filters.get("sort") or "newest"],
    )


@transaction.atomic
def set_label(user, entry, selection, new_name):
    if entry.account.user_id != user.pk:
        raise ValueError("This transaction is unavailable.")
    if new_name:
        normal = new_name.strip()
        if any(normal.casefold() == name.casefold() for name in BUILT_IN):
            raise ValueError("Select the existing category with that name.")
        category, _ = Category.objects.get_or_create(user=user, name__iexact=normal, defaults={"name": normal})
        built_in = ""
    elif selection.startswith("custom:"):
        category = Category.objects.filter(user=user, pk=selection.split(":", 1)[1]).first()
        if not category:
            raise ValueError("This category is unavailable.")
        built_in = ""
    else:
        category, built_in = None, selection
        if built_in and built_in not in BUILT_IN:
            raise ValueError("Choose a valid category.")
    if category or built_in:
        TransactionLabel.objects.update_or_create(entry=entry, defaults={"category": category, "built_in": built_in})
    else:
        TransactionLabel.objects.filter(entry=entry).delete()
