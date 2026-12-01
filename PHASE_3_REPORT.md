# PepkorBank Phase 3 implementation report

Phase 3 adds virtual and physical debit cards, simulated delivery, activation, security controls, spending limits, merchant payment decisions, refunds, renewal, and card history to the existing Django cards application. Each card draws from its linked account. All money movements use the existing audited transaction service.

## Scope and baseline

- The Git worktree was clean at the start. The existing 102-test suite passed with the project interpreter.
- The pre-migration database passed SQLite integrity and foreign-key checks. It contained four inactive legacy debit cards, with valid account-owner relationships, zero existing card PIN hashes, and zero linked card ledger entries.
- The local SQLite backup is `backend/db-backups/pepkorbank-pre-phase3-20261201-081159-108575.sqlite3`. The environment file, working database, backup directory and virtual environment are Git-ignored. Existing credentials were left in place.

## What changed

| Area | Result |
| --- | --- |
| Virtual cards | Verified customers can PIN-authorize instant issuance, choose an eligible account and nickname, and manage each card independently. |
| Physical cards | Verified customers can request a simulated delivery zone, track its progress, acknowledge delivery and activate the card with their transaction PIN. Authorized staff advance one delivery stage per admin action. |
| Card security | Freeze stops new payments for one card. Unfreeze, cancellation, replacement, renewal, reveal, and settings changes require a transaction PIN. Physical point-of-sale and ATM captures also verify a separate physical card PIN. |
| Limits and controls | Per-payment, daily purchase, monthly purchase, daily ATM and optional monthly international limits use Decimal. All payment controls are checked in the service and enforced under the card lock. |
| Ledger and refunds | Approved authorizations capture immediately into the ledger. Declines retain an internal reason without a ledger debit. Staff can issue partial or full refunds, with full reversal available before any refund. Credits retain the captured payment and its original account link. |
| History and dashboard | My Cards, card history and details are ownership-scoped. History supports all requested filters and stable pagination. Captures and refunds appear in account history and PDF statements. The dashboard shows active cards, gross monthly purchase spending, recent outcomes and frozen or expired warnings. |
| Staff and audit | Card metadata, lifecycle records, authorizations, declines and refunds are available through read-only Django admin screens with model-view permissions. Delivery, suspension and refund actions each require an explicit permission. Events carry the recorded actor, time and safe state metadata. |
| Expiry | The authorization service checks expiry independently. `process_expired_cards` records expired states and can run repeatedly. Renewal creates a new linked card. |

## Request and financial flows

A customer submits an authenticated, CSRF-protected form to create or manage a card. The service checks ownership, current contact verification and the transaction PIN where required. Issuance requests and replacements have database-constrained request keys. The original card record and ledger references are retained when a card is replaced.

A simulated purchase verifies the configured simulator gate and transaction PIN, then locks the current actor, card and funding account. The authorization service checks the card state and expiry, account eligibility, amount, currency, channel and international restrictions, physical PIN where required, limits, and remaining funds. A successful decision and the audited debit commit in one database transaction. Refunds take the same card-to-account lock order and compare the sum of earlier credits against the captured amount before writing a compensating credit.

The simulator uses a server-side catalogue of fictional merchants. A card-scoped request key and merchant-scoped reference prevent repeated submissions from posting twice. The service returns the original committed decision when a replay matches the original details. A disagreement with earlier terms is rejected.

## Migrations and data preservation

| Migration | Change |
| --- | --- |
| `transactions.0005_alter_transaction_transaction_type` | Adds card debit and refund ledger types. Existing type values remain valid. |
| `cards.0002_cardevent_cardpayment_cardrefund_alter_card_options_and_more` | Adds lifecycle, payment and refund tables, card form factor and controls, quotas-related metadata, indexes, constraints and custom staff permissions. It assigns each existing card a distinct fictional UUID before making the field unique and required. |

The migrations were rehearsed on a separate private copy and applied to the development database. Both copies passed integrity and foreign-key checks. The comparison verified prior values and row counts across all 35 pre-Phase-3 tables and four distinct backfilled identifiers. Legacy inactive cards are classified as pre-issued physical debit cards pending activation. Their old fields and usual masked suffixes were preserved.

## Verification

| Check | Result |
| --- | --- |
| Preliminary suite | 102 passed |
| Final consolidated suite | 134 passed |
| Card suite | 32 passed |
| Separate file-backed SQLite concurrency suite | Nine passed, including five card races |
| Django system, migration drift and unapplied migration checks | Passed |
| Dependency consistency and Git whitespace checks | Passed |

The card races cover competing debits against one balance, daily-limit enforcement, replay of one purchase, freezing during capture, and concurrent partial refunds. The suite uses synthetic actors and merchants and existing development or test delivery backends. The browser flows were exercised through Django's test client. Interactive device and external payment network tests are outside the local verification.

## Files

- Created `backend/cards/{authorization,checks,reporting,security}.py`, `backend/cards/management/commands/process_expired_cards.py` and its package files, and the two migrations listed above.
- Updated `backend/cards/{admin,apps,forms,models,services,tests,urls,views}.py`, `backend/accounts/{products,services}.py`, `backend/transactions/{models,services}.py`, `backend/dashboard/views.py` and `backend/core/settings.py`.
- Created or updated `backend/templates/cards/{art,card_detail,card_list,dashboard,form,history,reveal,tracking,transaction}.html`, `backend/templates/admin/cards/cardpayment/change_form.html`, `backend/templates/dashboard/dashboard.html` and `backend/templates/base.html`. The PIN screen uses the shared form and the former dedicated template was retired.
- Updated `backend/.env.example`, `backend/update.txt`, `MASTER_SPEC.md` and `MANUAL_TESTING_GUIDE.md`. Added this report, `CARD_MANAGEMENT_GUIDE.md` and `CARD_SIMULATOR_GUIDE.md`.
- Phase 3 uses the existing Python dependencies. `requirements.txt` remains the full environment lock.

## Start and test

From the project root in PowerShell, use a process-local simulator setting and console OTP delivery for synthetic accounts.

```powershell
Set-Location backend
$env:PEPKORBANK_DEBUG = 'true'
$env:PEPKORBANK_CARD_SIMULATOR = 'true'
$env:PEPKORBANK_EMAIL_BACKEND = 'console'
$env:PEPKORBANK_SMS_BACKEND = 'console'
& .\venv_new\Scripts\python.exe manage.py runserver 127.0.0.1:8000
```

Open `http://127.0.0.1:8000/`, sign in with a verified synthetic customer and configure the transaction PIN in Security. Use My Cards to create a virtual card, test capture and freeze, request a physical card, then follow the staff delivery and refund walkthrough. Run the expiry command from a separate PowerShell session in `backend`. [Manual testing guide](MANUAL_TESTING_GUIDE.md)

## Decisions and operating limits

- Capture is immediate. An authorization hold, offline capture window and card-network settlement are outside this simulator. Refunds use separate compensating credits and continue to count gross captures toward their original limit windows.
- The customer simulator supports ZAR. An international flag demonstrates controls without currency conversion. Published pages and staff review use fictional or masked identifiers. The full demonstration identifier is displayed only in a fresh PIN-authorized response.
- Newly opened accounts use explicit card provisioning. Pending, active, frozen and suspended unexpired cards count toward the quota. Replacement preserves the eligible account, nickname and simulated delivery selection. It uses fresh controls and limits.
- Refunds require the original account to remain eligible for ledger credits. If it is closed or inactive, the simulator rejects the credit and leaves the payment and refund history intact.
- SQLite serializes writers. The tests covered file-backed local behavior. The code uses explicit row-lock ordering for supported database engines, which need their own verification. Expiry recording is manual until a later scheduler phase.

## Recommendations for Phase 4

Keep loan approvals separate from ledger posting with explicit staff permissions and auditable request keys. Verify amortization, rounding and duplicate-disbursement behavior using Decimal and concurrent tests. Use synthetic inputs for credit assessment. Preserve existing loan applications and repayment history during schema rehearsal.
