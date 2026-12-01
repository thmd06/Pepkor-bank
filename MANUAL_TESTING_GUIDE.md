# PepkorBank manual testing

Use synthetic customer details. Start the development server from the project root in PowerShell.

```powershell
Set-Location backend
$env:PEPKORBANK_DEBUG = 'true'
& .\venv_new\Scripts\python.exe manage.py runserver 127.0.0.1:8000
```

## Authentication

1. Register at `http://127.0.0.1:8000/` with a test email, a South African mobile number and a strong password. At the verification screen correct one unverified contact, send both codes, and read them in the server terminal with the console backends selected. Verify one contact and check the dashboard is still protected. Verify the second.
2. Sign out and use either identifier. In **Security**, enable SMS or email sign-in verification. Enter your current password and the code to your existing contact. Confirm your next login requires only the selected method, and that the dashboard stays protected before you confirm it.
3. Change a contact in Security and confirm both the code to the existing verified contact and the code to the replacement. In a second browser profile, sign in and then terminate that session from the first profile. Reuse a code and check it fails.
4. Reset your password through the other verified contact, then confirm previous sessions have expired and the selected sign-in method still applies. For a migrated authenticator account, confirm the previous authenticator, choose a reachable contact, and confirm its code before old credentials are retired.
5. For a provider delivery check after private configuration, use a mailbox and phone you control. Confirm the message actually arrived before treating the corresponding provider as verified. [Email and SMS setup](EMAIL_SMS_SETUP.md)

## Banking

1. Set a transaction PIN in **Security**. Make a simulated deposit and create a second verified customer in a separate browser profile. Save that customer's account as a favourite beneficiary and make a small payment. Verify that balances and opposing ledger entries reflect the same amount.
2. Schedule a small payment for a few minutes ahead. When due, use a second PowerShell terminal in `backend` to run `manage.py process_due_payments` with the project interpreter. Run it again and check that only one execution appears. Repeat with a recurring payment and test pause, resume and cancellation.
3. Search **History** by beneficiary and reference. Try the type, amount and date filters. Categorize one entry with a standard category and another with a custom category. Download a statement for the current month and a receipt for the outgoing payment. Attempt to open the receipt URL as the second customer and confirm access is denied.
4. Open a savings account and transfer funds both ways. Create two goals and contribute to one. Check only the selected goal progresses and that closing it releases the money to your chosen account.
5. Open a fixed deposit from a funded account and confirm its details and history. Attempt to withdraw from it through a standard transfer form. Use the automated maturity tests to exercise maturity without changing the system clock or altering development records.
6. Attempt to close an account with funds or a pending payment. Clear the obligation and check that a zero-balance account can close while its history stays accessible.

The command and service examples are in the [Banking services guide](BANKING_SERVICES_GUIDE.md).

## Cards

1. Set `PEPKORBANK_CARD_SIMULATOR=true` in the local PowerShell process before starting Django. Use a verified synthetic customer with a transaction PIN and an eligible funded account.
2. Open **My Cards** and create a virtual card. Confirm the masked card is active, then reveal the demo identifier from **Card security** using the transaction PIN. Return to the card and confirm the masked view is restored.
3. Simulate an online R25 purchase with a fictional merchant. Match the ledger reference to account history and download a statement. Repeat with international payments disabled and confirm the decline leaves the balance unchanged.
4. Freeze the card, try a new simulated payment and check that only the card is blocked. Unfreeze it with the transaction PIN. Test a low daily cap and verify the remaining amount and progress on the card details page.
5. Request a physical card. Advance delivery through each simulated step using authorized Django admin access. Confirm delivery, activate it, set a physical card PIN and try point-of-sale or ATM payments after enabling the relevant control.
6. As authorized staff, issue a partial refund and then refund the remaining captured amount. Confirm all entries retain unique ledger references and the original transaction stays in history. Try one extra refund and confirm it is rejected.
7. Replace or cancel a test card and check that it can no longer authorize purchases. To record expired cards, use `& .\venv_new\Scripts\python.exe manage.py process_expired_cards` from `backend`. Run the command twice to confirm it can be repeated safely.

See the [Card management guide](CARD_MANAGEMENT_GUIDE.md) and [Card simulator guide](CARD_SIMULATOR_GUIDE.md) for configuration, exact permissions and sample balances.
