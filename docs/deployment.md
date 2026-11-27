# Deployment and Backup Guide

## Local assessment deployment

1. Create a virtual environment and install `requirements.txt`.
2. Set `SECRET_KEY`, `ENCRYPTION_KEY`, `DATABASE_URL` and `FLASK_ENV=production`.
3. Initialise a database through `scripts/seed.py`.
4. Run using a WSGI server rather than Flask's development server.
5. Place the application behind HTTPS and a reverse proxy.
6. Restrict access to the instance directory and database file.

## Key management

Generate `ENCRYPTION_KEY` independently. Do not use the example value or reuse a login password. Keep the key in the host secret manager or protected environment. Back it up in a separate secure location.

## Backup and restore

- Stop writes before copying SQLite to maintain consistency.
- Retain encrypted database copies and encryption key backups in separate locations.
- Test restoration on a non-production host.
- Retain audit logs according to a university-defined policy.

## Pre-release checks

- Replace demonstration accounts and credentials.
- Confirm secure cookies and HTTPS.
- Remove debug mode.
- Run all tests.
- Review server logs for exposed secrets.
- Apply operating-system and Python dependency updates.
