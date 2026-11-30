# Email and SMS setup

Use `backend/.env.example` as a reference when adding settings to your existing private `backend/.env`. Keep the current Django `SECRET_KEY` stable across upgrades. The console backends write development codes to the server terminal. The memory backends capture messages for automated tests.

## Gmail SMTP

To configure Gmail, first enable Google's two-step verification and obtain a Google app password for an eligible account. Enter that app password in the private SMTP password setting. Google account policy can restrict app passwords. [Google app-password documentation](https://support.google.com/mail/answer/185833)

```dotenv
PEPKORBANK_EMAIL_BACKEND=smtp
PEPKORBANK_SMTP_HOST=smtp.gmail.com
PEPKORBANK_SMTP_PORT=587
PEPKORBANK_SMTP_TLS=true
PEPKORBANK_SMTP_SSL=false
PEPKORBANK_SMTP_USER=
PEPKORBANK_SMTP_PASSWORD=
PEPKORBANK_FROM_EMAIL=
```

Use the sender identity the provider authorizes. Other SMTP providers use the same settings with their own hostname, port, credentials and sender. Set either STARTTLS or implicit TLS based on the provider's documentation.

## Twilio SMS

```dotenv
PEPKORBANK_SMS_BACKEND=twilio
PEPKORBANK_SMS_ACCOUNT_ID=
PEPKORBANK_SMS_AUTH_USER=
PEPKORBANK_SMS_AUTH_SECRET=
PEPKORBANK_SMS_SENDER=
```

Provide the Twilio Account SID, API key SID and secret, and a provider-approved sender in E.164 format. Use a controlled test destination. Trial accounts may restrict recipients and permitted countries. The application submits requests via Twilio's HTTPS Messages API. [Twilio Messaging API](https://www.twilio.com/docs/messaging/api/message-resource)

## Limits and verification

The application defaults to six-digit codes valid for 300 seconds, with at most five guesses per challenge and a 60-second resend cooldown. The example environment lists the IP, destination, account and daily SMS limits. Configure Twilio spending controls and allowed geographic destinations for any live deployment. A provider accepting a message does not establish that the intended recipient received it.

SMTP and external SMS delivery remain unverified until provider credentials are configured and an end-to-end delivery test succeeds. The automated tests use console, memory and mocked delivery. No external provider account setup or purchase is part of this upgrade.
