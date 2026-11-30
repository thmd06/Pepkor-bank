from django import forms

from core.forms import AuthorizedForm, PortalForm, money_field

from .models import Beneficiary, PaymentMandate
from .services import eligible_accounts


class BeneficiaryForm(PortalForm):
    name = forms.CharField(max_length=100)
    account_number = forms.RegexField(r"\A[0-9]{12}\Z", label="Destination account number", max_length=12,
                                      widget=forms.TextInput(attrs={"inputmode": "numeric"}))
    reference = forms.CharField(max_length=100, required=False)
    favourite = forms.BooleanField(required=False)

    def __init__(self, *args, editing=False, **kwargs):
        super().__init__(*args, **kwargs)
        if editing:
            self.fields.pop("account_number")


class BeneficiaryPaymentForm(AuthorizedForm):
    source = forms.ModelChoiceField(queryset=None, label="Pay from")
    amount = money_field("Amount (R)")
    reference = forms.CharField(label="Payment reference", max_length=100, required=False)
    field_order = ("source", "amount", "reference", "pin")

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["source"].queryset = eligible_accounts(user)
        self.fields["source"].label_from_instance = lambda account: f"{account.name} • {account.account_number[-4:]}"


class ScheduleForm(BeneficiaryPaymentForm):
    beneficiary = forms.ModelChoiceField(queryset=Beneficiary.objects.none())
    next_run_at = forms.DateTimeField(
        label="First execution (South African time)", widget=forms.DateTimeInput(
            format="%Y-%m-%dT%H:%M", attrs={"type": "datetime-local"},
        ),
    )
    frequency = forms.ChoiceField(choices=PaymentMandate.Frequency.choices)
    interval_days = forms.IntegerField(label="Custom interval in days", min_value=2, max_value=365, required=False)
    ends_on = forms.DateField(label="End date", required=False, widget=forms.DateInput(attrs={"type": "date"}))
    max_executions = forms.IntegerField(label="Maximum executions", min_value=1, max_value=10000, required=False)
    field_order = ("beneficiary", "source", "amount", "reference", "next_run_at", "frequency",
                   "interval_days", "ends_on", "max_executions", "pin")

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, user=user, **kwargs)
        self.fields["beneficiary"].queryset = user.beneficiaries.filter(removed_at__isnull=True)
