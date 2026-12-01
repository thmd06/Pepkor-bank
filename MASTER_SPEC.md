# PepkorBank — Master Development Specification

## Objective

Develop a secure, scalable, production-style simulated digital banking platform while learning professional software engineering.

## Phase 0 — Project audit

- Inspect project architecture.
- Review existing applications and database models.
- Review dependencies.
- Identify vulnerabilities.
- Establish automated testing baseline.
- Document request flows.

## Phase 1 — Security and financial safety

### Authentication and account security

- Secure password validation.
- Secure login redirects.
- Trusted client IP handling.
- Account-based lockout shared by verified email and phone sign-in.
- IP-based rate limiting.
- Password spraying protection.
- SMTP email and SMS contact verification with E.164 telephone normalization.
- Password recovery by verified email or phone.
- Keyed, expiring and single-use six-digit contact codes.
- Delivery, resend, verification and SMS spending limits.
- Optional email or SMS two-step sign-in for customers and mandatory two-step sign-in for staff.
- A gated transition for legacy authenticator accounts that proves the previous factor and the selected replacement contact.
- Device tracking.
- Active session management.
- Remote session termination.
- Transaction PIN management.
- Role-based access control.
- Security audit logging.
- Appropriate encryption of sensitive secrets.

### Financial safety

- Atomic financial transactions.
- Database row locking where supported.
- Transaction idempotency.
- Duplicate transaction prevention.
- Balance validation.
- Account ownership validation.
- Transaction authorization.
- Safe account number generation.
- Transaction rollback.
- Concurrent transaction testing.
- Financial audit trails.

## Phase 2 — Core banking functionality

- Beneficiary management.
- Scheduled payments.
- Recurring payments.
- Transaction search and filtering.
- Transaction categories.
- PDF bank statements.
- Payment receipts.
- Savings accounts.
- Savings goals.
- Fixed deposits.
- Interest calculations.
- Account management.

The banking services use the existing atomic ledger for scheduled executions, product funding, withdrawals and interest posting. Django management commands process due payments, daily savings accrual, and fixed-deposit maturity. Payment mandates and interest postings have independent idempotency constraints. Statement and receipt views require ownership.

## Phase 3 — Card management

- Virtual and simulated physical debit card issuance, delivery, activation, freeze, suspension, cancellation and renewal.
- Masked fictional identifiers, PIN-authorized reveal, and separate physical card PIN verification.
- Decimal spending limits and channel controls using South African daily and monthly windows.
- Owner-authorized fictional merchant payments with atomic immediate capture in the existing ledger.
- Permission-scoped staff refunds and full reversals through immutable compensating credits.
- Owner-scoped card history, account and PDF statements, dashboard summaries and read-only staff audits.
- Idempotent card expiry processing via a Django management command.

## Phase 4 — Loans and credit

- Loan applications.
- Loan approval workflows.
- Credit assessment simulation.
- Loan disbursement.
- Interest calculations.
- Repayment schedules.
- Loan repayments.
- Outstanding balance tracking.

## Phase 5 — Notifications

- In-app notifications.
- Email notifications.
- Transaction alerts.
- Security alerts.
- Notification preferences.
- Notification history.

## Phase 6 — Analytics

- Spending analysis.
- Income and expense tracking.
- Monthly financial summaries.
- Budget management.
- Financial dashboards.
- Account performance reports.

## Phase 7 — REST API

- Django REST Framework.
- Serializers.
- API authentication.
- API permissions.
- Pagination.
- Filtering.
- API versioning.
- API documentation.
- OpenAPI and Swagger.

## Phase 8 — Testing and quality assurance

- Unit testing.
- Integration testing.
- API testing.
- Security testing.
- Pytest.
- Selenium browser testing.
- Regression testing.
- Test coverage.
- Financial concurrency testing.

## Phase 9 — Database engineering

- PostgreSQL migration.
- SQL queries.
- Database indexes.
- Query optimization.
- Database transactions.
- Isolation levels.
- Database constraints.
- Backup and recovery.
- Connection pooling.

## Phase 10 — Redis

- Application caching.
- Distributed rate limiting.
- Temporary authentication data.
- Cache invalidation.
- Shared application state where appropriate.

## Phase 11 — Celery

- Background task processing.
- Task queues.
- Scheduled jobs.
- Email delivery.
- Recurring payments.
- Interest processing.
- Statement generation.
- Task retries and failure handling.

## Phase 12 — WebSockets

- Django Channels.
- ASGI.
- Real-time notifications.
- Live transaction updates.
- Secure WebSocket authentication.
- Redis channel layers.

## Phase 13 — Search

- PostgreSQL full-text search.
- Transaction search.
- Customer search with appropriate permissions.
- Elasticsearch or OpenSearch if justified by requirements.

## Phase 14 — Frontend engineering

- React.
- JavaScript or TypeScript.
- Reusable components.
- API integration.
- Responsive interfaces.
- State management.
- Secure frontend authentication.
- Accessibility.

## Phase 15 — Networking and Linux

- TCP/IP.
- DNS.
- HTTP and HTTPS.
- TLS certificates.
- Ports and sockets.
- Linux server administration.
- Firewalls.
- SSH.

## Phase 16 — Containerization

- Docker.
- Dockerfiles.
- Docker Compose.
- Container networking.
- Persistent volumes.
- Environment configuration.
- Development and production environments.

## Phase 17 — Production infrastructure

- Nginx.
- Gunicorn.
- ASGI application servers.
- Reverse proxies.
- HTTPS.
- Static and media file management.
- Secure deployment.

## Phase 18 — Scalability

- Load balancing.
- Multiple application instances.
- Horizontal scaling.
- Shared session storage.
- Database connection management.
- Locust load testing.
- Performance benchmarking.

## Phase 19 — CI/CD and DevOps

- GitHub Actions.
- Automated testing pipelines.
- Build automation.
- Deployment automation.
- Environment separation.
- Rollback strategies.

## Phase 20 — Monitoring and observability

- Structured application logging.
- Error tracking.
- Health checks.
- Prometheus.
- Grafana.
- Application performance monitoring.
- Alerting.

## Phase 21 — Cloud and distributed systems

- Cloud deployment.
- Distributed system architecture.
- Message queues.
- Event-driven architecture.
- Service communication.
- Eventual consistency.
- Fault tolerance.
- Database replication.
- Disaster recovery.
- Kubernetes and Terraform where justified.

## Phase 22 — Advanced engineering

- System design.
- Performance profiling.
- Design patterns.
- Domain-driven design.
- Modular monolith architecture.
- Microservices where justified.
- C++ financial computation components where measurable performance requirements justify them.

## Implementation principle

Do not introduce a technology simply because it appears in this roadmap.

Every integration must have a clear purpose, appropriate tests and an explanation of its architectural role.

Complete and verify each major phase before proceeding to the next.
