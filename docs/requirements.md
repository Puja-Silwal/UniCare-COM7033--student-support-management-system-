# Requirements Specification

## Business objectives

BO-1: Replace email and spreadsheets with a central, auditable support-case workflow.

BO-2: Enable students to request support and monitor their own cases.

BO-3: Enable authorised staff to triage, assign and update cases.

BO-4: Enable administrators to manage accounts and obtain an oversight audit trail.

## Functional requirements

| ID | Requirement | Stakeholder | Business need |
|---|---|---|---|
| FR-1 | Students can register an account; public registration always creates a student role. | Student | Self-service access without public privilege assignment |
| FR-2 | Authenticated users can sign in and out. | All | Accountability |
| FR-3 | Students can create support requests with category and description. | Student | Case submission |
| FR-4 | Students can view only their own cases and edit or withdraw requests only while new and unassigned. | Student | Confidentiality and correction |
| FR-5 | Staff can view assigned or unassigned active cases and search/filter their authorised queue. | Staff | Triage |
| FR-6 | Staff can claim an unassigned case and update cases assigned to them. | Staff | Controlled case ownership |
| FR-7 | Administrators can search/filter all cases, assign cases, manage users and archive cases. | Administrator | Oversight |
| FR-8 | Administrators can enable or disable accounts; disabling a staff account returns its active cases to the queue and retains closed cases. | Administrator | Account control and continuity |
| FR-9 | Administrators can change user roles, but cannot change their own role. | Administrator | Privilege governance |
| FR-10 | Security and case actions are recorded in an audit log. | Administrator | Auditability |
| FR-11 | Case history is visible only to users authorised to view that case; student history excludes staff-only details. | All | Accountability and confidentiality |
| FR-12 | Administrators can search and filter users by profile, role and account status. | Administrator | Account oversight |
| FR-13 | The public landing page provides separate Student, Staff and Admin sign-in paths; account role is still verified server-side. | All | Clear and safe navigation |
| FR-14 | Students select a support category before entering and submitting request details. | Student | Guided case submission |
| FR-15 | User profiles store first name, surname, optional phone number, course and optional study level. | Student, Staff, Administrator | Useful, structured account records |
| FR-16 | Staff notes, case status history and assignment changes are stored as separate related records. | Staff, Administrator | Traceable case handling without overwriting prior notes |
| FR-17 | Students and their assigned staff can exchange messages on open cases; administrators can participate in active cases. Messages are separately stored and encrypted. | Student, Support staff, Administrator | Secure two-way case communication |
| FR-18 | Staff and administrators can set case priority. Students can record, review and withdraw consent to share relevant case details with other university support services. | All | Triage and meaningful consent |
| FR-19 | Users can change their password after verifying the current password and export their own profile and student-visible case data. | All | Account control and data access |

## Security and ethical requirements

| ID | Requirement | Threat/risk addressed | Verification |
|---|---|---|---|
| SR-1 | Passwords are never stored in plaintext and must meet policy. | Credential theft | Password unit test |
| SR-2 | CSRF protection is used for state-changing requests. | Cross-site request forgery | Flask-WTF configuration |
| SR-3 | Server-side role checks restrict every protected operation. | Elevation of privilege | 403 integration tests |
| SR-4 | Students cannot read or modify another student's case. | Information disclosure | Authorisation test |
| SR-5 | Sensitive case text is encrypted in SQLite. | Database information disclosure | Encryption implementation review |
| SR-6 | Authenticated sessions expire after 15 minutes of inactivity, use secure cookie options, and are revoked when the account role/status or password changes. | Session hijacking and stale privileges | Configuration, login-session and revocation tests |
| SR-7 | Input category, status and length values are validated. | Injection and integrity failure | Validation tests |
| SR-8 | Audit entries record actor, action, target and IP where available. | Repudiation | Audit query review |
| SR-9 | Data minimisation and purpose limitation are applied to the request form. | Privacy/UK GDPR | Ethical review |
| SR-10 | Account disablement is available without deleting accountability records. | Abuse and audit loss | Admin workflow test |
| SR-11 | SQLite foreign-key checks are enabled on every application database connection. | Orphaned or inconsistent records | Foreign-key integration test |
| SR-12 | Existing SQLite schemas are upgraded through a versioned migration after a pre-upgrade backup. | Data loss during schema changes | Migration preservation and repeat-run test |
| SR-13 | Login and registration requests are rate limited by client IP, and request bodies are capped at 1 MiB. | Credential attacks, automated account creation, and oversized-request resource use | Bounded repeated-request and oversized-body tests |
| SR-14 | An account is locked for 15 minutes after five failed sign-in attempts; a successful sign-in clears the failure state. | Password guessing and credential stuffing | Account lockout and recovery test |
| SR-15 | Case views are audited, and audit entries are append-only and SHA-256 hash-chained with integrity verification. | Repudiation and audit tampering | Case-view audit, hash verification and database-trigger tests |
| SR-16 | Password changes require the current password, preserve the password policy, and invalidate the current session. Personal-data exports exclude staff-only notes and other users' records. | Account takeover and unauthorized disclosure | Password-change and export authorization tests |

## Stakeholder needs

- **Students:** straightforward access, own-case confidentiality, status visibility and clear category selection.
- **Staff:** queue visibility, assignment control, safe updates and protected internal notes.
- **Administrators:** user lifecycle control, record oversight, audit review and case closure.
- **University:** data protection, accountability, availability and operational continuity.

## Data classification

- Restricted: descriptions, internal staff notes, student names, student IDs and phone numbers.
- Confidential: email addresses, course data and account roles.
- Internal: case status, category and timestamps.
- Audit: access and change events. Audit details must not include passwords or secrets.

## Traceability

Each test and threat mitigation is linked through the Threat Model and Test Plan documents. Residual risks remain where controls are policy or operational rather than enforceable by the prototype.
