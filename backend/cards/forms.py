"""
cards/forms.py — Forms for card PIN management.
"""
from django import forms


class SetPinForm(forms.Form):
    new_pin = forms.CharField(
        max_length=4,
        min_length=4,
        widget=forms.PasswordInput(attrs={
            "class": "form-control",
            "placeholder": "Enter 4-digit PIN",
            "maxlength": "4",
            "inputmode": "numeric",
            "pattern": "[0-9]{4}",
        }),
        label="New PIN",
    )
    confirm_pin = forms.CharField(
        max_length=4,
        min_length=4,
        widget=forms.PasswordInput(attrs={
            "class": "form-control",
            "placeholder": "Confirm 4-digit PIN",
            "maxlength": "4",
            "inputmode": "numeric",
            "pattern": "[0-9]{4}",
        }),
        label="Confirm PIN",
    )

    def clean_new_pin(self):
        pin = self.cleaned_data.get("new_pin", "")
        if not pin.isdigit():
            raise forms.ValidationError("PIN must contain digits only.")
        return pin

    def clean(self):
        cleaned = super().clean()
        new_pin = cleaned.get("new_pin")
        confirm_pin = cleaned.get("confirm_pin")
        if new_pin and confirm_pin and new_pin != confirm_pin:
            raise forms.ValidationError("PINs do not match.")
        return cleaned