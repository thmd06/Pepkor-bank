"""Forms for simulated deposits, withdrawals and transfers."""
from calendar import monthrange
from datetime import date
from decimal import Decimal

from django import forms
from django.utils import timezone

from core.forms import PortalForm

from .history import BUILT_IN
from .models import Transaction


class DepositForm(forms.Form):
    request_token = forms.CharField(widget=forms.HiddenInput, max_length=500)
    amount = forms.DecimalField(
        max_digits=15, decimal_places=2, min_value=Decimal("1.00"), label="Amount (R)",
        widget=forms.NumberInput(attrs={"class": "form-control", "placeholder": "0.00", "step": "0.01"}),
    )
    description = forms.CharField(
        max_length=200, required=False, label="Description",
        widget=forms.TextInput(attrs={"class": "form-control", "placeholder": "Optional description"}),
    )
    pin = forms.RegexField(
        r"\A[0-9]{6}\Z", label="Transaction PIN",
        widget=forms.PasswordInput(attrs={"class": "form-control", "inputmode": "numeric", "maxlength": 6}),
    )


class TransferForm(DepositForm):
    to_account_number = forms.RegexField(
        r"\A[0-9]{12}\Z", max_length=12, label="Recipient account number",
        error_messages={"invalid": "Enter a 12-digit account number."},
        widget=forms.TextInput(attrs={"class": "form-control", "inputmode": "numeric", "maxlength": 12}),
    )


def date_field(label):
    return forms.DateField(label=label, required=False,
                           widget=forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}))


class HistoryForm(PortalForm):
    query = forms.CharField(label="Reference or beneficiary", max_length=100, required=False)
    start = date_field("From")
    end = date_field("Through")
    min_amount = forms.DecimalField(label="Minimum amount (R)", min_value=0, max_digits=15, decimal_places=2, required=False)
    max_amount = forms.DecimalField(label="Maximum amount (R)", min_value=0, max_digits=15, decimal_places=2, required=False)
    kind = forms.ChoiceField(label="Type", choices=[("", "All types"), *Transaction.TransactionType.choices], required=False)
    status = forms.ChoiceField(choices=[("", "All statuses"), *Transaction.TransactionStatus.choices], required=False)
    account = forms.ModelChoiceField(queryset=None, required=False, empty_label="All accounts")
    sort = forms.ChoiceField(label="Sort by", required=False, choices=[
        ("newest", "Newest first"), ("oldest", "Oldest first"), ("low", "Lowest amount"), ("high", "Highest amount"),
    ])

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["account"].queryset = user.bank_accounts.all()
        self.fields["account"].label_from_instance = lambda account: f"{account.name} • {account.account_number[-4:]}"

    def clean(self):
        data = super().clean()
        if data.get("start") and data.get("end") and data["start"] > data["end"]:
            self.add_error("end", "The end date must be on or after the start.")
        if data.get("min_amount") is not None and data.get("max_amount") is not None:
            if data["min_amount"] > data["max_amount"]:
                self.add_error("max_amount", "The maximum must be at least the minimum.")
        return data


class StatementForm(PortalForm):
    account = forms.ModelChoiceField(queryset=None)
    month = forms.RegexField(r"\A[0-9]{4}-[0-9]{2}\Z", required=False, label="Statement month",
                             widget=forms.TextInput(attrs={"type": "month"}))
    start = date_field("Custom start")
    end = date_field("Custom end")

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["account"].queryset = user.bank_accounts.all()
        self.fields["account"].label_from_instance = lambda account: f"{account.name} • {account.account_number[-4:]}"

    def clean(self):
        data = super().clean()
        start, end = data.get("start"), data.get("end")
        if data.get("month"):
            try:
                month = date.fromisoformat(data["month"] + "-01")
                start = month
                end = min(timezone.localdate(), month.replace(day=monthrange(month.year, month.month)[1]))
            except ValueError:
                self.add_error("month", "Choose a valid month.")
                return data
        if not start or not end or start > end or end > timezone.localdate():
            raise forms.ValidationError("Select a month or a valid date range ending today or earlier.")
        data.update(start=start, end=end)
        return data


class CategoryForm(PortalForm):
    selection = forms.ChoiceField(label="Category", required=False)
    new_name = forms.CharField(label="Or create a category", max_length=55, required=False)

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["selection"].choices = [
            ("", "No category"), *((name, name) for name in BUILT_IN),
            *((f"custom:{category.pk}", category.name) for category in user.transaction_categories.all()),
        ]
