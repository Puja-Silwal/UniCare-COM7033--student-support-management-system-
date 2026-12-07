# Requirements Specification

## Business objectives

BO-1: Replace email and spreadsheets with a central, auditable support-case workflow.

BO-2: Enable students to request support and monitor their own cases.

BO-3: Enable authorised staff to triage, assign and update cases.

BO-4: Enable administrators to manage accounts and obtain an oversight audit trail.

## Functional requirements

| ID | Requirement | Stakeholder | Business need |
|---|---|---|---|
| FR-1 | Students can self-register. Staff and administrator applicants can submit public applications that remain inactive until an existing administrator approves them. Public registration never grants staff or administrator privileges directly. | Student, Staff, Administrator | Accessible account requests without public privilege assignment |
| FR-2 | Authenticated users can sign in and out. | All | Accountability |
| FR-3 | Students can create support requests with category and description. | Student | Case submission |
| FR-4 | Students can view only their own cases and edit or withdraw requests only while new and unassigned. | Student | Confidentiality and correction |
| FR-5 | Staff can view cases assigned to them and unassigned active cases in their department's supported categories, and search/filter their authorised queue. Staff without a department retain access to the general unassigned queue. | Staff | Triage |
| FR-6 | Staff can claim an unassigned case, update cases assigned to them, return cases to the team queue and request administrator review for escalations. | Staff | Controlled case ownership and escalation |
| FR-7 | Administrators can search/filter all cases, assign cases, manage users, review escalations and archive cases. | Administrator | Oversight |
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
| FR-20 | Administrators can approve or reject pending staff and administrator applications; applicants cannot sign in or access case data before approval. The first administrator is provisioned through a trusted setup process. | Administrator, Staff | Verified privileged access |
| FR-21 | Staff escalation reasons are encrypted, visible only to staff/admin, and can be marked resolved by an administrator. | Staff, Administrator | Confidential escalation and accountable review |
| FR-22 | Administrators can filter live case reports by category, status and submission date, review category/status trends and active staff workloads, and export case metadata without case narratives. | Administrator | Operational oversight with data minimisation |
| FR-23 | Administrators can create and manage support departments, map existing case categories to departments, and assign active, approved staff to one department. Assigned staff can claim unassigned cases only in that department's categories; already assigned cases remain visible to their assignee. | Administrator, Staff | Clear service ownership and least-privilege case access |
| FR-24 | Administrators can update user profile details and request a single-use, time-limited password-reset link by email without viewing or setting the user's password directly. | Administrator, User | Account support without exposing credentials |
| FR-25 | Email notifications are sent for new cases, assignments, status changes, case messages and administrator-review requests/resolutions to the affected student, staff member or administrator. Notification emails contain a case link and identifier but no case narrative, message or escalation reason. | Student, Staff, Administrator | Timely case coordination without disclosing sensitive content |
| FR-26 | Administrators can view read-only service and security status checks for database connectivity, audit integrity, email readiness, encryption-key presence, MFA policy and secure session-cookie configuration. Secret values are never displayed; key presence does not claim compatibility with existing ciphertext. | Administrator | Operational awareness without exposing secrets |
| FR-27 | Approved staff can submit a support request on behalf of an active, approved student using that student's registered student ID or email. The student remains the case owner; the staff actor is recorded in case history and the audit log; department category limits apply. | Staff, Student, Administrator | Support students who need an authorised representative to enter a request |

## Security and ethical requirements

| ID | Requirement | Threat/risk addressed | Verification |
|---|---|---|---|
| SR-1 | Passwords are never stored in plaintext and must meet policy. | Credential theft | Password unit test |
| SR-2 | CSRF protection is used for state-changing requests. | Cross-site request forgery | Flask-WTF configuration |
| SR-3 | Server-side role checks restrict every protected operation; public registration cannot grant active staff or administrator privileges. | Elevation of privilege | 403 and pending-approval integration tests |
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
| SR-17 | Pending staff and administrator applicants cannot sign in or access cases until an existing administrator approves them; public applications never grant active privileges. | Unauthorized case-data access | Approval and role-boundary tests |
| SR-18 | Administrator-review reasons are encrypted at rest and hidden from students; only assigned staff can escalate a case and only administrators can resolve the review. | Information disclosure and unauthorized workflow changes | Escalation authorization, privacy and encryption tests |
| SR-19 | Department-scoped staff cannot view or claim unassigned cases outside their configured categories; missing or inactive department relationships grant no unassigned-case access. | Unauthorized case access | Department queue and claim authorization tests |
| SR-20 | Case notifications exclude descriptions, messages, escalation reasons and credentials. Notification delivery failures are logged and surfaced without rolling back a saved case update. | Sensitive-data disclosure and false workflow failure | Notification content, recipient and SMTP-failure tests |

## Stakeholder needs

- **Students:** straightforward access, own-case confidentiality, status visibility and clear category selection.
- **Staff:** queue visibility, assignment control, safe updates, protected internal notes and a controlled route to escalate cases.
- **Administrators:** user lifecycle and staff/administrator-application control, system-wide case oversight, escalation review and audit review.
- **University:** data protection, accountability, availability and operational continuity.

## Data classification

- Restricted: descriptions, internal staff notes and escalation reasons, student names, student IDs and phone numbers.
- Confidential: email addresses, course data and account roles.
- Internal: case status, category and timestamps.
- Audit: access and change events. Audit details must not include passwords or secrets.

## Traceability

Each test and threat mitigation is linked through the Threat Model and Test Plan documents. Residual risks remain where controls are policy or operational rather than enforceable by the prototype.

### Verified workflow-to-test links (7 December 2026)

- **FR-20 / SR-17 — privileged applications and approval:** integration tests include `test_staff_registration_waits_for_admin_approval_before_login`, `test_admin_registration_waits_for_existing_admin_decision`, and `test_administrator_can_reject_pending_staff_application`. The browser test `test_staff_application_decisions_and_department_management` additionally exercises the Staff approval and rejection controls and approved Staff sign-in in Chromium, Firefox and WebKit (3 focused cases passed). The existing browser journey covers administrator-applicant approval.
- **FR-23 / SR-19 — department/category scope:** integration tests include `test_admin_can_create_department_and_scope_staff_case_queue` and `test_missing_staff_department_relation_grants_no_unassigned_categories`. The same focused browser test creates a department, assigns a supported category and approved Staff account, and verifies the saved association.

- **FR-27 â€” Staff-submitted requests:** `test_staff_can_submit_case_for_student_and_admin_can_view_it`, `test_staff_cannot_submit_case_for_nonstudent_or_out_of_department_category`, and the Chromium/Firefox/WebKit `test_staff_created_case_is_visible_to_student_and_admin` cover ownership, actor accountability, department scope, and cross-portal visibility.
- **FR-7 â€” archive oversight:** `test_admin_archived_cases_view_is_role_restricted_and_lists_only_archived` verifies that administrators can open the dedicated view, ordinary closed cases are not presented as archived, and students receive 403.

The final complete non-coverage suite on 7 December 2026 passed 178 tests with no failures or skips in 1,042.28 seconds. It includes the configured Chromium, Firefox and WebKit browser journeys. The latest coverage-instrumented run excluding only availability passed 142 tests (one deselected) and reported 87% application coverage (2,186 statements, 281 missed); application source was unchanged during the final test-only corrections. The availability test passed separately without coverage in 3.24 seconds and in the final full suite. No official COM7033 marking-rubric matrix was present in the project files, so this is project-requirement traceability, not a claim of criterion-by-criterion rubric compliance.
