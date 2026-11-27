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
| FR-8 | Administrators can enable or disable accounts. | Administrator | Account control |
| FR-9 | Administrators can change user roles, but cannot change their own role. | Administrator | Privilege governance |
| FR-10 | Security and case actions are recorded in an audit log. | Administrator | Auditability |
| FR-11 | Case history is visible only to users authorised to view that case; student history excludes staff-only details. | All | Accountability and confidentiality |
| FR-12 | Administrators can search and filter users by profile, role and account status. | Administrator | Account oversight |
| FR-13 | The public landing page provides separate Student, Staff and Admin sign-in paths; account role is still verified server-side. | All | Clear and safe navigation |
| FR-14 | Students select a support category before entering and submitting request details. | Student | Guided case submission |
| FR-15 | User profiles store first name, surname, optional phone number, course and optional study level. | Student, Staff, Administrator | Useful, structured account records |
| FR-16 | Staff notes, case status history and assignment changes are stored as separate related records. | Staff, Administrator | Traceable case handling without overwriting prior notes |

## Security and ethical requirements

| ID | Requirement | Threat/risk addressed | Verification |
|---|---|---|---|
| SR-1 | Passwords are never stored in plaintext and must meet policy. | Credential theft | Password unit test |
| SR-2 | CSRF protection is used for state-changing requests. | Cross-site request forgery | Flask-WTF configuration |
| SR-3 | Server-side role checks restrict every protected operation. | Elevation of privilege | 403 integration tests |
| SR-4 | Students cannot read or modify another student's case. | Information disclosure | Authorisation test |
| SR-5 | Sensitive case text is encrypted in SQLite. | Database information disclosure | Encryption implementation review |
| SR-6 | Sessions expire after 30 minutes and use secure cookie options. | Session hijacking | Configuration test |
| SR-7 | Input category, status and length values are validated. | Injection and integrity failure | Validation tests |
| SR-8 | Audit entries record actor, action, target and IP where available. | Repudiation | Audit query review |
| SR-9 | Data minimisation and purpose limitation are applied to the request form. | Privacy/UK GDPR | Ethical review |
| SR-10 | Account disablement is available without deleting accountability records. | Abuse and audit loss | Admin workflow test |
| SR-11 | SQLite foreign-key checks are enabled on every application database connection. | Orphaned or inconsistent records | Foreign-key integration test |
| SR-12 | Existing SQLite schemas are upgraded through a versioned migration after a pre-upgrade backup. | Data loss during schema changes | Migration preservation and repeat-run test |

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
