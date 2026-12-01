# Card simulator guide

## Enable the local simulator

From the project root in PowerShell, run the local Django application.

```powershell
Set-Location backend
$env:PEPKORBANK_DEBUG = 'true'
$env:PEPKORBANK_CARD_SIMULATOR = 'true'
$env:PEPKORBANK_EMAIL_BACKEND = 'console'
$env:PEPKORBANK_SMS_BACKEND = 'console'
& .\venv_new\Scripts\python.exe manage.py runserver 127.0.0.1:8000
```

Use synthetic customers and balances. A signed-in verified customer can simulate a purchase on their own card with its associated transaction PIN. Select a fictional merchant, amount, currency and channel. Select **Demo PepkorBank ATM** for an ATM scenario. ATM and physical point-of-sale transactions also require the separate physical PIN. The international switch exercises eligibility without foreign exchange. USD and EUR selections exercise a currency decline.

The simulator generates a merchant transaction reference and request key for the form. The server records the decision time. Replaying that exact form preserves both references and returns the original outcome. Opening a fresh form creates a separate purchase intent.

## Review a capture or decline

Fund an eligible account with a simulated R100 deposit. Create a virtual card and use **Simulate payment** for an online R25 purchase. Check that the payment is captured, its ledger reference in card history matches the account entry, and the balance is R75. Try an international purchase while that control is off and confirm the balance stays R75. The dashboard shows gross purchases. Use account **History** and **Download statement** to see recorded financial entries.

Freeze the same card. Open its previously used simulator URL and submit a new request. The authorization service declines it. Confirm the account and any other card remain available. A repeated submit of the original successful form still returns the already captured reference.

## Advance delivery and refund in admin

Use a verified staff test account with the relevant grants. In Django admin, a superuser can assign these via **Authentication and Authorization → Groups** and then add the staff user to the group.

| Task | Permissions |
| --- | --- |
| See card metadata | `cards.view_card` |
| Advance physical delivery | `cards.view_card`, `cards.advance_delivery` |
| Suspend a customer card | `cards.view_card`, `cards.freeze_customer_card` |
| Review lifecycle or refunds | `cards.view_cardevent` or `cards.view_cardrefund` |
| Review card authorizations | `cards.view_cardpayment` |
| Post a refund | `cards.view_cardpayment`, `cards.refund_card_payment` |

For simulated delivery, select the requested card in **Cards → Cards**, choose **Advance simulated delivery by one step**, then use **Go**. Repeat for processing, dispatch and delivery. As the customer, acknowledge and activate it before paying.

For a refund, open **Cards → Card payments**, select the captured payment, then choose **Refund simulated payment**. Refund R10 against the R25 purchase and verify the linked balance becomes R85. Refund R15 and confirm the balance returns to R100. Try another refund and confirm it is refused. A full reversal credits the whole original amount in one operation and is available before partial refunds.

Each credit has a separate ledger reference and is listed under the original card transaction. The limits continue to count the captured R25. All records represent PepkorBank Simulation.
