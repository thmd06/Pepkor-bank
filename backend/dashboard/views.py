from django.contrib.auth.decorators import login_required
from django.shortcuts import render
from accounts.models import BankAccount, SavingsGoal
from banking.models import PaymentMandate
from cards.reporting import customer_summary
from transactions.models import Transaction


@login_required
def dashboard_view(request):
    accounts = BankAccount.objects.filter(
        user=request.user, status=BankAccount.AccountStatus.ACTIVE
    ).order_by("-opened_at")

    recent_transactions = Transaction.objects.filter(
        account__user=request.user
    ).select_related("account", "recipient_account").order_by("-created_at")[:5]

    unread_notifications = request.user.notifications.filter(is_read=False).count()

    quick_actions = [
    {"label": "Transfer", "icon": "arrow-left-right",    "color": "pepkor-secondary", "url": "/transfer/"},
    {"label": "Loans",    "icon": "bank",                "color": "success",          "url": "/loans/"},
    {"label": "Deposit",  "icon": "plus-circle",         "color": "pepkor-primary",   "url": "/deposit/"},
    {"label": "History",  "icon": "clock-history",       "color": "warning",          "url": "/history/"},
    {"label": "Cards",    "icon": "credit-card-2-front", "color": "danger",           "url": "/cards/"},
    {"label": "Support",  "icon": "headset",             "color": "info",             "url": "#"},
]
    context = {
        "accounts": accounts,
        "recent_transactions": recent_transactions,
        "unread_notifications": unread_notifications,
        "card_summary": customer_summary(request.user),
        "quick_actions": quick_actions,
        "upcoming": request.user.payment_mandates.filter(
            status=PaymentMandate.Status.PENDING,
        ).select_related("beneficiary")[:5],
        "dashboard_goals": SavingsGoal.objects.filter(
            account__user=request.user, closed_at__isnull=True,
        ).select_related("account").order_by("name")[:4],
    }
    return render(request, "dashboard/dashboard.html", context)
