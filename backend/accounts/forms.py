from django import forms

from banking.services import eligible_accounts
from core.forms import AuthorizedForm, PortalForm, RequestForm, money_field

from .models import BankAccount


class RenameForm(PortalForm):
    name = forms.CharField(label="Account display name", max_length=100, required=False)


class OpenAccountForm(RequestForm):
    kind = forms.ChoiceField(label="Account type", choices=[
        (BankAccount.AccountType.CHEQUE, "Cheque"), (BankAccount.AccountType.SAVINGS, "Savings"),
    ])
    name = forms.CharField(label="Account display name", max_length=100, required=False)


class GoalForm(RequestForm):
    name = forms.CharField(label="Goal name", max_length=100)
    target = money_field("Target amount (R)")
    target_date = forms.DateField(required=False, widget=forms.DateInput(
        format="%Y-%m-%d", attrs={"type": "date"},
    ))


class FundingForm(AuthorizedForm):
    account = forms.ModelChoiceField(queryset=BankAccount.objects.none())
    field_order = ("account", "amount", "months", "pin")

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["account"].queryset = eligible_accounts(user)
        self.fields["account"].label_from_instance = lambda account: f"{account.name} • {account.account_number[-4:]}"


class ContributionForm(FundingForm):
    amount = money_field("Amount (R)")


class FixedDepositForm(ContributionForm):
    months = forms.TypedChoiceField(label="Term", coerce=int,
                                    choices=[(n, f"{n} months") for n in (3, 6, 12, 24, 36)])
