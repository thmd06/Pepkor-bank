import uuid
from decimal import Decimal

from django import forms


class PortalForm(forms.Form):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            widget = field.widget
            if isinstance(widget, forms.CheckboxInput):
                widget.attrs.setdefault("class", "form-check-input")
            elif isinstance(widget, forms.Select):
                widget.attrs.setdefault("class", "form-select")
            elif not widget.is_hidden:
                widget.attrs.setdefault("class", "form-control")


class RequestForm(PortalForm):
    key = forms.UUIDField(widget=forms.HiddenInput, initial=uuid.uuid4)


class AuthorizedForm(RequestForm):
    pin = forms.RegexField(
        r"\A[0-9]{6}\Z", label="Transaction PIN",
        widget=forms.PasswordInput(attrs={"inputmode": "numeric", "maxlength": 6}),
    )


def money_field(label):
    return forms.DecimalField(label=label, max_digits=15, decimal_places=2, min_value=Decimal("0.01"),
                              widget=forms.NumberInput(attrs={"step": "0.01"}))
