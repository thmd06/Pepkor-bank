"""Account management and savings screens."""
from decimal import Decimal

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods

from banking.views import form_page
from core.forms import AuthorizedForm
from transactions.services import TransactionError
from users.security import client_ip

from .forms import ContributionForm, FixedDepositForm, FundingForm, GoalForm, OpenAccountForm, RenameForm
from .models import BankAccount, FixedDeposit, SavingsGoal
from .products import (
    close_account, contribute_or_close_goal, expected_maturity, open_account, open_fixed_deposit,
    rename_account, save_goal,
)


def _post(request):
    return request.POST if request.method == "POST" else None


@login_required
def account_list(request):
    rows = request.user.bank_accounts.all()
    return render(request, "accounts/list.html", {"accounts": rows, "rate": settings.SAVINGS_ANNUAL_RATE})


@login_required
def account_detail(request, pk):
    account = get_object_or_404(request.user.bank_accounts, pk=pk)
    posting_history = account.interest_postings.all()
    return render(request, "accounts/detail.html", {
        "account": account, "posting_history": posting_history[:12],
        "interest": sum(posting_history.values_list("amount", flat=True), Decimal("0.00")),
        "rate": settings.SAVINGS_ANNUAL_RATE,
    })


@login_required
@require_http_methods(["GET", "POST"])
def account_open(request):
    form = OpenAccountForm(_post(request))
    if request.method == "POST" and form.is_valid():
        try:
            account = open_account(user=request.user, address=client_ip(request), **form.cleaned_data)
        except TransactionError as exc:
            form.add_error(None, str(exc))
        else:
            messages.success(request, "Account opened.")
            return redirect("accounts:detail", pk=account.pk)
    return form_page(request, "Open an account", form, "Open account", back="accounts:list")


@login_required
@require_http_methods(["GET", "POST"])
def account_rename(request, pk):
    account = get_object_or_404(request.user.bank_accounts, pk=pk)
    form = RenameForm(_post(request), initial={"name": account.display_name})
    if request.method == "POST" and form.is_valid():
        try:
            rename_account(user=request.user, pk=pk, **form.cleaned_data)
        except TransactionError as exc:
            form.add_error(None, str(exc))
        else:
            messages.success(request, "Display name updated.")
            return redirect("accounts:detail", pk=pk)
    return form_page(request, "Rename account", form, "Save name", back="accounts:list")


@sensitive_post_parameters()
@login_required
@require_http_methods(["GET", "POST"])
def account_close(request, pk):
    account = get_object_or_404(request.user.bank_accounts, pk=pk)
    form = AuthorizedForm(_post(request))
    if request.method == "POST" and form.is_valid():
        try:
            close_account(user=request.user, pk=pk, pin=form.cleaned_data["pin"], address=client_ip(request))
        except TransactionError as exc:
            form.add_error(None, str(exc))
        else:
            messages.success(request, "Account closed. Your transaction history remains available.")
            return redirect("accounts:detail", pk=pk)
    return form_page(request, f"Close {account.name}", form, "Confirm account closure",
                     note="Closure requires a zero balance and no active obligations.", back="accounts:list")


@login_required
def goal_list(request):
    goals = SavingsGoal.objects.filter(account__user=request.user).select_related("account").order_by("closed_at", "name")
    if request.GET.get("status") == "completed":
        goals = goals.filter(completed_at__isnull=False)
    elif request.GET.get("status") == "closed":
        goals = goals.filter(closed_at__isnull=False)
    return render(request, "accounts/goals.html", {"goals": goals})


@login_required
def goal_detail(request, pk):
    goal = get_object_or_404(SavingsGoal.objects.select_related("account"), pk=pk, account__user=request.user)
    return render(request, "accounts/goal.html", {"goal": goal})


@login_required
@require_http_methods(["GET", "POST"])
def goal_edit(request, pk=None):
    goal = get_object_or_404(SavingsGoal, pk=pk, account__user=request.user) if pk else None
    initial = {field: getattr(goal, field) for field in ("name", "target", "target_date")} if goal else {}
    form = GoalForm(_post(request), initial=initial)
    if request.method == "POST" and form.is_valid():
        try:
            goal = save_goal(user=request.user, pk=pk, **form.cleaned_data)
        except TransactionError as exc:
            form.add_error(None, str(exc))
        else:
            messages.success(request, "Savings goal saved.")
            return redirect("accounts:goal", pk=goal.pk)
    return form_page(request, "Edit savings goal" if pk else "Create savings goal", form, "Save goal",
                     back="accounts:goals")


@sensitive_post_parameters()
@login_required
@require_http_methods(["GET", "POST"])
def goal_money(request, pk, action):
    goal = get_object_or_404(SavingsGoal, pk=pk, account__user=request.user)
    form_type = ContributionForm if action == "contribute" else FundingForm
    form = form_type(_post(request), user=request.user)
    form.fields["account"].label = "Pay from" if action == "contribute" else "Release funds into"
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data.copy()
        try:
            contribute_or_close_goal(user=request.user, goal_id=pk, account_id=data.pop("account").pk,
                                     action=action, address=client_ip(request), **data)
        except TransactionError as exc:
            form.add_error(None, str(exc))
        else:
            messages.success(request, "Contribution posted." if action == "contribute" else "Savings goal closed.")
            return redirect("accounts:goal", pk=pk)
    return form_page(request, f"Contribute to {goal.name}" if action == "contribute" else f"Close {goal.name}",
                     form, "Confirm contribution" if action == "contribute" else "Confirm goal closure",
                     note="Closing the goal releases its funds into the account you select." if action == "close" else "",
                     back="accounts:goals")


@login_required
def fixed_list(request):
    rows = FixedDeposit.objects.filter(account__user=request.user).select_related("account").order_by("-opened_on", "-pk")
    return render(request, "accounts/fixed_list.html", {"deposits": rows, "rate": settings.FIXED_ANNUAL_RATE})


@login_required
def fixed_detail(request, pk):
    deposit = get_object_or_404(FixedDeposit.objects.select_related("account", "payout_account"),
                                pk=pk, account__user=request.user)
    return render(request, "accounts/fixed.html", {"deposit": deposit, "expected": expected_maturity(deposit)})


@sensitive_post_parameters()
@login_required
@require_http_methods(["GET", "POST"])
def fixed_open(request):
    form = FixedDepositForm(_post(request), user=request.user)
    form.fields["account"].label = "Funding and maturity payout account"
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data.copy()
        try:
            deposit = open_fixed_deposit(user=request.user, source_id=data.pop("account").pk,
                                         address=client_ip(request), **data)
        except TransactionError as exc:
            form.add_error(None, str(exc))
        else:
            messages.success(request, "Fixed deposit opened.")
            return redirect("accounts:fixed", pk=deposit.pk)
    return form_page(request, "Open a fixed deposit", form, "Authorize fixed deposit", back="accounts:fixed_list",
                     note=f"Simulated rate {settings.FIXED_ANNUAL_RATE}% per year. Actual/365 simple interest. "
                          "Funds are locked through maturity and early withdrawal is unavailable.")
