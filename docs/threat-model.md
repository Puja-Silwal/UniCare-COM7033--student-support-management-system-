# STRIDE Threat Model

## Scope and trust boundaries

TB-1 — **Browser / external user:** untrusted input and potentially malicious client.

TB-2 — **Flask application:** trusted after authentication, but subject to server-side authorisation.

TB-3 — **Operational database:** account and case records, including encrypted descriptions and staff notes.

TB-4 — **Audit database:** separate persistence for actor IDs, actions, targets, timestamps and available client IPs. The same application process can access both stores; separate files do not provide isolation from a compromised host or process.

TB-5 — **Administrator boundary:** high-impact account and audit functions.

## Data flows

1. Browser submits credentials or case data over TLS to Flask.
2. Flask validates input and authorises the current role.
3. SQLAlchemy reads or writes SQLite.
4. Sensitive text is application-layer encrypted before storage.
5. Administrative and case actions write audit records to the separate audit database.

## STRIDE analysis

| Threat | Scenario | Mitigation | Residual risk |
|---|---|---|---|
| Spoofing | Attacker uses stolen credentials | scrypt password hashes, optional authenticator-app MFA with one-time recovery codes, five-failure/15-minute account lockout, per-IP throttling, account disablement and 15-minute inactivity session expiry; deployments can require MFA with `MFA_REQUIRED=true` | Stolen devices, compromised recovery codes, weak or leaked passwords, and the need for operational enrollment/recovery support |
| Tampering | Client alters status, ownership or another user's case | Server-side allowlists, role checks, CSRF tokens, atomic case claiming, and student edits/withdrawals restricted to new unassigned cases | A compromised staff/admin account |
| Repudiation | User denies viewing, submitting or changing a record | Case-view and change events, actor, action, target, IP and timestamp in a separate append-only, SHA-256 hash-chained audit database | The audit store is on the same host and accessible to the application process; a privileged host operator can still replace it |
| Information disclosure | Students, pending staff/admin applicants or databases read protected records; email exposes sensitive case content or reaches unrelated users | Least-privilege views, pending applications cannot sign in until approved, encrypted restricted text and cookie hardening; event-only notices go to affected users and omit narratives, messages and escalation reasons | Browser/host compromise, key compromise, email forwarding, untrusted SMTP or inaccurate account email addresses |
| Denial of service | Repeated authentication/account creation attempts or oversized request bodies | Per-IP limits of 5 login POSTs per minute and 3 registration POSTs per hour; 1 MiB request-body cap; reverse-proxy/host protections | In-memory counters are per process and reset on restart; these controls do not prevent network saturation or all application-wide request floods |
| Elevation of privilege | User edits hidden role fields, applies for staff/admin access, or retains an old session after privilege changes | Public applications create inactive, unapproved accounts; an existing administrator must approve each application; role decorators, server-side role allowlists and session-version revocation after role/status/password changes | Initial administrator provisioning and the judgement used to verify applicants |

## Security requirements derived

- Authentication and password storage: SR-1
- CSRF and input validation: SR-2, SR-7
- Role-based access and object-level authorisation: SR-3, SR-4
- Staff claim an unassigned case before editing; staff cannot set another assignee through a forged form field.
- Only assigned staff can escalate a case; escalation reasons are encrypted and hidden from students, and only administrators can resolve reviews.
- Encryption: SR-5
- Session controls: SR-6
- Auditability: SR-8
- Separate audit persistence and backup migration: application design decision and deployment controls
- Data minimisation: SR-9
- Notification content and delivery: SR-20
- Account lifecycle: SR-10
- Request throttling and body-size limits: SR-13
