# PepkorBank Phase 2 report

The consolidated upgrade covers the Phase 1 contact-based sign-in revision and all twelve Phase 2 banking features. The revised Phase 1 gate passed locally before Phase 2 started. PepkorBank remains a simulation.

## Delivered features

| Area | Implementation |
| --- | --- |
| Beneficiaries | Customers save, search, edit, favourite and remove their own saved beneficiaries. Active destination accounts are validated and duplicates are rejected. Direct payments use their transaction PIN. |
| Scheduled payments | Customers authorize future one-time payments and view, cancel or inspect them. The payment processor records execution time, outcome and failure reason. |
| Recurring payments | Daily, weekly, monthly and custom day intervals support an end date and execution cap. Customers can pause, resume, edit and cancel their mandates. Material changes and resuming require transaction PIN authorization. |
| Transaction history | Customers can filter by reference, saved beneficiary, date, amount, type, account and status. Stable sorting, 20-entry pagination and credit/debit indicators use an account-and-date index. |
| Transaction categories | Eleven standard categories and customer-created categories live in separate annotation records. Financial transaction rows remain immutable through customer and admin routes. |
| PDF statements | An account holder downloads a monthly or custom-period PDF with dates, references, debit, credit, running and boundary balances. Unavailable legacy opening balances are labelled explicitly. |
| Payment receipts | Successful outgoing payments and transfers have an owner-only PDF with reference, time, sender, recipient, amount and status. Account numbers are masked. |
| Savings accounts | Customers can open and name savings accounts, transfer funds both ways, view balances and history, and see the simulated rate and posted interest. |
| Savings goals | Each goal owns a restricted ledger account. Customers can contribute, track, edit and close goals and filter completed goals. Closure releases funds to a selected account owned by the customer. |
| Fixed deposits | A PIN-authorized opening funds a restricted account for a supported term. The rate is captured at opening. Maturity posts interest and returns the principal and interest to the funding account atomically. |
| Interest processing | Reusable Decimal functions cover simple interest, compounding and daily accrual. Daily records and monthly interest postings have unique keys. Commands process interest and maturity. |
| Account management | Customers view, open, rename and close supported accounts. Zero balance, active payment, deposit, loan and unpaid savings interest checks guard closure, with historical ledger access retained. |

## Architecture and security

The Django modular monolith uses `banking` for beneficiaries, mandates and processing, `accounts` for product lifecycles, and `transactions` for ledger posting, reporting, categories and PDFs. The existing dashboard now shows balances, upcoming payment instructions, recent activity and goal progress. The server-rendered templates share the existing styling.

A future payment stores an authorized mandate and uses a stable key per occurrence. The worker locks the owner and mandate, checks the source and destination, and posts all money movement through the Phase 1 ledger. A competing worker finds the advanced mandate or completed status. When writing the execution fails, the balances and ledger entries roll back together. A customer PIN is verified when an instruction is authorized and may be requested again when changed or resumed.

Goal and fixed balances use dedicated, restricted account types. The audited ledger permits product-specific transfers between those accounts and the same owner's eligible accounts. The generic deposit, withdrawal, transfer and beneficiary flows reject restricted accounts. Loan disbursement still uses its separate staff permission and audited service.

## Packages and migrations

Added `phonenumbers==9.0.44` for the Phase 1 revision and `reportlab==5.1.2` plus `charset-normalizer==3.5.3` for PDFs and its dependency. The full environment is in `backend/requirements.txt`, and the upgrade additions are in `backend/update.txt`.

| Migration | Change |
| --- | --- |
| `users/0004_contactchallenge_user_phone_verified_at_and_more.py` | Contact OTP model, verified phone and preferred second-step method, and unique verified numbers |
| `accounts/0003_bankaccount_display_name_bankaccount_opening_key_and_more.py` | Account names and opening keys, restricted goal accounts, goals, fixed deposits, accruals and interest postings |
| `banking/0002_beneficiary_paymentmandate_paymentexecution_and_more.py` | Saved beneficiaries, payment mandates, unique execution slots and a due-payment index |
| `transactions/0004_category_transactionlabel_and_more.py` | User categories, ledger annotations, interest entries and the account history index |

The pre-Phase-2 SQLite snapshot is `backend/db-backups/pepkorbank-pre-phase2-20261130-102908-280222.sqlite3`. The Phase 2 migrations were applied to a separate backup copy and then to the development database. Integrity, foreign keys and existing rows across all 26 pre-Phase-2 tables were verified against the backup.

## Verification

| Check | Result |
| --- | --- |
| Original Phase 1 baseline | 71 tests passed |
| Revised Phase 1 gate | 70 tests passed before Phase 2 work |
| Final consolidated test suite | 102 tests passed |
| File-backed SQLite concurrency | Four tests passed, including two workers competing for one payment occurrence |
| Django system and migration checks | Passed |
| Dependency consistency and Git whitespace checks | Passed |

The tests include contact OTP delivery, expiry, replay, channel choice, legacy migration and staff authentication, beneficiary ownership, payment mandates, duplicate execution, failed-payment rollback, statement and receipt ownership, category isolation, goal balance conservation, fixed maturity, interest rounding, duplicate posting and closure guards. The application exercised console and in-memory OTP providers and a mocked Twilio HTTPS request. Actual SMTP and SMS delivery remain unverified pending provider credentials and delivery testing.

## Project files

- `backend/users/` contains contact normalization, provider delivery, OTPs, account and session workflows, the legacy bridge, security settings and regression tests.
- `backend/banking/{models,services,forms,views,urls,tests}.py` contains beneficiaries and mandates. Its management command processes due payments.
- `backend/accounts/{models,services,products,interest,forms,views,urls,tests}.py` contains accounts and savings products. Its management commands process interest and maturity.
- `backend/transactions/{models,services,history,documents,forms,views,urls,test_reporting}.py` contains ledger integration, reporting and PDF generation. Existing ledger tests were retained with revised contact-verification fixtures.
- Shared forms, settings, routes, environment configuration, requirements, dashboard and templates were updated under `backend/`. The Phase 1 report and architecture guides describe the verification and onboarding changes.

## Operating limits

SQLite serializes writers across the database. The local tests verify atomicity and SQLite contention behavior. Row-level locking on other engines and sustained production load require independent verification. Payment execution, daily accrual and fixed maturity depend on the Django management commands being run by the operator. Historical balance and interest reporting use ledger evidence available at the relevant cutoff. External provider credentials and operational delivery tests remain outstanding.

See [Banking services guide](BANKING_SERVICES_GUIDE.md), [Manual testing](MANUAL_TESTING_GUIDE.md), [Authentication guide](AUTHENTICATION_GUIDE.md), and [Email and SMS setup](EMAIL_SMS_SETUP.md).
