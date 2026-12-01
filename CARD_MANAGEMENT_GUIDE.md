# Card management guide

## Create and activate cards

Open **My Cards** as a verified customer with a transaction PIN. Select **Create virtual card** or **Request physical card**. Eligible sources are active own Cheque, Savings or Business accounts in ZAR. Goals and fixed deposits hold restricted balances.

A virtual debit card is ready immediately. A physical request follows **Requested → Processing → Dispatched → Delivered**. Staff with the card-view and simulated-delivery permissions advance one step in Django admin. Confirm delivery to enter **Pending activation**, then authorize activation with the transaction PIN. Delivered cards also support direct PIN-authorized activation. Physical delivery options are fictional labels.

The defaults are five virtual cards per customer, two physical cards per eligible account, and three years of validity through the final day of the expiry month. Configure `PEPKORBANK_CARD_MAX_VIRTUAL`, `PEPKORBANK_CARD_MAX_PHYSICAL` and `PEPKORBANK_CARD_VALIDITY_YEARS` in the local environment. Pending, frozen and suspended cards use a slot while unexpired.

## Secure a card

Use **Freeze** for an immediate card-only block. A transaction PIN is required to unfreeze. Staff suspension is a separate permission and its state cannot be undone by the customer unfreeze action. A PIN-authorized cancellation or replacement is permanent. Choose **Renew card** if it has expired. A replacement retains the linked account and name but adopts fresh limits and channel defaults. The previous card remains in history.

Card security offers a PIN-authorized reveal of the fictional `PB-DEMO-` identifier. The response is private and marked no-cache. The default views display a masked suffix. Physical cards have a separate four-digit PIN for ATM and point-of-sale purchases. Set, change or reset it with the six-digit transaction PIN. Five incorrect checks trigger a temporary 15-minute card lockout. Per-IP request limits also apply.

## Configure limits and controls

Fresh virtual cards allow online purchases. Fresh physical cards allow point-of-sale use after activation and PIN setup. Online, point of sale, ATM, contactless and international permissions are independent for supported channels. International payments start disabled. Use the card's **Payment controls** page to update each setting and its nickname.

Default limits are R1,500 per debit, R3,000 in daily purchases, R15,000 in monthly purchases and R1,500 in daily ATM withdrawals. A monthly international cap is optional. Purchases exclude ATM. The separate ATM window covers ATM only. The international cap covers all international captures. Daily and monthly windows start at midnight in Africa/Johannesburg. A zero cap disables the applicable spend. Limits use the original captured amount even when a later credit is issued.

## Process expiry

Run the existing interpreter from `backend`.

```powershell
& .\venv_new\Scripts\python.exe manage.py process_expired_cards
```

Run the command again to verify idempotence. Authorization rejects expired cards before the command runs. [Simulator guide](CARD_SIMULATOR_GUIDE.md)
