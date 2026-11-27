# STRIDE Threat Model

## Scope and trust boundaries

TB-1 — **Browser / external user:** untrusted input and potentially malicious client.

TB-2 — **Flask application:** trusted after authentication, but subject to server-side authorisation.

TB-3 — **Database:** persistent data boundary containing restricted and confidential records.

TB-4 — **Administrator boundary:** high-impact account and audit functions.

## Data flows

1. Browser submits credentials or case data over TLS to Flask.
2. Flask validates input and authorises the current role.
3. SQLAlchemy reads or writes SQLite.
4. Sensitive text is application-layer encrypted before storage.
5. Administrative and case actions write audit records.

## STRIDE analysis

| Threat | Scenario | Mitigation | Residual risk |
|---|---|---|---|
| Spoofing | Attacker uses stolen credentials | scrypt password hashes, account disablement, session expiry | Weak or leaked passwords remain possible |
| Tampering | Client alters status, ownership or another user's case | Server-side allowlists, role checks, CSRF tokens, atomic case claiming, and student edits/withdrawals restricted to new unassigned cases | A compromised staff/admin account |
| Repudiation | User denies submitting or changing a record | Audit actor, action, target, IP and timestamp | Audit log local to the server |
| Information disclosure | Students, staff or databases read protected records | Least-privilege views, encrypted restricted text, cookie hardening | Browser/host compromise and key compromise |
| Denial of service | Excessive login or oversized request | Field limits, short sessions and host controls | No rate limiting or request throttle |
| Elevation of privilege | User edits hidden role or staff fields | Role decorators and server-side role allowlists | Initial/admin account configuration risk |

## Security requirements derived

- Authentication and password storage: SR-1
- CSRF and input validation: SR-2, SR-7
- Role-based access and object-level authorisation: SR-3, SR-4
- Staff claim an unassigned case before editing; staff cannot set another assignee through a forged form field.
- Encryption: SR-5
- Session controls: SR-6
- Auditability: SR-8
- Data minimisation: SR-9
- Account lifecycle: SR-10
