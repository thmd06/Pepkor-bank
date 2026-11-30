"""
users/forms.py
──────────────
Django forms for user registration and login.
Forms handle validation only — no business logic lives here.
"""
from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password

from .contacts import normalize_contact

User = get_user_model()


class RegistrationForm(forms.Form):
    first_name = forms.CharField(
        max_length=150,
        widget=forms.TextInput(attrs={
            "class": "form-control",
            "placeholder": "First name",
            "autocomplete": "given-name",
        }),
        error_messages={"required": "Please enter your first name."},
    )
    last_name = forms.CharField(
        max_length=150,
        widget=forms.TextInput(attrs={
            "class": "form-control",
            "placeholder": "Last name",
            "autocomplete": "family-name",
        }),
        error_messages={"required": "Please enter your last name."},
    )
    email = forms.EmailField(
        max_length=User._meta.get_field("email").max_length,
        widget=forms.EmailInput(attrs={
            "class": "form-control",
            "placeholder": "Email address",
            "autocomplete": "email",
        }),
        error_messages={"required": "Please enter your email address."},
    )
    phone_number = forms.CharField(
        max_length=30,
        required=True,
        widget=forms.TextInput(attrs={
            "class": "form-control",
            "placeholder": "+27 83 123 4567",
            "autocomplete": "tel",
        }),
    )
    password1 = forms.CharField(
        strip=False,
        label="Password",
        widget=forms.PasswordInput(attrs={
            "class": "form-control",
            "placeholder": "Create a password",
            "autocomplete": "new-password",
        }),
        error_messages={"required": "Please create a password."},
    )
    password2 = forms.CharField(
        strip=False,
        label="Confirm password",
        widget=forms.PasswordInput(attrs={
            "class": "form-control",
            "placeholder": "Repeat your password",
            "autocomplete": "new-password",
        }),
        error_messages={"required": "Please confirm your password."},
    )

    def clean_phone_number(self):
        return normalize_contact("sms", self.cleaned_data["phone_number"])

    def clean_email(self):
        return self.cleaned_data["email"].strip().lower()

    def clean(self):
        cleaned = super().clean()
        p1 = cleaned.get("password1")
        p2 = cleaned.get("password2")
        if p1 and p2 and p1 != p2:
            self.add_error("password2", "Passwords do not match.")
        if p1:
            candidate = User(email=cleaned.get("email", ""), first_name=cleaned.get("first_name", ""),
                             last_name=cleaned.get("last_name", ""))
            try:
                validate_password(p1, user=candidate)
            except forms.ValidationError as exc:
                self.add_error("password1", exc)
        return cleaned



def password_field(label, autocomplete):
    return forms.CharField(label=label, strip=False, max_length=4096, widget=forms.PasswordInput(
        attrs={"class": "form-control", "autocomplete": autocomplete},
    ))


class IdentifierForm(forms.Form):
    identifier = forms.CharField(label="Email address or phone number", max_length=254, widget=forms.TextInput(
        attrs={"class": "form-control", "autocomplete": "username", "autocapitalize": "off"},
    ))

    def clean_identifier(self):
        value = self.cleaned_data["identifier"]
        channel = "email" if "@" in value else "sms"
        return channel, normalize_contact(channel, value)


class LoginForm(IdentifierForm):
    password = password_field("Password", "current-password")


class ContactForm(forms.Form):
    value = forms.CharField(max_length=254, widget=forms.TextInput(attrs={"class": "form-control"}))

    def __init__(self, *args, channel, **kwargs):
        super().__init__(*args, **kwargs)
        self.channel = channel
        self.fields["value"].label = "Email address" if channel == "email" else "Phone number"

    def clean_value(self):
        return normalize_contact(self.channel, self.cleaned_data["value"])


class CodeForm(forms.Form):
    code = forms.RegexField(r"\A[0-9]{6}\Z", label="Six-digit security code", widget=forms.PasswordInput(
        attrs={"class": "form-control", "inputmode": "numeric", "autocomplete": "one-time-code", "maxlength": 6},
    ))


class LegacyProofForm(forms.Form):
    code = forms.CharField(label="Previous authenticator code or migration recovery code", max_length=24,
                           widget=forms.PasswordInput(attrs={"class": "form-control"}))


class MigrationMethodForm(forms.Form):
    channel = forms.ChoiceField(label="Replacement sign-in method", choices=[("email", "Email"), ("sms", "SMS")],
                                widget=forms.Select(attrs={"class": "form-select"}))


class PasswordRecoveryForm(CodeForm):
    password = password_field("New password", "new-password")
    confirm = password_field("Confirm new password", "new-password")

    def clean(self):
        data = super().clean()
        if data.get("password") and data.get("confirm") and data["password"] != data["confirm"]:
            self.add_error("confirm", "Passwords do not match.")
        return data


class SecurityChangeForm(forms.Form):
    password = password_field("Current password", "current-password")

    def __init__(self, *args, action, staff=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.action = action
        if action == "method":
            methods = [("email", "Email"), ("sms", "SMS")]
            if not staff:
                methods.insert(0, ("", "Off"))
            self.fields["value"] = forms.ChoiceField(choices=methods, label="Sign-in verification",
                                                     required=staff, widget=forms.Select(attrs={"class": "form-select"}))
        elif action == "pin":
            self.fields["value"] = forms.RegexField(r"\A[0-9]{6}\Z", label="New six-digit transaction PIN",
                                                   widget=forms.PasswordInput(attrs={"class": "form-control", "inputmode": "numeric"}))
            self.fields["confirm"] = forms.CharField(label="Confirm transaction PIN", max_length=6,
                                                     widget=forms.PasswordInput(attrs={"class": "form-control", "inputmode": "numeric"}))
        else:
            self.fields["value"] = forms.CharField(label="New email address" if action == "email" else "New phone number",
                                                   max_length=254, widget=forms.TextInput(attrs={"class": "form-control"}))

    def clean(self):
        data = super().clean()
        if self.action in {"email", "sms"} and data.get("value"):
            try:
                data["value"] = normalize_contact(self.action, data["value"])
            except forms.ValidationError as exc:
                self.add_error("value", exc)
        if self.action == "pin" and data.get("value") and data.get("value") != data.get("confirm"):
            self.add_error("confirm", "PINs do not match.")
        return data
