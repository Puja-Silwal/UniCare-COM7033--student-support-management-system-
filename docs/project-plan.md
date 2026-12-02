# Project Plan and Risk Assessment

## Milestones

The milestones are ordered delivery gates. Calendar dates are omitted because the assessment schedule was not provided; confirm target dates with the module timetable.

| ID | Milestone | Deliverable and completion check |
|---|---|---|
| M1 | Analyse requirements | Requirements specification identifies users, business workflows, data sensitivity, functional needs, and security and ethical requirements. |
| M2 | Assess risks and plan | Risk register records business impact, likelihood, treatment, and residual risk; initial STRIDE threats are identified. |
| M3 | Design the system | Architecture, trust boundaries, data-flow diagram, UML class diagram, and security decisions are documented and checked against requirements. |
| M4 | Implement the application | Flask workflows, role and object-level authorization, encrypted case text, a separate audit database, audit migration, and request throttling are implemented and reviewed. |
| M5 | Verify the application | Functional and security tests run against an isolated test database; results are mapped to STRIDE threats and unresolved risks are recorded. |
| M6 | Prepare deployment | Setup, secret management, HTTPS/WSGI, database permissions, backup, and restore guidance is checked. |
| M7 | Evaluate and prepare submission | Security effectiveness, ethical considerations, trade-offs, residual risks, evidence, and AI-use disclosure are reviewed. |

## Resources and responsibilities

| Resource | Purpose |
|---|---|
| Student developer | Owns requirements analysis, implementation, testing, documentation, and final verification. |
| Module brief and lecturer/supervisor | Source of client needs, assessment constraints, and clarification of requirements. |
| Windows development computer and Python 3.11+ | Local development and execution environment. |
| Flask, SQLAlchemy, Flask-WTF, Flask-Limiter, Cryptography, and Pytest | Web application, database access, CSRF protection, request throttling, field encryption, and automated verification. |
| SQLite and Git | Local application persistence and version-controlled change history. Configure the GitHub remote only after confirming the repository URL and publication approval. |
| Synthetic student, staff, and administrator accounts and cases | Repeatable demonstrations and tests without using real support records. Tests use an in-memory database; workflow evidence uses a separate database from live data. |
| Protected environment configuration and encryption-key backup | Keep session and encryption secrets outside source control and support recovery planning. |
| WSGI server, HTTPS reverse proxy, and restricted host storage | Required operational controls for a deployment beyond local assessment use. |

## Preliminary STRIDE threat analysis

| Threat | Business scenario and impact | Planned control and verification |
|---|---|---|
| Spoofing | A person using a stolen account could access sensitive support cases. | Scrypt password hashes, role-matched authentication, session controls, and authentication tests. |
| Tampering | A user could alter case status, assignment, or another student's request, causing incorrect or unauthorized support actions. | CSRF protection, server-side validation, ownership checks, atomic staff claiming, and tampering tests. |
| Repudiation | A student or staff member could dispute a submission, assignment, or update. | Timestamped audit and case-history records; verify records in workflow tests. |
| Information disclosure | A student could read another student's description or staff-only notes. | Object-level authorization, staff-only note access, encrypted case text, and confidentiality tests. |
| Denial of service | Repeated requests could prevent students or staff from using the service. | Per-IP authentication limits, request-size bounds, and host-level protections; broader load and network-flood testing remain residual work. |
| Elevation of privilege | A student could attempt administrator actions or staff could forge case reassignment. | Central role checks, object-level checks, server-side role/assignment validation, and authorization tests. |

The detailed threat scenarios, trust boundaries, mitigations, and residual risks are in [the STRIDE threat model](threat-model.md). Test-to-threat traceability is in [the test plan](testing.md).

## Risk register

| Risk | Likelihood | Impact | Treatment |
|---|---|---|---|
| Exposed development secrets | Medium | High | Use environment variables, `.gitignore`, and a pre-release secret review. |
| Lost encryption key | Low | High | Keep a separately protected key backup and test restoration procedures. |
| Broken access control | Medium | High | Use role and object-level checks and run authorization tests. |
| Password attack | Medium | High | Use scrypt password hashes and per-IP login throttling; replace demo credentials and configure shared rate-limit storage or equivalent edge controls before multi-worker production. |
| Database overwrite or corruption | Low | High | Restrict file-system access, make consistent backups, and test restore procedures. |
| Service disruption from request flooding | Medium | High | Apply request-size limits and targeted authentication throttles; retain reverse-proxy protections and test broader availability on an authorized deployment. |
| Unapproved or accidental data publication | Low | High | Use synthetic evidence, exclude databases and secrets from packages, and verify repository contents before publication. |
| Assessment work delivered late | Medium | High | Use the milestone gates above, review progress with the module timetable, and reserve time for tests and evidence. |

## Version control practice

Use focused, descriptive commits at meaningful stages. Review the diff and run relevant tests before committing. Do not commit credentials, private databases, or real support records. Publish only to the confirmed assessment repository after checking its contents and receiving approval.
