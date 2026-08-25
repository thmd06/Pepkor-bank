"""
loans/views.py — Thin views. All logic delegated to services.py.
"""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render

from accounts.models import BankAccount
from .forms import LoanApplicationForm
from .models import Loan
from .services import LoanError, apply_for_loan, calculate_loan_summary
from decimal import Decimal


@login_required
def loan_list_view(request):
    loans = Loan.objects.filter(user=request.user).order_by("-applied_at")
    return render(request, "loans/loan_list.html", {"loans": loans})


@login_required
def loan_detail_view(request, loan_pk):
    loan = get_object_or_404(Loan, pk=loan_pk, user=request.user)
    repayments = loan.repayments.all().order_by("instalment_number")
    return render(request, "loans/loan_detail.html", {
        "loan": loan,
        "repayments": repayments,
    })


@login_required
def loan_apply_view(request):
    form = LoanApplicationForm(request.POST or None, user=request.user)

    # Live calculator preview (GET params)
    preview = None
    if request.method == "GET":
        amt = request.GET.get("amount")
        rate = request.GET.get("rate")
        term = request.GET.get("term")
        if amt and rate and term:
            try:
                preview = calculate_loan_summary(
                    Decimal(amt), Decimal(rate), int(term)
                )
            except Exception:
                pass

    if request.method == "POST" and form.is_valid():
        cd = form.cleaned_data
        try:
            account = BankAccount.objects.get(
                pk=cd["account"], user=request.user
            )
            loan = apply_for_loan(
                user=request.user,
                account=account,
                loan_type=cd["loan_type"],
                principal_amount=cd["principal_amount"],
                term_months=cd["term_months"],
            )
            messages.success(
                request,
                f"Loan application submitted successfully. Reference: #{loan.pk}"
            )
            return redirect("loans:detail", loan_pk=loan.pk)
        except LoanError as e:
            messages.error(request, str(e))
        except BankAccount.DoesNotExist:
            messages.error(request, "Invalid account selected.")

    return render(request, "loans/loan_apply.html", {
        "form": form,
        "preview": preview,
    })