"""Canonical email and telephone identifiers."""
import re

import phonenumbers
from django.core.exceptions import ValidationError
from django.core.validators import validate_email

from .models import User


def normalize_contact(channel, value):
    value = value.strip()
    if channel == "email":
        value = value.lower()
        if len(value) > 254:
            raise ValidationError("Enter a valid email address.")
        validate_email(value)
        return value
    if len(value) > 30 or not re.fullmatch(r"\+?[0-9 ().-]+", value):
        raise ValidationError("Enter a valid phone number.")
    try:
        number = phonenumbers.parse(value, "ZA")
    except phonenumbers.NumberParseException:
        raise ValidationError("Enter a valid phone number.") from None
    if not phonenumbers.is_valid_number(number):
        raise ValidationError("Enter a valid phone number.")
    return phonenumbers.format_number(number, phonenumbers.PhoneNumberFormat.E164)


def find_contact(channel, value):
    if channel == "email":
        return User.objects.filter(email__iexact=value).first()
    return User.objects.filter(phone_number=value, phone_verified_at__isnull=False).first()


def contact_value(user, channel, *, verified=True):
    if channel == "email":
        return user.email if user.email_verified_at or not verified else ""
    return user.phone_number if user.phone_verified_at or not verified else ""


def preferred_channel(user):
    return user.two_step_method or "email"
