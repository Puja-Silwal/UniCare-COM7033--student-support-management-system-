# System Design

## Architecture

The application uses a modular Flask Blueprint structure:

- `main`: entry routing
- `auth`: login and logout
- `cases`: student and staff case workflows
- `admin`: user lifecycle and audit view
- `models`: SQLAlchemy entities
- `audit`: shared audit logging
- `crypto`: application-layer field encryption

SQLite is appropriate for this prototype because it is serverless, portable and suitable for the limited assessment workload. It is not a substitute for external database hardening in a production multi-instance deployment.

## Core entities

- User: credentials, role, profile and active status
- SupportCase: student, category, description, status, assignment and staff notes
- AuditLog: actor, action, target, details, IP address and timestamp

## Access model

- Student: create and view only their own cases; edit or withdraw a request only while it is new and unassigned
- Staff: search/filter assigned or unassigned active cases, claim an unassigned case, and update cases assigned to them
- Administrator: search/filter all cases and users, manage roles, assignments and case oversight; self-role changes are denied
- Public navigation: role-specific sign-in portals improve clarity, while the submitted portal selection is checked against the stored account role and does not grant privileges

Staff-only notes are hidden from students by template and route logic. Case history reuses audit records and presents a restricted, non-sensitive summary to students. Withdrawals preserve the case and audit record rather than deleting data. Server-side role checks remain the primary control.

## Secure design decisions

- Passwords use Werkzeug scrypt hashes.
- CSRF tokens protect POST actions.
- Case text and staff notes use encrypted SQLAlchemy fields.
- Searches intentionally exclude encrypted request descriptions and internal notes; they use case IDs, categories, student profile fields, statuses and dates instead.
- The session lifetime is 30 minutes.
- SQLite foreign keys and unique constraints protect core data relationships.
- Audit entries support accountability but do not store passwords or free-text secrets.
- Errors use generic authentication responses to avoid account enumeration.

## Limitations

- No production identity provider or MFA
- No in-app rate limiting
- No database backup automation
- No encrypted transport locally unless HTTPS is placed in front of the process
