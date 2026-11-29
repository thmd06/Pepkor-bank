"""
users/forms.py
──────────────
Django forms for user registration and login.
Forms handle validation only — no business logic lives here.
"""
from django import forms
from django.contrib.auth import authenticate, get_user_model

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
        max_length=20,
        required=False,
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

    def clean_email(self):
        return self.cleaned_data["email"].strip().lower()

    def clean(self):
        cleaned = super().clean()
        p1 = cleaned.get("password1")
        p2 = cleaned.get("password2")
        if p1 and p2 and p1 != p2:
            self.add_error("password2", "Passwords do not match.")
        return cleaned


class LoginForm(forms.Form):
    email = forms.EmailField(
        max_length=User._meta.get_field("email").max_length,
        widget=forms.EmailInput(attrs={
            "class": "form-control",
            "placeholder": "Email address",
            "autocomplete": "email",
            "autofocus": True,
        }),
        error_messages={"required": "Please enter your email address."},
    )
    password = forms.CharField(
        strip=False,
        widget=forms.PasswordInput(attrs={
            "class": "form-control",
            "placeholder": "Password",
            "autocomplete": "current-password",
        }),
        error_messages={"required": "Please enter your password."},
    )

    def clean_email(self):
        return self.cleaned_data["email"].strip().lower()
