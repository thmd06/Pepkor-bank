from ipaddress import ip_network

from cryptography.fernet import Fernet
from django.conf import settings
from django.core.checks import Error, Tags, register


@register(Tags.security)
def check_security_configuration(app_configs, **kwargs):
    errors = []
    if settings.TOTP_ENCRYPTION_KEY:
        try:
            Fernet(settings.TOTP_ENCRYPTION_KEY)
        except (ValueError, TypeError):
            errors.append(Error("PEPKORBANK_TOTP_ENCRYPTION_KEY must be a Fernet key.", id="users.E001"))
    try:
        for value in settings.TRUSTED_PROXY_NETWORKS:
            ip_network(value)
    except ValueError:
        errors.append(Error("PEPKORBANK_TRUSTED_PROXIES must contain IP addresses or CIDRs.",
                            id="users.E002"))
    if (not 1 <= settings.OTP_EXPIRY_SECONDS <= 300 or not 1 <= settings.OTP_ATTEMPTS <= 5
            or settings.OTP_RESEND_SECONDS < 60 or min(
                settings.OTP_SEND_IP, settings.OTP_SEND_CONTACT, settings.OTP_SEND_ACCOUNT,
                settings.OTP_VERIFY_IP, settings.OTP_VERIFY_ACCOUNT, settings.SMS_DAILY_LIMIT,
                settings.SMS_DAILY_PHONE, settings.SMS_DAILY_ACCOUNT,
            ) < 1):
        errors.append(Error("OTP limits are outside the supported range.", id="users.E003"))
    if settings.EMAIL_USE_TLS and settings.EMAIL_USE_SSL:
        errors.append(Error("Choose either SMTP STARTTLS or implicit TLS.", id="users.E004"))
    if (settings.EMAIL_BACKEND == "django.core.mail.backends.smtp.EmailBackend"
            and settings.EMAIL_HOST_PASSWORD and not (settings.EMAIL_USE_TLS or settings.EMAIL_USE_SSL)):
        errors.append(Error("SMTP credentials require a TLS connection.", id="users.E006"))
    if settings.SMS_BACKEND not in {"console", "memory", "twilio"} or (
        settings.SMS_BACKEND == "twilio" and not all((settings.SMS_ACCOUNT_ID, settings.SMS_AUTH_USER,
                                                     settings.SMS_AUTH_SECRET, settings.SMS_SENDER))
    ):
        errors.append(Error("Configure a supported SMS backend and credentials.", id="users.E005"))
    return errors
