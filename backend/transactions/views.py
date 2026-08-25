"""
transactions/views.py — Thin views. All logic delegated to services.py.
"""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render

from accounts.models import BankAccount
from .forms import DepositForm, TransferForm, WithdrawForm
from .models import Transaction
from .services import TransactionError, deposit, transfer, withdraw


def _get_user_account(request, account_pk=None):
    """Return the user's primary account, or a specific one if pk given."""
    qs = BankAccount.objects.filter(user=request.user, status=BankAccount.AccountStatus.ACTIVE)
    if account_pk:
        return get_object_or_404(qs, pk=account_pk)
    return qs.order_by("-opened_at").first()


# ── Deposit ───────────────────────────────────────────────────────────────────

@login_required
def deposit_view(request):
    account = _get_user_account(request)
    if not account:
        messages.error(request, "You have no active account to deposit into.")
        return redirect("dashboard:home")

    form = DepositForm(request.POST or None)

    if request.method == "POST" and form.is_valid():
        try:
            tx = deposit(
                account=account,
                amount=form.cleaned_data["amount"],
                description=form.cleaned_data.get("description", ""),
            )
            messages.success(
                request,
                f"R {tx.amount:,.2f} deposited successfully. "
                f"New balance: R {tx.balance_after:,.2f}."
            )
            return redirect("dashboard:home")
        except TransactionError as e:
            messages.error(request, str(e))

    return render(request, "transactions/deposit.html", {
        "form": form,
        "account": account,
    })


# ── Withdraw ──────────────────────────────────────────────────────────────────

@login_required
def withdraw_view(request):
    account = _get_user_account(request)
    if not account:
        messages.error(request, "You have no active account to withdraw from.")
        return redirect("dashboard:home")

    form = WithdrawForm(request.POST or None)

    if request.method == "POST" and form.is_valid():
        try:
            tx = withdraw(
                account=account,
                amount=form.cleaned_data["amount"],
                description=form.cleaned_data.get("description", ""),
            )
            messages.success(
                request,
                f"R {tx.amount:,.2f} withdrawn successfully. "
                f"New balance: R {tx.balance_after:,.2f}."
            )
            return redirect("dashboard:home")
        except TransactionError as e:
            messages.error(request, str(e))

    return render(request, "transactions/withdraw.html", {
        "form": form,
        "account": account,
    })


# ── Transfer ──────────────────────────────────────────────────────────────────

@login_required
def transfer_view(request):
    account = _get_user_account(request)
    if not account:
        messages.error(request, "You have no active account to transfer from.")
        return redirect("dashboard:home")

    form = TransferForm(request.POST or None)

    if request.method == "POST" and form.is_valid():
        to_number = form.cleaned_data["to_account_number"]

        # Resolve recipient account
        try:
            to_account = BankAccount.objects.get(account_number=to_number)
        except BankAccount.DoesNotExist:
            messages.error(request, f"Account {to_number} does not exist.")
            return render(request, "transactions/transfer.html", {
                "form": form,
                "account": account,
            })

        try:
            tx = transfer(
                from_account=account,
                to_account=to_account,
                amount=form.cleaned_data["amount"],
                description=form.cleaned_data.get("description", ""),
            )
            messages.success(
                request,
                f"R {tx.amount:,.2f} transferred successfully to "
                f"{to_number}. New balance: R {tx.balance_after:,.2f}."
            )
            return redirect("dashboard:home")
        except TransactionError as e:
            messages.error(request, str(e))

    return render(request, "transactions/transfer.html", {
        "form": form,
        "account": account,
    })


# ── History ───────────────────────────────────────────────────────────────────

@login_required
def history_view(request):
    transactions = Transaction.objects.filter(
        account__user=request.user
    ).select_related("account", "recipient_account").order_by("-created_at")

    return render(request, "transactions/history.html", {
        "transactions": transactions,
    })