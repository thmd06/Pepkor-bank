"""Forms for card management, simulation and history."""
import uuid
from decimal import Decimal

from django import forms

from accounts.models import BankAccount
from core.forms import AuthorizedForm, PortalForm, RequestForm, money_field
from transactions.forms import date_field

from .authorization import MERCHANTS
from .models import Card, CardPayment, CardRefund, LIMIT_CEILING
from .services import CONTROL_FIELDS, LIMIT_FIELDS, PHYSICAL_CONTROLS, eligible_accounts


class StepUpForm(AuthorizedForm):
    key = None


class IssueForm(AuthorizedForm):
    account = forms.ModelChoiceField(queryset=BankAccount.objects.none())
    nickname = forms.CharField(max_length=32, required=False)
    delivery_zone = forms.ChoiceField(choices=Card.DeliveryZone.choices)
    field_order = ["account", "nickname", "delivery_zone", "pin"]

    def __init__(self, *args, user, physical, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["account"].queryset = eligible_accounts(user)
        self.fields["account"].label_from_instance = lambda row: f"{row.name} · ending {row.account_number[-4:]}"
        if not physical:
            self.fields.pop("delivery_zone")


class ReplaceForm(AuthorizedForm):
    reason = forms.ChoiceField(choices=Card.ReplacementReason.choices)

    def __init__(self, *args, expired, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["reason"].choices = [
            (value, label) for value, label in Card.ReplacementReason.choices
            if (value == Card.ReplacementReason.EXPIRED) == expired
        ]


def pin_field(label):
    return forms.RegexField(r"\A[0-9]{4}\Z", label=label, widget=forms.PasswordInput(
        attrs={"inputmode": "numeric", "maxlength": 4, "autocomplete": "off"},
    ))


class SetPinForm(StepUpForm):
    new_pin = pin_field("New physical card PIN")
    confirm_pin = pin_field("Confirm new card PIN")

    def clean(self):
        data = super().clean()
        if data.get("new_pin") and data.get("confirm_pin") and data["new_pin"] != data["confirm_pin"]:
            self.add_error("confirm_pin", "The PINs must match.")
        return data


class LimitsForm(StepUpForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field, label in LIMIT_FIELDS.items():
            self.fields[field] = forms.DecimalField(
                label=f"{label} (R)", min_value=Decimal("0"), max_value=LIMIT_CEILING,
                max_digits=9, decimal_places=2, required=field != "international_limit",
                widget=forms.NumberInput(attrs={"class": "form-control", "step": "0.01"}),
            )
        self.fields["international_limit"].help_text = "Leave blank to apply only the other limits."


class ControlsForm(StepUpForm):
    nickname = forms.CharField(max_length=32, required=False)

    def __init__(self, *args, virtual, **kwargs):
        super().__init__(*args, **kwargs)
        for field, label in CONTROL_FIELDS.items():
            if not virtual or field not in PHYSICAL_CONTROLS:
                self.fields[field] = forms.BooleanField(
                    label=label, required=False, widget=forms.CheckboxInput(attrs={
                        "class": "form-check-input", "role": "switch",
                    }),
                )


class SimulatorForm(AuthorizedForm):
    merchant_reference = forms.UUIDField(widget=forms.HiddenInput, initial=uuid.uuid4)
    merchant_code = forms.ChoiceField(choices=[(key, merchant[0]) for key, merchant in MERCHANTS.items()],
                                      label="Fictional merchant")
    amount = money_field("Amount")
    channel = forms.ChoiceField(choices=CardPayment.Channel.choices)
    currency = forms.ChoiceField(choices=[("ZAR", "ZAR"), ("USD", "USD · decline test"), ("EUR", "EUR · decline test")])
    international = forms.BooleanField(label="Simulate an international payment", required=False)
    card_pin = pin_field("Physical card PIN for ATM or point of sale")
    field_order = ["merchant_code", "amount", "channel", "currency", "international", "card_pin", "pin"]

    def __init__(self, *args, virtual, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["card_pin"].required = False
        if virtual:
            self.fields.pop("card_pin")


class RefundForm(RequestForm):
    amount = money_field("Refund amount (R)")
    reason = forms.ChoiceField(choices=CardRefund.Reason.choices)


class HistoryForm(PortalForm):
    card = forms.ModelChoiceField(queryset=Card.objects.none(), required=False, empty_label="All cards")
    start = date_field("From")
    end = date_field("Through")
    merchant = forms.CharField(max_length=64, required=False)
    status = forms.ChoiceField(choices=[("", "All statuses"), *CardPayment.Status.choices], required=False)
    category = forms.ChoiceField(choices=[("", "All categories"), *CardPayment.Category.choices], required=False)
    channel = forms.ChoiceField(choices=[("", "All channels"), *CardPayment.Channel.choices], required=False)
    minimum = forms.DecimalField(label="Minimum amount", min_value=0, max_digits=15, decimal_places=2, required=False)
    maximum = forms.DecimalField(label="Maximum amount", min_value=0, max_digits=15, decimal_places=2, required=False)

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["card"].queryset = user.cards.filter(account__user=user)
        self.fields["card"].label_from_instance = lambda row: f"{row.label} · {row.last_four_digits}"

    def clean(self):
        data = super().clean()
        if data.get("start") and data.get("end") and data["start"] > data["end"]:
            self.add_error("end", "The end date must be on or after the start.")
        if data.get("minimum") is not None and data.get("maximum") is not None and data["minimum"] > data["maximum"]:
            self.add_error("maximum", "The maximum must be at least the minimum.")
        return data
