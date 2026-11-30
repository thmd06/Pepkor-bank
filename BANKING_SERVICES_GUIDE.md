# PepkorBank banking services

## Audited posting

Money movements use `transactions.services`. The customer entry points obtain a current PIN proof, reload the verified holder in the write transaction and lock affected accounts in primary-key order. The service validates money in cents, status, currency, ownership, available funds and applicable daily debit limits. A successful operation stores the authenticated actor, payload fingerprint, reference, and any related credit entry.

The same request key returns the original result when the submitted details match. Both ledger legs and balance changes commit together. Reporting reads these ledger rows, and category records annotate them separately.

## Payment mandates

Authorize an immediate payment or save a PIN-authorized mandate from **Beneficiaries** or **Payments**. The mandate stores the authorization, source account, beneficiary, approved amount and reference, interval, and any end limits. The worker executes the mandate using those approved terms.

Run the payment processor from `backend` in PowerShell.

```powershell
& .\venv_new\Scripts\python.exe manage.py process_due_payments --limit 100
```

The worker selects due pending mandates in execution-date order. Each invocation processes one occurrence per mandate. The occurrence has a uniqueness constraint on mandate and scheduled time, plus a deterministic ledger key. Processing records a completed or failed attempt. Failed one-time payments stay failed. Failed recurring mandates pause unless their limit was reached. Their execution cap counts both successful and failed attempts. Resuming requires a fresh PIN and skips elapsed slots. End dates are inclusive in South African local time. Monthly schedules retain their requested day and use the final day in shorter months.

An operator can run the command manually or schedule it with an operating-system task on the development host. A future Celery task can call the same bounded processor, reusing the same locking and idempotency rules.

## Savings and fixed deposits

Savings goals reserve funds in individual ledger accounts with zero available balance for general spending. A contribution subtracts funds from another owned account. Closing returns the goal balance and keeps its completed and released progress for reference.

Fixed deposits lock funds through their maturity date. Supported terms are 3, 6, 12, 24 and 36 months. The annual rate is stored with the deposit. At maturity the application posts interest to the dedicated account and transfers the full value to the eligible funding account. Both actions commit with the maturity record. The rates are simulated and the product terms prohibit early withdrawal.

## Interest conventions

All monetary quantities and rates use Decimal. Rates are annual percentages.

- Simple interest uses `principal × annual rate × actual days ÷ 36,500`. The fixed deposit uses this with the number of days from opening to maturity.
- The reusable compound formula uses `principal × ((1 + rate ÷ (100 × periods per year))^periods − 1)`. It expects a whole number of compounding periods.
- Savings uses each completed local day's ledger closing balance multiplied by the annual rate and divided by 36,500. The daily amount is stored to ten decimal places. The month-end total is rounded half up to cents for posting. Interest can earn future interest once its credit has posted to the account. Legacy dates with missing balance evidence have an unavailable balance and zero accrual.
- Fixed maturity and savings posting have independent unique calendar keys. The simulator posts a monthly savings credit once. A sub-cent period can record a zero posting without creating a ledger row.

```powershell
& .\venv_new\Scripts\python.exe manage.py process_interest
& .\venv_new\Scripts\python.exe manage.py process_matured_deposits
```

`process_interest` defaults to yesterday in South African time and accepts `--through YYYY-MM-DD` for a completed local day. It backfills up to 366 days per account per invocation. Maturity processes deposits due through today. These commands can run again safely, and a blocked payout stays open for retry.

## Closing accounts and reporting

Close requests require the customer's PIN, a zero balance, and completion or cancellation of active obligations. Restricted accounts close through their goal or maturity workflow. The account keeps its stable identifier and transaction history after closure.

Statements and outgoing payment receipts stream PDF directly to the authenticated account holder. Statements derive boundaries from stored completed snapshots and indicate when historical balances are unavailable. Account history and PDF dates use South African local time.
