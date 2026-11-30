"""Transactional message providers. Public flows never expose provider errors."""
from base64 import b64encode
from http.client import HTTPSConnection
import logging
import re
from urllib.parse import urlencode

from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.template.loader import render_to_string
from django.views.decorators.debug import sensitive_variables

logger = logging.getLogger(__name__)
sms_outbox = []


@sensitive_variables("body", "authorization")
def send_sms(destination, body):
    if settings.SMS_BACKEND == "console":
        print(f"PepkorBank development SMS to {destination}\n{body}")
        return
    if settings.SMS_BACKEND == "memory":
        sms_outbox.append((destination, body))
        return
    if settings.SMS_BACKEND != "twilio" or not all((
        re.fullmatch(r"AC[0-9a-fA-F]{32}", settings.SMS_ACCOUNT_ID),
        settings.SMS_AUTH_USER, settings.SMS_AUTH_SECRET, settings.SMS_SENDER,
    )):
        raise ValueError("Invalid SMS provider configuration")
    authorization = b64encode(f"{settings.SMS_AUTH_USER}:{settings.SMS_AUTH_SECRET}".encode()).decode()
    connection = HTTPSConnection("api.twilio.com", timeout=10)
    try:
        connection.request(
            "POST", f"/2010-04-01/Accounts/{settings.SMS_ACCOUNT_ID}/Messages.json",
            urlencode({"To": destination, "From": settings.SMS_SENDER, "Body": body}),
            {"Authorization": f"Basic {authorization}", "Content-Type": "application/x-www-form-urlencoded"},
        )
        if connection.getresponse().status != 201:
            raise OSError("SMS provider did not accept message")
    finally:
        connection.close()


@sensitive_variables("code")
def deliver_code(channel, destination, code, purpose):
    title = {
        "onboard": "Verify your contact detail", "login": "Confirm your sign-in",
        "reset": "Reset your password", "security": "Confirm a security change",
        "replace": "Verify your new contact detail",
        "migrate": "Confirm your replacement sign-in method",
    }[purpose]
    context = {"title": title, "code": code, "seconds": settings.OTP_EXPIRY_SECONDS}
    try:
        if channel == "sms":
            send_sms(destination, f"PepkorBank Simulation: {title}. Code {code}. "
                                 f"Valid for {settings.OTP_EXPIRY_SECONDS} seconds. Do not share it.")
        else:
            message = EmailMultiAlternatives(
                f"PepkorBank Simulation | {title}", render_to_string("users/mail/otp.txt", context),
                settings.DEFAULT_FROM_EMAIL, [destination],
            )
            message.attach_alternative(render_to_string("users/mail/otp.html", context), "text/html")
            message.send()
    except Exception:
        logger.warning("Security code delivery failed over %s", channel)


def security_notice(channel, destination):
    body = ("A security setting on your PepkorBank Simulation account was changed. "
            "If you did not make this change, review your active sessions and contact the simulation operator.")
    try:
        if channel == "sms":
            send_sms(destination, body)
        else:
            EmailMultiAlternatives("PepkorBank Simulation | Security setting changed", body,
                                   settings.DEFAULT_FROM_EMAIL, [destination]).send()
    except Exception:
        logger.warning("Security notice delivery failed over %s", channel)
