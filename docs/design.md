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

- Student: create/view only their own cases
- Staff: view assigned or unassigned cases, claim an unassigned case, and update cases assigned to them
- Administrator: user management and role changes, assignment and case oversight; self-role changes are denied

Staff-only notes are hidden from students by template and route logic. Server-side role checks remain the primary control.

## Secure design decisions

- Passwords use Werkzeug scrypt hashes.
- CSRF tokens protect POST actions.
- Case text and staff notes use encrypted SQLAlchemy fields.
- The session lifetime is 30 minutes.
- SQLite foreign keys and unique constraints protect core data relationships.
- Audit entries support accountability but do not store passwords or free-text secrets.
- Errors use generic authentication responses to avoid account enumeration.

## Limitations

- No production identity provider or MFA
- No in-app rate limiting
- No database backup automation
- No encrypted transport locally unless HTTPS is placed in front of the process
