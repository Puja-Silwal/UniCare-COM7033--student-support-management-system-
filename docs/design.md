# System Design

## Architecture

The application uses a modular Flask Blueprint structure:

- `main`: entry routing
- `auth`: login and logout
- `cases`: student and staff case workflows
- `admin`: user lifecycle, reporting, department management and audit view
- `notifications` and `mailer`: event-specific, privacy-conscious email alerts using the protected SMTP configuration
- `models`: SQLAlchemy entities
- `audit`: shared audit logging
- `crypto`: application-layer field encryption

SQLite is appropriate for this prototype because it is serverless, portable and suitable for the limited assessment workload. It is not a substitute for external database hardening in a production multi-instance deployment.

The live application stores accounts, cases, messages, notes, case history, and assignments in an operational SQLite database. Audit events are stored in a separate SQLite database configured with `AUDIT_DATABASE_URL`. A startup migration backs up an existing operational database, copies and verifies legacy audit rows, then removes the legacy audit table. Test databases are in-memory; synthetic workflow evidence uses a separate database.

The audit store keeps actor IDs without a cross-database foreign key; the administrator view resolves those IDs against the operational account store. SQLite cannot make writes across two database files atomic, and both files remain accessible to the application process. Audit rows are SHA-256 hash-chained and SQLite triggers reject updates and deletes. This detects many changes but is not tamper-proof against a privileged host operator or compromised application process.

## Core entities

- User: credentials, role, first name, surname, optional phone number, course, study level, department assignment, active status and staff-approval status
- SupportDepartment and DepartmentCategory: active support teams and their configured case-category scope
- SupportCase: student, category, encrypted description, status, priority, sharing consent, current assignee and encrypted administrator-review request
- CaseMessage: encrypted student/staff communications on authorized open cases
- CaseNote: individually encrypted, append-only internal staff notes
- CaseHistory: status changes and non-sensitive case activity summaries
- CaseAssignment: assignment and unassignment history, separate from the current assignee
- AuditLog: actor, action, target, details, IP address and timestamp

## Access model

- Student: create and view only their own cases; edit or withdraw a request only while it is new and unassigned
- Staff: submit an access application that remains inactive until approval; once approved, search/filter assigned or unassigned active cases, claim or return cases, update owned cases, and request administrator review
- Administrator: access all cases and users, approve/reject staff and administrator applications, manage roles, profiles, department assignments and categories, review reports, escalations and audit events; self-role changes are denied
- Public navigation: role-specific sign-in portals improve clarity; students self-register, staff/admin applicants remain inactive until approval by an existing administrator, and the first administrator is provisioned through a trusted setup process

Staff-only notes are hidden from students by route and template logic. Each note is retained as a separate encrypted record instead of replacing prior notes. Case history presents only a restricted, non-sensitive summary to students. Assignment history records both assigning and unassigning actions while `SupportCase.assigned_to_id` remains the current assignment. Withdrawals preserve the case and audit record rather than deleting data. Server-side role checks remain the primary control.

Staff without a department handle unassigned requests across the Academic, Financial, Wellbeing, Disability, Accommodation and Other categories. Department-assigned staff can claim unassigned cases only in that department's configured categories; any case already assigned to them remains visible. Staff must claim a case before updating it and may return an owned case to the team queue. For a staff complaint, privacy/access issue, cross-service coordination or a matter outside staff authority, assigned staff can submit an encrypted administrator-review request. The review reason is hidden from students; administrators can see and resolve it. Immediate safety concerns must follow the university's urgent safeguarding or emergency procedure rather than relying on the case queue.

Administrators can filter live case reports by category, status and date, review category/status trends and active staff workloads, and export case metadata without request narratives. Administrator profile changes and password-reset email requests are audited; reset links follow the existing single-use, time-limited password recovery flow.

Email alerts cover new cases, assignments, status changes, case messages and administrator-review requests/resolutions. Recipients are limited to affected students, assigned staff and active approved administrators as appropriate. Emails include only the case number, event label and an authenticated case link, never case narratives, message text or review reasons. SMTP delivery failures are logged and shown to the user after the case transaction commits; they do not undo a saved case change. The administrator status page checks service connectivity and security-policy indicators without displaying secret values. It cannot verify that a configured encryption key matches old ciphertext.

Students can change an optional consent preference for sharing relevant case details with other university support services. The assigned support team can still manage a request when consent is not given. Staff and administrators set case priority; students cannot change it. Students can message on their own open cases, assigned staff on their cases, and administrators on active cases. Messages use the same field encryption as descriptions and staff notes.

Administrators return active cases to the unassigned queue when assigned staff are deactivated or lose the staff role; closed cases retain their assignment history. Users can change passwords after verifying the current password. Their account export includes their profile and, for students, their own case details, messages and student-visible history; internal notes and other users' records are excluded.

## Data-flow diagram and trust boundaries

The browser is untrusted. The Flask application validates and authorizes requests before accessing SQLite. In a deployed environment, HTTPS is provided by the deployment's reverse proxy; local development does not itself provide HTTPS.

```mermaid
flowchart LR
    subgraph TB1["TB-1: Browser / external user"]
        actor["Student, staff, or administrator"]
    end

    subgraph TB2["TB-2: Flask application"]
        routes["Routes and forms"]
        checks["Authentication, CSRF, role and case-ownership checks"]
        workflow["Case and account workflows"]
        protectedFields["SQLAlchemy password-hash and encrypted-text handling"]
        audit["Audit and case-history recording"]
    end

    subgraph TB3["TB-3: Operational data store"]
        operational[("Operational SQLite database<br/>profiles, password hashes, workflow data,<br/>encrypted case descriptions and staff notes")]
    end

    subgraph TB4["TB-4: Audit data store"]
        auditdb[("Separate SQLite audit database<br/>actor IDs, actions, targets and timestamps")]
    end

    subgraph TB5["TB-5: Protected server configuration"]
        keys["SECRET_KEY and ENCRYPTION_KEY<br/>provided through environment configuration"]
    end

    actor -->|"Credentials and case requests<br/>(HTTPS when deployed)"| routes
    routes --> checks
    checks --> workflow
    workflow --> protectedFields
    protectedFields -->|"Authorized reads and writes"| operational
    workflow --> audit
    audit --> auditdb
    keys -.->|"Session signing and field encryption"| checks
    keys -.->|"Field encryption and decryption"| protectedFields
```

## UML class diagram

The diagram shows the persistent entities and their principal relationships. Optional user relationships represent records that can have no author, such as a system-generated case note or an unassignment event. The audit actor relationship is resolved by ID in application code because the audit store has no cross-database foreign key.

```mermaid
classDiagram
    class User {
        int id
        string username
        string role
        string student_id
        string course
        string password_hash
    }

    class SupportCase {
        int id
        int student_id
        string category
        EncryptedText description
        string status
        int assigned_to_id
        datetime submission_date
        datetime last_updated
    }

    class CaseNote {
        int id
        int case_id
        int author_id
        EncryptedText note
        datetime created_at
    }

    class CaseMessage {
        int id
        int case_id
        int author_id
        EncryptedText message
        datetime created_at
    }

    class CaseHistory {
        int id
        int case_id
        int updated_by_id
        string previous_status
        string new_status
        string update_description
        datetime updated_at
    }

    class CaseAssignment {
        int id
        int case_id
        int staff_id
        int assigned_by_id
        string action
        datetime assigned_at
    }

    class AuditLog {
        int id
        int actor_id
        string action
        string target_type
        int target_id
        datetime created_at
    }

    User "1" --> "0..*" SupportCase : submits
    User "0..1" --> "0..*" SupportCase : assigned staff
    SupportCase "1" --> "0..*" CaseNote : has
    SupportCase "1" --> "0..*" CaseMessage : has
    User "0..1" --> "0..*" CaseNote : authors
    User "0..1" --> "0..*" CaseMessage : authors
    SupportCase "1" --> "0..*" CaseHistory : has
    User "0..1" --> "0..*" CaseHistory : updates
    SupportCase "1" --> "0..*" CaseAssignment : records
    User "0..1" --> "0..*" CaseAssignment : assigned staff
    User "0..1" --> "0..*" CaseAssignment : assigned by
    User "0..1" --> "0..*" AuditLog : acts
```

## Secure design decisions

- Passwords use Werkzeug scrypt hashes.
- CSRF tokens protect POST actions.
- Case text and staff notes use encrypted SQLAlchemy fields.
- Searches intentionally exclude encrypted request descriptions and internal notes; they use case IDs, categories, student profile fields, statuses and dates instead.
- Authenticated sessions use a 15-minute inactivity lifetime and are revoked after role, account-status or password changes. Five failed sign-ins lock an account for 15 minutes; per-IP rate limits apply separately.
- SQLite foreign keys and unique constraints protect core data relationships.
- SQLite foreign-key enforcement is enabled for every application connection. A versioned startup migration upgrades existing SQLite files and creates a timestamped backup before changing a legacy schema.
- User names are stored as first name and surname; a compatibility `full_name` property preserves existing display, search and account-seeding call sites.
- Audit entries support accountability in a separate database and do not store passwords or free-text secrets. Actor IDs are resolved in the operational database at display time.
- Case views are audited. Audit entries form a SHA-256 hash chain, and SQLite triggers reject updates and deletes.
- Login and registration requests are rate limited by client IP, and request bodies are capped at 1 MiB. The default in-memory limit store is suitable for local development only.
- Errors use generic authentication responses to avoid account enumeration.

## Limitations

- No production identity provider; application-level authenticator MFA is implemented and can be required by policy
- In-memory rate-limit state is per process and resets on restart; production multi-worker deployments need shared storage or equivalent reverse-proxy controls.
- Audit writes and operational-data writes span two SQLite files and are not atomic; a production system requiring transactional audit guarantees should use a shared database transaction or an outbox design.
- No database backup automation
- No encrypted transport locally unless HTTPS is placed in front of the process
