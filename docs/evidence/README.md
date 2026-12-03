# Evidence and Appendices Index

This index organizes the available UniCare evidence for assessment review. It
does not replace the original assignment brief or marking rubric; check those
for any required appendix naming, format, or additional evidence.

## Appendix A - Application screenshots

The original workflow screenshots were captured on 27 November 2026. They use
synthetic demonstration data.

### A1. Public entry and sign-in

| Ref. | Screen | File |
|---|---|---|
| A1.1 | Student, Staff and Admin portal choices | [01-role-portals.png](./01-role-portals.png) |
| A1.2 | Student sign-in | [02-student-login.png](./02-student-login.png) |
| A1.3 | Staff sign-in | [03-staff-login.png](./03-staff-login.png) |
| A1.4 | Admin sign-in | [04-admin-login.png](./04-admin-login.png) |
| A1.5 | Updated responsive portal overview | [08-role-portals-final.png](./08-role-portals-final.png) |
| A1.6 | Updated homepage presentation, captured 2 December 2026 | [portfolio-homepage-improved.png](./portfolio-homepage-improved.png) |
| A1.7 | Updated student sign-in presentation, captured 2 December 2026 | [portfolio-student-login-improved.png](./portfolio-student-login-improved.png) |

### A2. Student request journey

| Ref. | Screen | File |
|---|---|---|
| A2.1 | Student registration | [05-student-registration.png](./05-student-registration.png) |
| A2.2 | Support category selection | [06-category-selection.png](./06-category-selection.png) |
| A2.3 | Category-specific request form | [07-category-complaint-form.png](./07-category-complaint-form.png) |
| A2.4 | Student dashboard | [09-student-dashboard.png](./09-student-dashboard.png) |
| A2.5 | Submitted request and case history | [10-student-case-submitted.png](./10-student-case-submitted.png) |

### A3. Staff case journey

| Ref. | Screen | File |
|---|---|---|
| A3.1 | Staff case queue | [11-staff-dashboard.png](./11-staff-dashboard.png) |
| A3.2 | Staff case view and management controls | [12-staff-case-view.png](./12-staff-case-view.png) |

### A4. Administrator oversight

| Ref. | Screen | File |
|---|---|---|
| A4.1 | Administrator dashboard | [13-admin-dashboard.png](./13-admin-dashboard.png) |
| A4.2 | Administrator user management | [14-admin-user-management.png](./14-admin-user-management.png) |
| A4.3 | Administrator audit log | [15-admin-audit-log.png](./15-admin-audit-log.png) |

Screenshots 09-15 use demo accounts and one clearly identified synthetic case
in a separate evidence database. They do not contain real case information and
did not modify the live database. The screenshots are interface illustrations;
automated test results, not screenshots, are the evidence for authorization,
encryption, audit integrity, and other security properties.

## Appendix B - Test and security verification

- The latest complete run on 3 December 2026: **70 tests passed**. See
  [the test plan and STRIDE traceability](../testing.md).
- Browser end-to-end coverage: Playwright journeys, including the responsive
  administrator overview, are in [tests/e2e](../../tests/e2e).
- Functional and security integration coverage is in
  [tests/test_app.py](../../tests/test_app.py).
- The latest recorded strict dependency audit found no known vulnerabilities;
  the audit procedure and CI workflow are described in the test plan.
- Bounded availability results and limitations are documented in the test plan.

The repository does not currently preserve a raw terminal log or HTML test
report. If the submission requires machine-generated run output, capture the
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

## Evidence to capture if required by the marking brief

The current screenshot set does not visibly demonstrate every implemented
workflow. Consider capturing current, synthetic-data screenshots of:

- Admin overview after the 3 December 2026 mobile overflow correction, at
  desktop and mobile widths.
- Admin pending-application review and approval/rejection.
- Department setup and staff/category assignment.
- Filtered reports and metadata-only CSV export.
- System-status checks.
- User profile editing and the password-reset request flow.
- MFA enrollment/recovery-code flow, if security-control screenshots are
  requested.

Capture only synthetic data. Do not include passwords, MFA seeds/recovery
codes, reset tokens, secrets, real case narratives, or personal data. Record
the capture date and viewport where relevant, and ensure the screenshots show
the final version of the interface.
