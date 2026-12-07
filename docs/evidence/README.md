# Evidence and Appendices Index

This index organizes the available UniCare evidence for assessment review. It
does not replace the original assignment brief or marking rubric; check those
for any required appendix naming, format, or additional evidence.

## Appendix A - Application screenshots

The original screenshots 01-15 and two portfolio captures were made with earlier
Leeds Trinity branding. They remain unchanged in the workspace but are not part
of the current submission archive; names in screenshots 09-15 have not been
independently confirmed as synthetic. Current-build evidence is provided by the
19 BIGIPU-branded synthetic Playwright captures in
[`submission/report/screenshots`](../../submission/report/screenshots/figures.md)
and 22 additional case, administrator, profile, rating and security workflow
screenshots captured on 7 December 2026 using isolated temporary SQLite
databases. Two escalation screenshots (25 and 27) show a retired Admin review
interface; they remain unchanged in the workspace but are excluded from the
final archive. The other 20 supplemental screenshots plus the 19 report figures
(39 images total) use synthetic identities, reserved example addresses and
synthetic case text; they do not use the open local development database.

### A1. Public entry and sign-in

| Ref. | Screen | File |
|---|---|---|
| A1.1 | Current role selection page | [fig01_role-selection.png](../../submission/report/screenshots/fig01_role-selection.png) |
| A1.2 | Current Student sign-in page | [fig02_student-login.png](../../submission/report/screenshots/fig02_student-login.png) |
| A1.3 | Current Staff/Admin sign-in pages | Separate current-brand captures are not included. |

### A2. Student request journey

| Ref. | Screen | File |
|---|---|---|
| A2.1 | Student registration form | No current-build capture; the legacy image is excluded. |
| A2.2 | Registration validation (Staff applicant form) | [fig03_registration-validation.png](../../submission/report/screenshots/fig03_registration-validation.png) |
| A2.3 | Support category selection | [fig04_category-selection.png](../../submission/report/screenshots/fig04_category-selection.png) |
| A2.4 | New support request form | [fig05_new-request.png](../../submission/report/screenshots/fig05_new-request.png) |
| A2.5 | Student dashboard | [fig06_student-dashboard.png](../../submission/report/screenshots/fig06_student-dashboard.png) |
| A2.6 | Student case details and history | [fig07_case-history.png](../../submission/report/screenshots/fig07_case-history.png) |
| A2.7 | Student's saved personal profile; Student ID remains read-only | [31-student-self-profile.png](./31-student-self-profile.png) |
| A2.8 | Student rating form, available after the assigned Staff member responds | [34-student-rating-form.png](./34-student-rating-form.png) |

### A3. Staff case journey

| Ref. | Screen | File |
|---|---|---|
| A3.1 | Staff case queue | [fig08_staff-dashboard.png](../../submission/report/screenshots/fig08_staff-dashboard.png) |
| A3.2 | Staff case management | [fig09_staff-management.png](../../submission/report/screenshots/fig09_staff-management.png) |
| A3.3 | Student view of the case, with staff-only content absent | [fig10_student-case-privacy.png](../../submission/report/screenshots/fig10_student-case-privacy.png) |
| A3.4 | Staff submits a request for a synthetic student; ownership and Staff attribution appear in history | [16-staff-submitted-case.png](./16-staff-submitted-case.png) |
| A3.5 | Staff's saved personal profile; department and support categories are Admin-controlled | [32-staff-self-profile.png](./32-staff-self-profile.png) |
| A3.6 | Staff view of the rating and feedback for an assigned case | [35-staff-rating-visibility.png](./35-staff-rating-visibility.png) |

### A4. Administrator oversight

| Ref. | Screen | File |
|---|---|---|
| A4.1 | Current Admin overview (desktop) | [fig12_admin-overview.png](../../submission/report/screenshots/fig12_admin-overview.png) |
| A4.2 | Pending Staff application in user management | [fig13_pending-application.png](../../submission/report/screenshots/fig13_pending-application.png) |
| A4.3 | Department configuration overview | [fig14_departments.png](../../submission/report/screenshots/fig14_departments.png) |
| A4.4 | Reports filters, aggregate cards and visible CSV action | [fig15_reports.png](../../submission/report/screenshots/fig15_reports.png) |
| A4.5 | Audit log with integrity verified | [fig16_audit-verified.png](../../submission/report/screenshots/fig16_audit-verified.png) |
| A4.6 | System and security status | [fig19_system-status.png](../../submission/report/screenshots/fig19_system-status.png) |
| A4.7 | Admin queue filtered to assigned cases | [17-admin-assigned-cases-filter.png](./17-admin-assigned-cases-filter.png) |
| A4.8 | Admin queue filtered to unassigned cases, including the Staff-submitted request | [18-admin-unassigned-cases-filter.png](./18-admin-unassigned-cases-filter.png) |
| A4.9 | Dedicated Admin archived-case view | [19-admin-archived-cases.png](./19-admin-archived-cases.png) |
| A4.10 | Approved synthetic Staff account after approval | [20-admin-approved-staff.png](./20-admin-approved-staff.png) |
| A4.11 | Created Staff account after role change, disable and re-enable lifecycle | [21-admin-account-lifecycle.png](./21-admin-account-lifecycle.png) |
| A4.12 | Admin overview counts for synthetic cases in multiple statuses | [22-admin-workload-overview.png](./22-admin-workload-overview.png) |
| A4.13 | Persisted Admin status, priority, assignment, internal note and history | [23-admin-case-management.png](./23-admin-case-management.png) |
| A4.14 | Closed case retained in the dedicated archived-case view | [24-admin-archived-case-action.png](./24-admin-archived-case-action.png) |
| A4.15 | Historical escalation screenshot using retired Admin review controls; retained locally and not included in final archive | Not included. |
| A4.16 | Historical escalation screenshot using retired Admin review controls; retained locally and not included in final archive | Not included. |
| A4.17 | Admin-edited Staff profile and recorded account activity | [28-admin-profile-edited.png](./28-admin-profile-edited.png) |
| A4.18 | Rejected synthetic Staff application with confirmation feedback | [29-admin-application-rejected.png](./29-admin-application-rejected.png) |
| A4.19 | Saved department category and approved Staff assignment | [30-admin-department-assignment.png](./30-admin-department-assignment.png) |
| A4.20 | Additional Admin ratings overview capture; identical to A4.21, filename retained and not evidence of the Staff outcome journey | [31-staff-outcome-and-rating.png](./31-staff-outcome-and-rating.png) |
| A4.21 | Admin rating overview showing case, Student, assigned Staff and feedback | [36-admin-rating-overview.png](./36-admin-rating-overview.png) |

### A5. Security-control illustrations

| Ref. | Control | File and limitation |
|---|---|---|
| A5.1 | Unauthorised case access response | [fig11_forbidden-other-case.png](../../submission/report/screenshots/fig11_forbidden-other-case.png) |
| A5.2 | MFA setup initiation | [fig17_mfa-setup-redacted.png](../../submission/report/screenshots/fig17_mfa-setup-redacted.png); the image shows the initiation message only, not enrollment completion. |
| A5.3 | Generic failed-login response | [fig18_account-locked.png](../../submission/report/screenshots/fig18_account-locked.png); the response intentionally does not reveal lock state. |
| A5.4 | Admin account security settings after MFA enrollment | [26-admin-account-security.png](./26-admin-account-security.png); the enabled state is shown without a secret or recovery codes. |
| A5.5 | Account Security page with the other-device revocation control | [33-account-security-sessions.png](./33-account-security-sessions.png); fields are blank and the page contains no tokens or credentials. |

The report captures use synthetic accounts and example.test addresses as
documented in their capture runner. The additional screenshots use only
synthetic names and cases; the Student/Staff profile captures use reserved
example.com addresses and synthetic profile values. They were captured in
Chromium with the default desktop viewport as full-page images. Password inputs
are blank, and neither screenshot contains MFA secrets or recovery codes.
Screenshot 16 includes the application's warning
that notification email delivery was not configured for the local evidence run;
no email was sent. No password, usable MFA secret, OTP, recovery code or real
database record appears. Screenshots are interface evidence, not proof of
authorization, encryption, audit integrity or other security properties; those
claims rely on tests and implementation review.

Screenshots 25 and 27 show the former “administrator review” workflow. The
current Staff outcome / Admin further-work workflow replaced those controls;
the two captures are historical and must not be used to evidence the current
Admin interaction. The report screenshot of MFA setup does not show the enrollment form or a
successful verification and must not be presented as proof of completed MFA
enrollment. The reports capture shows summary metrics and an Export CSV control,
but not the paginated result table or contents of a downloaded CSV.

## Appendix B - Test and security verification

- The final complete non-coverage suite on 7 December 2026: **178 passed,
  0 failed, 0 skipped** in 1,042.28 seconds. It includes Chromium, Firefox and
  WebKit browser journeys. The latest coverage-instrumented run remains the
  earlier 87% application result (2,186 statements, 281 missed); no application
  source changed during the final test-only corrections, so coverage was not
  rerun. See [the test plan and STRIDE
  traceability](../testing.md) for test distribution and limits.
- Focused Admin browser verification after the Admin workflow changes on 7
  December 2026: **15 passed** in 213.37 seconds across Chromium, Firefox and
  WebKit for application approval/rejection and department assignment, account
  creation/role/enable-disable, workload/direct case management/archive,
  escalation resolution, and password/MFA controls. A follow-up profile-edit
  and escalation-persistence run passed **6 tests** in 63.60 seconds across
  those engines. The focused cross-engine rating/outcome and session-security
  checks passed, and the final affected-test rerun passed **7 tests** in 79.29
  seconds. The subsequent final full suite passed all 178 tests.
- Browser end-to-end coverage: Playwright journeys, including the responsive
  administrator overview and Staff/department workflow, are in
  [tests/e2e](../../tests/e2e).
- Functional and security integration coverage is in
  [tests/test_app.py](../../tests/test_app.py).
- On 6 December 2026, `py -m pip_audit -r requirements.txt` reported
  **“No known vulnerabilities found”** with TLS verification enabled after
  configuring `pip-system-certs`. This covers only `requirements.txt` as
  scanned; it is not a guarantee and does not establish the status of other
  dependency groups. The audit procedure and CI workflow are described in the
  test plan.
- Bounded availability results and limitations are documented in the test plan.

The repository does not currently preserve a raw terminal log, coverage report,
or HTML test report for the latest run. If the submission requires
machine-generated run output, coverage, or dependency-audit output, capture the
actual final command output after the final code change and include its date.

## Appendix C - Requirements and traceability

- [Business, functional, security and ethical requirements](../requirements.md)
- [Test plan and STRIDE threat-to-test traceability](../testing.md)

## Appendix D - Design and threat analysis

- [Architecture, data-flow diagram, trust boundaries and UML class diagram](../design.md)
- [STRIDE threat model](../threat-model.md)
- [Project plan and risk register](../project-plan.md)

## Appendix E - Evaluation and deployment

- [Security evaluation, ethical reflection and residual risks](../evaluation.md)
- [Deployment, key management, backup and restore guidance](../deployment.md)

## Appendix F - AI-use disclosure

- [Generative AI use statement](../ai-use.md). Confirm that its wording is
  accurate and complies with the university's academic-integrity policy before
  submission.

## Remaining visual evidence gaps (capture only if required by the brief)

The current captures cover the listed Admin account, approval/rejection,
department, workload, case management, archive, escalation, profile and MFA
outcomes. Remaining useful captures, if the brief requires them, are:

- Current Admin overview at mobile width (the existing current capture is desktop).
- Paginated report rows and the actual metadata-only CSV download (the current image shows filters, aggregates and the export control).
- A dedicated password-reset outcome and recovery-code handling illustration, if required; never capture the recovery codes themselves.
- A current Student registration form and separate current Staff/Admin sign-in captures, if those specific screens are required.

Capture only synthetic data. Do not include passwords, MFA seeds/recovery
codes, reset tokens, secrets, real case narratives, or personal data. Record
the capture date and viewport where relevant, and ensure the screenshots show
the final version of the interface.
