"""
loans/forms.py — Loan application form.
"""
from decimal import Decimal
from django import forms
from .models import Loan


class LoanApplicationForm(forms.Form):
    loan_type = forms.ChoiceField(
        choices=Loan.LoanType.choices,
        widget=forms.Select(attrs={"class": "form-select"}),
        label="Loan Type",
    )
    principal_amount = forms.DecimalField(
        min_value=Decimal("1000.00"),
        max_value=Decimal("5000000.00"),
        decimal_places=2,
        widget=forms.NumberInput(attrs={
            "class": "form-control",
            "placeholder": "e.g. 50000.00",
            "step": "1000",
        }),
        label="Loan Amount (R)",
    )
    term_months = forms.IntegerField(
        min_value=6,
        max_value=360,
        widget=forms.NumberInput(attrs={
            "class": "form-control",
            "placeholder": "e.g. 60",
        }),
        label="Repayment Term (months)",
    )
    account = forms.ChoiceField(
        widget=forms.Select(attrs={"class": "form-select"}),
        label="Disbursement Account",
    )

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        if user:
            from accounts.models import BankAccount
            accounts = BankAccount.objects.filter(
                user=user, status=BankAccount.AccountStatus.ACTIVE
            )
            self.fields["account"].choices = [
                (a.pk, f"{a.get_account_type_display()} — {a.account_number}")
                for a in accounts
            ]