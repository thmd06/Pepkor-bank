"""
transactions/forms.py — Forms for deposit, withdrawal, and transfer.
"""
from decimal import Decimal, InvalidOperation
from django import forms


class DepositForm(forms.Form):
    amount = forms.DecimalField(
        max_digits=15,
        decimal_places=2,
        min_value=Decimal("1.00"),
        widget=forms.NumberInput(attrs={
            "class": "form-control",
            "placeholder": "0.00",
            "step": "0.01",
        }),
        label="Amount (R)",
    )
    description = forms.CharField(
        max_length=200,
        required=False,
        widget=forms.TextInput(attrs={
            "class": "form-control",
            "placeholder": "Optional description",
        }),
        label="Description",
    )

    def clean_amount(self):
        amount = self.cleaned_data.get("amount")
        if amount is None or amount <= Decimal("0.00"):
            raise forms.ValidationError("Amount must be greater than R 0.00.")
        return amount


class WithdrawForm(forms.Form):
    amount = forms.DecimalField(
        max_digits=15,
        decimal_places=2,
        min_value=Decimal("1.00"),
        widget=forms.NumberInput(attrs={
            "class": "form-control",
            "placeholder": "0.00",
            "step": "0.01",
        }),
        label="Amount (R)",
    )
    description = forms.CharField(
        max_length=200,
        required=False,
        widget=forms.TextInput(attrs={
            "class": "form-control",
            "placeholder": "Optional description",
        }),
        label="Description",
    )

    def clean_amount(self):
        amount = self.cleaned_data.get("amount")
        if amount is None or amount <= Decimal("0.00"):
            raise forms.ValidationError("Amount must be greater than R 0.00.")
        return amount


class TransferForm(forms.Form):
    to_account_number = forms.CharField(
        max_length=12,
        widget=forms.TextInput(attrs={
            "class": "form-control",
            "placeholder": "12-digit account number",
            "maxlength": "12",
        }),
        label="Recipient Account Number",
    )
    amount = forms.DecimalField(
        max_digits=15,
        decimal_places=2,
        min_value=Decimal("1.00"),
        widget=forms.NumberInput(attrs={
            "class": "form-control",
            "placeholder": "0.00",
            "step": "0.01",
        }),
        label="Amount (R)",
    )
    description = forms.CharField(
        max_length=200,
        required=False,
        widget=forms.TextInput(attrs={
            "class": "form-control",
            "placeholder": "Optional description (e.g. Rent payment)",
        }),
        label="Description",
    )

    def clean_to_account_number(self):
        number = self.cleaned_data.get("to_account_number", "").strip()
        if not number.isdigit() or len(number) != 12:
            raise forms.ValidationError("Account number must be exactly 12 digits.")
        return number

    def clean_amount(self):
        amount = self.cleaned_data.get("amount")
        if amount is None or amount <= Decimal("0.00"):
            raise forms.ValidationError("Amount must be greater than R 0.00.")
        return amount