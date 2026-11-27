# UniCare Student Support Case Management

UniCare is a secure Flask and SQLite web application for the Leeds Trinity University Student Support Service. Students can submit support requests; staff manage assigned cases; administrators manage users and oversight.

## Features

- Password-hashed account authentication with secure session defaults
- Student self-registration with server-side validation
- Structured user profiles with separate first name and surname, optional phone number and study level
- Role-based access for student, staff and administrator users
- Landing page with separate Student, Staff and Admin sign-in portals
- Compact side-by-side desktop landing page that stacks responsively on small screens
- Leeds Trinity-inspired campus illustration, university colours and support-area icons
- Students choose a support category before completing the request form
- Staff can claim unassigned cases before editing them
- Role-scoped case search and category, status and date filters
- Students can edit or withdraw new, unassigned requests
- Separate case history, staff-note and assignment-history records
- Support-case create, view, update and archive workflows
- Staff-only internal notes
- Encrypted storage for case descriptions and internal notes
- Versioned SQLite schema upgrade with a timestamped backup of an existing database
- CSRF protection on state-changing requests
- Audit logging of security and case events
- User activation/deactivation by administrators
- Administrator control of existing user roles
- Administrator search and filters for cases and user accounts
- Responsive, accessible interface

## Technology

- Python 3.11+
- Flask, Flask-SQLAlchemy, Flask-Login and Flask-WTF
- SQLite for the assessment deployment
- Werkzeug password hashing (scrypt)
- Fernet-compatible application-layer encryption
- Pytest

## Setup

1. Open a terminal in this directory.
2. Create and activate a virtual environment:
   ```powershell
   py -m venv .venv
   .\.venv\Scripts\Activate.ps1
   ```
3. Install dependencies:
   ```powershell
   pip install -r requirements.txt
   ```
4. Configure `SECRET_KEY` and `ENCRYPTION_KEY` in your process manager or PowerShell session. PowerShell does not load `.env` automatically. Generate a session secret and an encryption key:
   ```powershell
   py -c "import secrets; print(secrets.token_urlsafe(32))"
   py -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
   ```
   Set the resulting values as `SECRET_KEY` and `ENCRYPTION_KEY` environment variables, and retain them securely for later runs. UniCare refuses to start if either value is missing. For an existing database, configure the same `ENCRYPTION_KEY` that was used to encrypt its case text; changing it requires a planned key migration.
5. Initialise demonstration accounts:
   ```powershell
   py scripts\seed.py
   ```
6. Start the application:
   ```powershell
   py run.py
   ```
7. Open `http://127.0.0.1:5000`.

On startup, an existing database is upgraded once. A timestamped copy is kept beside the SQLite database before legacy schema changes; keep this backup private because it contains application data. Existing encrypted case text requires the same `ENCRYPTION_KEY` that was used before the upgrade.

## Demonstration Accounts

Run `py scripts\seed.py` to create synthetic administrator, staff and student accounts. The script prompts for a unique password of at least 12 characters for each account it creates; passwords are not stored in the source code. Existing accounts are left unchanged. These accounts are for local demonstration only and must be replaced or disabled before deployment.

## Tests

```powershell
pytest -v --cov=app --cov-report=term-missing
```

## Security Configuration

- Never commit secrets or the SQLite database.
- Store `SECRET_KEY` and `ENCRYPTION_KEY` outside source control.
- Back up the encryption key separately; losing it makes encrypted fields unrecoverable.
- Deploy behind HTTPS. Set `FLASK_ENV=production` so secure session cookies are enabled.
- Change the default administrator password immediately.
- Restrict file-system and database permissions on the host.

## Project Documents

- [Requirements and traceability](docs/requirements.md)
- [Threat model and trust boundaries](docs/threat-model.md)
- [Design and architecture](docs/design.md)
- [Test plan and report](docs/testing.md)
- [Project plan and risk register](docs/project-plan.md)
- [Deployment guide](docs/deployment.md)
- [Evaluation and residual risks](docs/evaluation.md)
- [AI use statement](docs/ai-use.md)
