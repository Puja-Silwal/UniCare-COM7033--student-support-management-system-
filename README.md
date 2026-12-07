# UniCare Student Support Case Management

UniCare is a secure Flask and SQLite web application for the BIGIPU University Student Support Service. Students can submit support requests; staff manage assigned cases; administrators manage users and oversight.

## Features

- Password-hashed account authentication with secure session defaults
- Email-based password recovery using short-lived, single-use reset links
- Privacy-conscious email notifications for case submissions, assignments, status changes, messages and administrator reviews
- Optional authenticator-app MFA with single-use recovery codes; MFA can be required by server policy
- Fifteen-minute inactivity expiry and a 15-minute lockout after five failed sign-ins
- Student self-registration with server-side validation; staff and administrator applications remain inactive until an existing administrator approves them
- Structured user profiles with separate first name and surname, optional phone number and study level
- Role-based access for student, staff and administrator users
- Landing page with separate Student, Staff and Admin sign-in portals
- Compact side-by-side desktop landing page that stacks responsively on small screens
- BIGIPU University branding, campus illustration, university colours and support-area icons
- Accessible support FAQ, skip navigation, password visibility controls and live request-length guidance
- Students choose a support category before completing the request form
- Staff can claim unassigned cases before editing them
- Staff can submit a support request on behalf of an active student using the student's registered ID or email; the student remains the case owner and the staff actor is audited
- Staff can return owned cases to the team queue and request administrator review for escalations
- Students and assigned staff can exchange encrypted messages on open cases
- Staff and administrators can set case triage priority
- Students can record and later change consent to share relevant case details
- Users can change their password and download their own profile/case data
- Role, account-status and password changes revoke existing sessions
- Role-scoped case search and category, status and date filters
- Students can edit or withdraw new, unassigned requests
- Separate case history, staff-note and assignment-history records
- Support-case create, view, update and archive workflows
- Staff-only internal notes
- Encrypted storage for case descriptions and internal notes
- Versioned SQLite schema upgrade with a timestamped backup of an existing database
- CSRF protection on state-changing requests
- Audit logging of security and case events
- Case-view auditing and an append-only, SHA-256 hash-chained audit log
- User activation/deactivation by administrators
- Administrator approval and rejection of staff and administrator applications
- Administrator overview of system-wide case counts, pending staff/admin applications and escalated reviews
- Administrator portal guidance covering case oversight, staff access decisions, escalations, account governance and audit integrity
- Administrator case reports with date/category/status filters, workload summaries and metadata-only CSV exports
- Administrator profile editing, audited password-reset email requests, and department/category access management for staff
- Read-only administrator status checks for database connections, audit integrity, email readiness and security policy
- Active cases return to the queue when assigned staff are deactivated or lose the staff role; closed cases remain archived
- Administrator control of existing user roles
- Administrator search and filters for cases and user accounts
- Responsive, accessible interface

## Technology

- Python 3.11+
- Flask, Flask-SQLAlchemy, Flask-Login and Flask-WTF
- SQLite for the assessment deployment
- Werkzeug password hashing (scrypt)
- Fernet-compatible application-layer encryption
- Flask-Limiter for request throttling
- Gunicorn WSGI server for production startup
- Pytest and Playwright for development and browser-driven end-to-end tests

## User workflows

### Student

1. Register as a student and sign in through the Student portal.
2. Choose a support category and submit a validated request.
3. View only personal cases, messages and safe case history.
4. Edit or withdraw a new, unassigned request, update sharing consent, and exchange messages while the case is open.
5. Track status, assignment updates and notifications; manage password and optional MFA from Account settings.

### Staff

1. Apply for a Staff account; an administrator must approve it before sign-in.
2. Submit a request on behalf of an active student when needed, using a registered student ID or email and categories permitted by the staff member's department.
3. View assigned cases and eligible unassigned cases in the permitted support queue.
4. Claim a case before updating status or priority, add encrypted internal notes, message the student, or return the case to the queue.
5. Escalate a case for administrator review when required.

### Administrator

1. Sign in through the Admin portal using an approved administrator account.
2. Review pending applications, manage users and roles, and configure departments and category access.
3. Search and filter all cases, review assigned/unassigned queues, assign staff, resolve escalations, archive cases and access the dedicated archived-case view; review reports and metadata-only CSV exports.
4. Inspect system status and the paginated append-only audit log, including full-chain verification.

## Data design and security summary

The operational SQLite database stores users, departments, cases, messages,
case history, notes and assignments. A separate SQLite audit database stores
actor, action, target, timestamp, IP and hash-chain fields. The schema is
versioned and legacy upgrades create protected backups. Case descriptions,
messages, staff notes, escalation reasons and MFA secrets use application-layer
encryption; passwords and recovery codes are stored as one-way scrypt hashes.

Authentication uses role-matched login, account lockout, session-version
revocation, CSRF protection, inactivity expiry, request throttling and optional
or mandatory authenticator-app MFA. Server-side role and object-level checks
protect Student, Staff and Administrator workflows. Audit entries are
append-only, hash-chained and verified across the complete audit database.
Production configuration requires external secrets, persistent databases,
shared rate-limit storage, secure cookies, HTTPS reset URLs and security
headers. See [the requirements specification](docs/requirements.md),
[design and trust boundaries](docs/design.md), [the STRIDE threat model](docs/threat-model.md)
and [the deployment guide](docs/deployment.md) for the detailed evidence.

## Requirements, testing and evaluation

The business, functional, security and ethical requirements are mapped to
stakeholders and business needs in [docs/requirements.md](docs/requirements.md).
Test methodology, current results, STRIDE-to-test traceability and limitations
are recorded in [docs/testing.md](docs/testing.md). Security effectiveness,
usability, performance trade-offs and residual risks are discussed in
[docs/evaluation.md](docs/evaluation.md). The submission evidence index and
known evidence gaps are in [docs/evidence/README.md](docs/evidence/README.md).

## Setup

1. Open a terminal in this directory.
2. Create and activate a virtual environment:
   ```powershell
   py -m venv .venv
   .\.venv\Scripts\Activate.ps1
   ```
3. Install development and test dependencies:
   ```powershell
   pip install -r requirements-dev.txt
   ```
4. Configure `SECRET_KEY` and `ENCRYPTION_KEY` in your process manager or PowerShell session. PowerShell does not load `.env` automatically. The application database defaults to `sqlite:///unicare.db`, the separate audit database to `sqlite:///unicare-audit.db`, and local rate-limit storage to `memory://`; set `DATABASE_URL`, `AUDIT_DATABASE_URL`, and `RATELIMIT_STORAGE_URI` to override them. When using a non-default application database, also configure a separate `AUDIT_DATABASE_URL`; startup rejects a shared file. Generate a session secret and an encryption key:
   ```powershell
   py -c "import secrets; print(secrets.token_urlsafe(32))"
   py -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
   ```
   Set the resulting values as `SECRET_KEY` and `ENCRYPTION_KEY` environment variables, and retain them securely for later runs. UniCare refuses to start if either value is missing. For an existing database, configure the same `ENCRYPTION_KEY` that was used to encrypt its case text; changing it requires a planned key migration.
   Configure `MAIL_SERVER`, `MAIL_PORT`, `MAIL_USERNAME`, `MAIL_PASSWORD`, `MAIL_USE_TLS`, and `MAIL_DEFAULT_SENDER` to enable password reset emails and case-event notifications. Set `PASSWORD_RESET_BASE_URL` to the address users open (for example `http://127.0.0.1:5000` locally; use the public HTTPS URL in production). Keep email credentials in protected environment variables, never in source control. Until email delivery is configured, reset and case-notification emails cannot be sent.
   For Gmail, use `smtp.gmail.com`, port `587`, TLS, and a Google App Password (not your regular account password). Enable 2-Step Verification and create an App Password in your Google Account security settings. Enter the account and App Password through PowerShell's secure credential prompt:
   ```powershell
   $env:MAIL_SERVER = "smtp.gmail.com"
   $env:MAIL_PORT = "587"
   $env:MAIL_USE_TLS = "true"
   $credential = Get-Credential -UserName "your-account@gmail.com" -Message "Enter your Google App Password"
   $env:MAIL_USERNAME = $credential.UserName
   $env:MAIL_PASSWORD = $credential.GetNetworkCredential().Password
   $env:MAIL_DEFAULT_SENDER = $credential.UserName
   $env:PASSWORD_RESET_BASE_URL = "http://127.0.0.1:5000"
   ```
   Run `py run.py` in that same PowerShell window. These variables apply only to that window and are not saved to the repository. Never paste passwords into chat or commit them to the project.
   Set `MFA_REQUIRED=true` to require authenticator-app MFA for every account. With this enabled, users are directed to set up MFA in Account settings before using other features. Leave it unset or false for optional MFA.
5. Initialise demonstration accounts:
   ```powershell
   py scripts\seed.py
   ```
6. Start the application:
   ```powershell
   py run.py
   ```
7. Open `http://127.0.0.1:5000`.

On startup, an existing database is upgraded once. Before legacy audit records are moved to the separate audit database, a timestamped backup is kept beside the application database; the migration verifies the copied records before removing the old audit table. Keep this backup private because it contains application data. Existing encrypted case text requires the same `ENCRYPTION_KEY` that was used before the upgrade.

## Demonstration Accounts

Run `py scripts\seed.py` to create synthetic administrator, staff and student accounts. The script prompts for a unique password of at least 12 characters for each account it creates; passwords are not stored in the source code. Existing accounts are left unchanged. These accounts are for local demonstration only and must be replaced or disabled before deployment.

Administrator applicants can apply from the Admin sign-in page, but remain inactive until an existing administrator verifies and approves them. Provision the first administrator through a trusted setup process; public registration cannot bootstrap privileged access.

## Tests

```powershell
py -m playwright install chromium
pytest -v --cov=app --cov-report=term-missing
```

`requirements.txt` contains runtime packages only. Use `requirements-dev.txt`
for tests, coverage, Playwright and dependency auditing. Use
`requirements-prod.txt` with the WSGI server for a production installation.

## Dependency vulnerability checks

Install the pinned development and audit tools, then scan the installed
application and test dependencies:

```powershell
py -m pip install -r requirements-dev.txt
pip-audit --strict
```

GitHub Actions runs the same check for pushes, pull requests, and weekly on
Monday. A failed audit should be reviewed and resolved before release.

## Version control workflow

Use `main` as the release-ready branch and short-lived `feature/<topic>` branches for isolated work. Keep commits focused and descriptive, run the complete test suite before merging, and never commit secrets, local databases, or private workflow screenshots.

## Security Configuration

- Never commit secrets or the SQLite database.
- Store `SECRET_KEY` and `ENCRYPTION_KEY` outside source control.
- Back up the encryption key separately; losing it makes encrypted fields unrecoverable.
- Deploy behind HTTPS. Set `APP_ENV=production` so production startup checks and secure session cookies are enabled.
- Before go-live, set `MFA_REQUIRED=true`. Users enroll an authenticator app from Account settings; each account receives one-time recovery codes that must be stored securely. MFA secrets are encrypted with `ENCRYPTION_KEY`.
- The application locks an account for 15 minutes after five failed sign-in attempts; per-IP rate limits also apply.
- Rate limits use in-memory storage by default for local use. Configure a shared backend such as Redis with `RATELIMIT_STORAGE_URI` for multi-worker deployments.
- Audit entries are hash-chained and protected from update/delete by SQLite triggers. This detects many forms of alteration but does not protect against a privileged host administrator or a compromised application process.
- Change the default administrator password immediately.
- Restrict file-system permissions on the host for both database files and their backups.

## Project Documents

- [Requirements and traceability](docs/requirements.md)
- [Threat model and trust boundaries](docs/threat-model.md)
- [Design and architecture](docs/design.md)
- [Test plan and report](docs/testing.md)
- [Evidence and appendices index](docs/evidence/README.md)
- [Project plan and risk register](docs/project-plan.md)
- [Deployment guide](docs/deployment.md)
- [Evaluation and residual risks](docs/evaluation.md)
- [AI use statement](docs/ai-use.md)
- [COM7033 submission checklist](docs/submission-checklist.md)
