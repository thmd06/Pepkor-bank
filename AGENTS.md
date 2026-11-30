# PepkorBank — Development Instructions

## Project overview

PepkorBank is a simulated digital banking platform built for educational purposes and software engineering portfolio development.

The project owner is learning full-stack development, cybersecurity, database engineering, networking, distributed systems, software architecture and DevOps through this project.

## Development environment

- Windows
- VS Code
- Git Bash
- Python 3.12.10
- Django 5.2.14
- Django REST Framework
- SQLite (development)
- Git and GitHub
- Virtual environment: backend/venv_new

Phases 1 and 2 are the current working scope. The authentication and banking guides document the approved contact-based sign-in migration, simulated savings products and payment commands.

## Mandatory development rules

1. Inspect existing source code before making changes.
2. Treat the existing source code as the source of truth.
3. Preserve existing working functionality.
4. Do not rewrite the entire project unnecessarily.
5. Maintain clear separation between models, views, forms, services, serializers and templates.
6. Keep business logic in service modules rather than views where appropriate.
7. Avoid unnecessary dependencies and architectural complexity.
8. Never hardcode passwords, API keys or encryption secrets.
9. Never expose or commit environment variables or sensitive customer information.
10. Never delete or reset the existing database without explicit permission.
11. Create database migrations for all schema changes.
12. Write automated tests for every significant feature.
13. Do not remove failing tests merely to make the test suite pass.
14. Maintain backward compatibility where reasonably possible.
15. Explain important implementation decisions.
16. Do not claim that a feature works unless it has been tested.
17. Do not push changes to GitHub without permission.
18. Do not implement future phases without approval.
19. Route customer, scheduled and product money movements through the audited transaction service.
20. Rehearse schema migrations against a verified SQLite backup copy before touching the development database.
21. Use synthetic contacts and console, in-memory or mocked providers in automated tests. External delivery needs an explicit end-to-end check and private configuration.

## Development workflow

Before implementing a phase:

- Inspect the relevant source files.
- Run the existing automated tests.
- Identify existing functionality and missing requirements.
- Identify security vulnerabilities.
- Prepare an implementation plan.
- Identify files to modify or create.
- Identify dependencies and database migrations.
- Identify potential compatibility problems.

During implementation:

- Make logically organized changes.
- Preserve application boundaries.
- Use secure coding practices.
- Create reusable components.
- Update automated tests.
- Resolve errors as they occur.

After implementation:

Run:

```bash
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py migrate --check
python manage.py test
python -m pip check
```

Fix all implementation-related failures before declaring the phase complete.

## Educational requirements

The project owner wants to understand the system, not merely receive generated code.

After each phase, explain:

- What was implemented.
- Why it was implemented.
- Which files were modified.
- How requests flow through the system.
- How components communicate.
- How database records are affected.
- What security risks were addressed.
- What limitations remain.

Use clear technical explanations with practical examples.

## Dependency management

Maintain requirements.txt for the complete project environment.

When introducing new Python dependencies, also create update.txt containing the additional packages required for the current phase.

## Financial safety

All financial operations must use appropriate decimal arithmetic, authorization checks, database transactions, concurrency protection and duplicate transaction prevention.

PepkorBank is a simulation. Do not represent it as a licensed bank or integrate real financial services without explicit authorization.
