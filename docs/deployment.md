# Deployment and Backup Guide

## Local assessment deployment

1. Create a virtual environment and install `requirements.txt`.
2. Set strong `SECRET_KEY` and `ENCRYPTION_KEY` values, plus `DATABASE_URL`, `AUDIT_DATABASE_URL`, `MFA_REQUIRED=true`, and `FLASK_ENV=production`. The app refuses to start without both keys. Existing databases must keep the encryption key they were created with unless a tested key migration is performed. Keep the operational and audit database URLs on separate, access-controlled files.
3. Initialise the assessment database through `scripts/seed.py`. For a live deployment, provision the first administrator through a trusted setup process; public administrator applications stay inactive until an existing administrator approves them.
4. Run using a WSGI server rather than Flask's development server.
5. Place the application behind HTTPS and a reverse proxy.
6. Restrict access to both database files, their containing directories, and migration backups.
7. Configure `RATELIMIT_STORAGE_URI` to a shared store such as Redis when using multiple WSGI workers. The default `memory://` backend is intended for local or single-process assessment use only.
8. Account lockout is applied after five failed sign-ins for 15 minutes. Review support and recovery procedures before deploying to shared networks.
9. Each user must enroll an authenticator app before accessing other features when `MFA_REQUIRED=true`. Recovery codes are displayed once; users should store them securely. The encryption key protects stored MFA secrets and must be included in protected backup and recovery procedures.
10. Configure `MAIL_SERVER`, `MAIL_PORT`, `MAIL_USERNAME`, `MAIL_PASSWORD`, `MAIL_USE_TLS=true`, and `MAIL_DEFAULT_SENDER` for password reset delivery and case-event notifications. Set `PASSWORD_RESET_BASE_URL` to the public HTTPS origin; it is used for links in both reset and notification emails. Reset links expire after 30 minutes and can be used once. Notification messages contain only the case number, event and authenticated case link. Keep SMTP credentials in the host's secret manager or protected environment, not in source control.

## Key management

Generate `ENCRYPTION_KEY` independently. Do not use the example value or reuse a login password. Keep the key in the host secret manager or protected environment. Back it up in a separate secure location.

## Backup and restore

- Stop the application before copying either SQLite file to maintain consistency.
- Back up the operational and audit databases, and retain encrypted database copies and encryption-key backups in separate locations.
- Test restoration on a non-production host.
- Retain the audit database according to a university-defined policy. Legacy audit migration creates a private backup before removing the old audit table.
- Existing audit rows are backed up before the first hash-chain migration. Keep this backup access-controlled alongside operational-database migration backups.
- Preserve the audit database as an append-only record store. Verify its hash chain through the administrator audit page and retain independent, access-controlled backups; SQLite triggers are not a security boundary against a privileged host operator.

## Pre-release checks

- Replace demonstration accounts and credentials.
- Confirm secure cookies and HTTPS.
- Remove debug mode.
- Run all tests.
- Review server logs for exposed secrets.
- Apply operating-system and Python dependency updates.
