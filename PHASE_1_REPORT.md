# PepkorBank Phase 1 report

## Verification and upgrade

The original consolidated Phase 1 baseline passed 71 automated tests. The authentication revision replaces routine authenticator sign-in with email or SMS contact verification and optional contact-based two-step sign-in. The development database had one legacy authenticator enrollment at the start of the upgrade. The migration preserves its encrypted credential and historical audit data until the account completes the controlled transition.

The authentication migration adds verified-phone and preferred-method fields, a conditional unique constraint for verified phone numbers, and the purpose-bound `ContactChallenge` table. Existing passwords, customer accounts, banking records and audit entries stay intact. The verified snapshot is `backend/db-backups/pepkorbank-pre-auth-revision-20261130-090716-647369.sqlite3`. The rehearsal and live migration each verified integrity, foreign keys, and preservation across 25 legacy tables.

The revised Phase 1 gate passed 70 automated tests, including the existing financial rollback, idempotency, role and concurrency regressions. Django system checks, migration drift and dependency checks passed. Console and in-memory messaging were tested. External SMTP and SMS delivery remain unverified pending provider configuration and a delivery test.

## Account security

- Registration collects name, email, phone and password. Django password validators apply during signup and recovery. Both contacts must be verified before banking. A short-lived password-bound server session tracks completion and allows corrections to unverified details.
- Email is syntax-checked and unique case-insensitively. Phone input uses `phonenumbers` and is verified in E.164 format. The database enforces ownership of each verified phone number.
- Six-digit codes use a server-keyed digest, a random nonce and a binding to the user, attempt context, contact and purpose. The application records at most five guesses per challenge, expires codes after five minutes by default, and enforces a 60-second or longer cooldown. Database counters cover IP, destination and account. SMS also has per-day provider, phone and account budgets.
- Sign-in accepts either verified contact as an identifier and applies the same account lockout to both aliases. The existing trusted-proxy, IP and network throttles, spray detection, redirect validation, CSRF protection, and security audit controls continue to cover the login flow.
- Customers can select email, SMS or off for routine sign-in. Staff always need a verified contact code. Pending sign-ins have no financial access. A completed sign-in rotates the browser session key.
- Password recovery can start with either verified contact, validates the new password, consumes the recovery code and revokes old browser sessions. The preferred sign-in verification method stays active.
- Security settings prove the password and an existing verified contact. Replacement requires a fresh code to the new contact before it becomes trusted. The application sends the change notice to the previous verified email and revokes other sessions.
- The transition requires a password and the previous authenticator proof before enrolment. An already issued, unused legacy recovery code can prove that previous factor during the transition only. The customer then chooses a reachable verified contact and proves it by entering its OTP before the application retires the legacy credential and unused codes. Existing authentication encryption is retained to support this bridge. Crypto dependencies can be retired once the bridge is no longer required.

## Financial safety

The existing transaction PIN remains an independent credential for money movements. Customers confirm PIN changes through Security, and the ledger verifies PINs against the current locked account holder. The financial service requires a verified email and phone. Ownership, active status, currency, finite decimal amounts, overdraft prevention and the South African daily debit limit are checked before posting. A database-constrained operation key prevents duplicate execution and captures linked transfer entries. Both balances and entries roll back on a failure. Admin access uses explicit roles for read-only financial audit and simulated loan disbursement.

SQLite serializes writers and uses `BEGIN IMMEDIATE` in development. Ordered row-lock calls support databases with row locking. SQLite ignores those calls, so its write transaction and bounded retry protect the local money movement path. The earlier Phase 1 file-backed concurrency checks passed for simultaneous retries, competing withdrawals and opposite transfers. [Django SQLite notes](https://docs.djangoproject.com/en/5.2/ref/databases/#sqlite-notes)

## Files and dependencies

Authentication changes live under `backend/users/` in the contact normalizer, OTP and delivery services, the server-side auth workflow, account and challenge models, forms, views, routes, middleware, administration and tests. The Django settings and sample environment configure local and external providers. The existing templates expose signup verification, recovery and security settings. Financial and staff authorization services enforce verified contacts with the new migration. `backend/update.txt` and `backend/requirements.txt` include the pinned phone-number library.

For configuration and manual flows, see [Email and SMS setup](EMAIL_SMS_SETUP.md) and [Authentication guide](AUTHENTICATION_GUIDE.md).

