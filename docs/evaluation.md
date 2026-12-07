# Evaluation and Risk Justification

## Evidence and overall outcome

UniCare implements Student, Staff and Admin workflows for support requests, assignment, communication, account oversight and reporting. The final full test run on 7 December 2026 passed **178 tests, with 0 failures and 0 skips, in 1,042.28 seconds**. The suite included Chromium, Firefox and WebKit browser journeys. The latest previously recorded coverage run reported **87%** (2,186 statements; 281 missed); that measurement was not repeated with the final full run, which was not coverage-instrumented. These results support the tested behaviours, not a claim that every defect or security weakness has been eliminated. See the [test plan](./testing.md), [requirements traceability](./requirements.md) and [STRIDE analysis](./threat-model.md).

## Security effectiveness and trade-offs

- **Authentication and sessions:** Passwords use Werkzeug scrypt hashes. The application supports authenticator-app TOTP with replay checks and single-use recovery-code hashes; policy can require MFA. A 15-minute inactivity lifetime, account lockout, and server-side session-version checks protect sessions. Password, role and account changes invalidate sessions; the “log out of all other devices” flow keeps the current session while rejecting other sessions on their next request. Tests cover MFA/recovery, lockout and session revocation. MFA still depends on user enrollment and safe recovery-code handling; application MFA is not university SSO.
- **Authorization and case assignment:** Role checks and case-level ownership/assignment rules limit Student, Staff and Admin access. Department/category scope constrains Staff queue access. Assignment changes are retained as history, and case status/timing information is derived from persisted events. Tests cover cross-role denial, a Student's edit restriction after first assignment, Staff assignment and outcomes, and Admin visibility. These controls reduce unauthorized access but do not protect against compromised privileged accounts.
- **Privacy and data protection:** Sensitive case text, messages, Staff notes, escalation reasons and MFA secrets are encrypted at the application layer. Students are restricted to their own cases and do not receive Staff-only notes or Admin/Staff review details. Personal exports omit other users' records and Staff-only notes; notification content avoids case narratives. These safeguards rely on correct key handling and the host process: a compromised application host with access to the encryption key can decrypt records.
- **Auditability:** Security and case actions are recorded in a separate SQLite audit database with a SHA-256 hash chain and append-only triggers. Tests verify audit behavior and chain integrity. The separate files do not provide a single atomic transaction across operational and audit writes, and both stores remain accessible to the same application process. A privileged host operator or compromised process can still replace or alter the audit store.
- **Request controls:** CSRF protection, input validation, request-size limits and endpoint rate limits reduce common request and abuse risks. Local rate-limit storage is in-memory; multiple workers require a shared backend. The recorded `pip-audit` result on 6 December 2026 found no known vulnerabilities in `requirements.txt` with TLS verification enabled. It covered that dependency set at that time, not every dependency group or future advisories.

## Usability and accessibility

Role-specific navigation, case status/history, follow-up messaging, ratings, and success/error feedback make the workflows more understandable. The interface includes a skip link, FAQ/help content, password-visibility controls and live request-length guidance; automated browser checks exercise these controls. The cross-browser journeys passed in Chromium, Firefox and WebKit. This is not a formal WCAG conformance result: a full assistive-technology review, manual keyboard/screen-reader testing and evaluation with representative Students and Staff remain valuable. The application also needs operational support for account recovery and MFA enrollment.

## Performance and operational suitability

A bounded local check sent 25 authenticated dashboard requests with five concurrent workers against 50 synthetic cases: all returned HTTP 200, with p50 latency of 65.9 ms, p95 of 289.5 ms and a maximum of 306.1 ms. This is evidence only for that single-process development setup. It does not establish production capacity, multi-worker behavior, write-contention limits or resilience to network floods.

SQLite keeps the assessment prototype portable and easy to run, but limits concurrent writes and sophisticated replication. Production guidance therefore calls for a persistent managed database, shared rate-limit storage, HTTPS termination, protected secrets and tested backups. Scheduled backups and restore automation are not implemented. SMTP behavior was tested without a real mail service, so delivery and provider configuration still need environment-specific verification.

## Residual risks and improvement priorities

1. Integrate university SSO and centrally managed MFA, with tested enrollment, account recovery and support procedures.
2. For multi-worker production, use a managed database and shared rate-limit store; make operational changes and audit recording transactionally reliable (for example, through an outbox or a single transactional store).
3. Add protected, automated backups for both databases and encryption-key recovery, and perform documented restore tests. Add centralized, access-controlled security logging and monitoring.
4. Conduct manual keyboard, screen-reader and contrast checks and usability sessions with representative users. Track findings rather than treating automated browser checks as a substitute.
5. Repeat dependency scanning for all installed/runtime groups and keep it current in release automation; investigate findings rather than treating a past clean scan as a guarantee.

## Ethical reflection

The workflow limits Student access to the Student's own case and separates private Staff/Admin notes from student-visible communication. Data export and event notifications are designed to avoid disclosing other users' records or case narratives. This supports confidentiality and data minimization, but technical controls do not replace professional judgment: Staff must use notes and escalation appropriately, and administrators must review access and account decisions. This evaluation describes observable system controls and recorded test evidence; any reflection on the student's personal development or experience should be completed in the student's own words.
