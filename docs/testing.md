# Test Plan and Evidence

## Test environment

Run with an isolated in-memory SQLite database. CSRF is disabled only in test configuration; production configuration enables it.

## Functional tests

| Test | Behaviour |
|---|---|
| Password hash | Password verifies and plaintext is not stored |
| Role portal login | Landing page offers all roles; credentials cannot sign in through a different selected role |
| Login and logout | Invalid credentials do not authenticate; logout ends the session |
| Authenticator MFA | TOTP enrollment and login work; TOTP replay is rejected; recovery codes are single-use; required-MFA policy gates application routes |
| Account lockout | Five failed sign-ins lock an account for 15 minutes; successful sign-in after expiry resets the counter |
| Password change | Current password is verified, new password policy is applied, and the session ends |
| Personal data export | Export contains only the user's permitted data and excludes staff notes and other users' cases |
| Session lifetime and revocation | Sign-in uses a permanent signed session cookie with a 15-minute inactivity lifetime; server-side version checks revoke sessions after role, account status or password changes |
| Secret configuration | Application startup rejects missing session or encryption keys |
| Student registration | Valid student account is created and can sign in |
| Staff application | Public staff registration creates a pending account that cannot sign in until approved |
| Administrator application | Public administrator registration creates an inactive, unapproved account that cannot sign in |
| Staff/admin approval | Existing administrator can approve or reject pending staff and administrator applications; approval and rejection are audited |
| Public role boundary | Public registration never grants active staff or administrator privileges |
| Profile fields | First name, surname, phone number and study level are saved |
| Student/Staff self-profile management | Own profile fields are validated and saved; Student ID and Admin-managed Staff department/category access cannot be changed by the user; duplicate usernames/emails are rejected; changes are audited without recording values or credentials |
| Invalid registration | Invalid email, username or short password is rejected |
| Duplicate registration | Existing student ID cannot be registered again |
| Student case creation | Valid case is persisted with encrypted description at rest |
| Category-first request | Student chooses a category before the description form is shown |
| Case search and filters | Role-scoped search, category/status filters and date range return matching cases |
| Student case changes | Student can edit or withdraw only a new, unassigned own case |
| Case history | Authorised case history is shown without exposing internal notes to students |
| Internal notes | Notes are stored as separate encrypted records and remain staff-only |
| Case messaging | Student and assigned staff exchange messages; unauthorized staff cannot send; message text is encrypted at rest |
| Sharing consent and priority | Consent can be granted or withdrawn; staff/admin priority changes are persisted and filterable |
| Assignment history | Claiming and changing an assignment creates a durable history record |
| SQLite integrity | Foreign-key enforcement rejects orphan case records |
| Schema migration | Legacy records and encrypted content survive a backed-up, repeatable migration |
| Audit database migration | Legacy audit rows are verified in the separate audit database before the old table is removed |
| Audit attribution | The administrator audit view resolves actor IDs against the operational account database |
| Audit integrity | Case views are recorded; a SHA-256 chain verifies and SQLite triggers reject audit updates/deletes |
| Request throttling | Repeated login and registration POSTs receive HTTP 429 at the configured per-IP limits |
| Request size | Bodies larger than 1 MiB receive HTTP 413 |
| Invalid case input | Unsupported category is rejected |
| Object-level authorisation | Student cannot view another student's case |
| Role restrictions | Student cannot use staff update or administrator routes |
| Staff claim and update | Staff claims an unassigned case before updating it |
| Staff returns a case | Assigned staff can return an eligible case to the team queue |
| Staff escalation | Assigned staff can request administrator review; the reason is encrypted and hidden from students |
| Administrator review | Administrators can find escalated cases and mark reviews complete |
| Staff authorization | Staff cannot view or claim another staff member's case or forge a reassignment |
| Administrator workflow | Administrator can create and disable a user |
| Administrator profile and reset | Administrator can update user profiles and request a single-use password reset email; delivery failure leaves the existing password unchanged |
| Administrator reports | Filters and summary counts match case data; CSV exports omit case narratives and record an audit event |
| Staff-created student request | Staff can submit for an active student by ID/email; student ownership is preserved, actor attribution is audited, department categories are enforced, and Student/Admin views remain correctly scoped |
| Archived-case oversight | Administrators have a dedicated paginated archive view; ordinary Closed cases are not mislabeled as archived and non-admin access is denied |
| Department permissions | Administrator assigns active approved staff and categories; scoped staff can view/claim only permitted unassigned cases |
| Department migration | Legacy schema gains department tables and nullable user assignment while existing user and case records remain intact |
| Case notifications | New-case, assignment, status, message and review events email only their relevant parties; messages exclude private case text |
| Notification failure | A committed case persists when SMTP fails and the user is shown a delivery warning |
| SMTP mailer | Outbound email uses configured STARTTLS and authentication without exposing secret values |
| Administrator system status | Administrator can see service/security checks without secret values; non-admin access is denied |
| Staff deactivation | Active cases are returned to the queue; closed cases retain their assignment |
| Administrator filters | Administrator can search users and filter by role and account status |
| Role administration | Administrator can change another user's role but not their own |

## Test levels

- **Unit-level checks:** password hash generation and verification.
- **Integration tests:** Flask routes, role authorisation, SQL persistence, migrations, audit records, throttling and request limits.
- **End-to-end tests:** Playwright drives real browsers through student and administrator registration, approval-gated administrator access, student case submission, staff assignment/update, staff-note privacy, role denial and administrator audit review. It also checks Student and Staff self-profile saves, success feedback, refresh and re-login persistence, Admin visibility of both updated profiles, the existing password-change/MFA journey, homepage FAQ and skip link, password visibility controls, live request-length guidance, and Staff-application approval/rejection and department-management UI. The browser fixture runs against Chromium, Firefox and WebKit with isolated temporary SQLite databases.

## Latest verified results

On 7 December 2026, the final complete non-coverage suite passed **178 tests, 0 failed, 0 skipped** in **1,042.28 seconds (17:22)** on Windows. It includes the configured Chromium, Firefox and WebKit journeys, including rating visibility, account-security controls, case status/timing, approval and assignment workflows. Browser workflows use pytest's isolated temporary SQLite operational and audit databases with synthetic fixtures.

The latest coverage-instrumented run excluding only the availability marker passed **142 tests, 1 deselected** in 606.25 seconds. `coverage report -m` reported **2,186 statements, 281 missed, 87% total application coverage**. This coverage result predates the final test-only assertion corrections; no application source changed during those corrections, and this final full run was not coverage-instrumented. An earlier attempt to include the availability test under coverage hit its 5-second client timeout while server logs showed the dashboard requests returning HTTP 200; the standalone availability test passed without coverage instrumentation (**1 passed in 3.24 seconds**), and it also passed in the final full suite above. Coverage does not prove correctness of unexecuted paths.

The initial final-suite attempt found seven test failures: three browser-engine instances had a strict locator matching both the Status and Case stage values, three instances targeted a retired Staff escalation form instead of the current outcome UI, and one integration assertion searched the complete page for “Responded” including explanatory help text. The assertions were corrected to target the specific status/stage fields and the visible Staff outcome/Admin further-work workflow; application security and assertions were preserved. The affected checks then passed (**7 passed in 79.29 seconds**: six browser journeys across Chromium, Firefox and WebKit plus one integration test), followed by the final full run above (**178 passed**).

After the complete run, focused verification of the Staff submission, role/category restrictions, Admin assignment filters, archived-case view and notification recipients passed (**4 integration tests**, then **1 archived-pagination test** after extending its dataset). The Staff submission and Admin queue filter browser journey passed in Chromium, Firefox and WebKit (**3 browser cases**). These focused runs followed test-only assertion strengthening; application code was unchanged after the complete suite.

On 7 December 2026, the focused Student/Staff self-profile browser journey passed in Chromium, Firefox and WebKit (**3 passed** in 53.53 seconds). It verified navigation from each user's Account link; success feedback after saving; Student ID remaining read-only; Staff department/category remaining Admin-controlled; updated values surviving refresh and logout/login; and Admin profile pages showing the latest Student and Staff details. The existing Admin password-change and MFA enrollment/login browser journey also passed across all three engines (**3 passed** in 91.00 seconds). A separate Chromium profile-evidence capture run passed (**1 passed** in 14.87 seconds). It generated the two synthetic profile screenshots listed in the evidence index. The final full-suite result above supersedes all earlier full-suite baselines.

The dependency audit `py -m pip_audit -r requirements.txt` completed on 6 December 2026 with **“No known vulnerabilities found”** after installing `pip-system-certs` in the current Python environment. TLS verification remained enabled. The result covers the packages declared in `requirements.txt` at audit time only; it does not cover other dependency groups or guarantee that no undisclosed vulnerabilities exist.

T12–T23 are **not run**: no definitions or expected outcomes for those checks were present in the supplied check list or project files. The earlier T01–T11 results remain recorded separately in `submission/report/test_execution/check_results.md`. No outcomes are inferred for undefined checks.

## Browser end-to-end tests

The Playwright suite runs the application on an ephemeral local port with isolated SQLite files and CSRF enabled. It covers student registration and privilege boundaries, administrator application approval, Staff application approval/rejection, department and category assignment, a student-to-staff case workflow, staff-only note privacy, administrator audit review, accessible landing-page help, password visibility controls and case-description length feedback. It uses synthetic users and case text only.

Install the browser once, then run the browser tests:

```powershell
py -m playwright install chromium
pytest -q tests\e2e
```

Run the complete suite, including browser tests, with:

```powershell
pytest -q
```

## Additional live-browser smoke checks

On 3 December 2026, an isolated local instance with a temporary SQLite
database was used to smoke-test the public landing page, all three role-specific
sign-in pages, all three registration pages, password recovery, and the
authenticated administrator overview, users, pending applications, user
creation/profile, reports, departments, system status, audit log, case
dashboard and account settings. All requested pages returned HTTP 200 after
the expected authentication step. No page-level JavaScript errors, failed
requests, missing image alt text or horizontal overflow were observed at
desktop width or a 390 px mobile viewport. This was a route/rendering smoke
check, not a substitute for workflow assertions; the automated journeys above
provide those. SMTP delivery was not exercised against a real mail server
because this verification environment has no configured mail credentials.

## Bounded local availability check

`test_authenticated_case_dashboard_remains_available_under_bounded_load` sent 25 authenticated dashboard requests with five concurrent workers against 50 synthetic cases in a local, single-process Flask server backed by temporary SQLite files. All 25 requests returned HTTP 200; measured latency was p50 65.9 ms, p95 289.5 ms, and maximum 306.1 ms on this development machine.

This is a small local availability smoke test, not a network-flood, write-contention, multi-worker, or production-capacity test. It does not establish a production concurrency limit. SQLite remains appropriate only for the limited assessment workload; higher-concurrency deployment needs a managed server database, shared rate-limit storage, and production-like load testing.

## Screenshots and appendices

The evidence has been organized by user journey and assessment appendix in
the [Evidence and Appendices Index](./evidence/README.md). It inventories 19
current-build report figures and 20 supplemental current-brand workflow
screenshots (39 selected images total); two retired Admin escalation screenshots
remain in the workspace but are excluded from the archive. It retains other
historical images separately and links requirements, design, risk,
testing, evaluation, deployment and AI-use documents, and identifies visual
evidence gaps separately from verified application functionality.

Historical 27 November and 2 December captures remain in the workspace but are
excluded from the final archive because they use earlier branding; the selected
current-brand evidence is listed in the evidence index. The latest test totals
and audit result are recorded in [Latest verified results](#latest-verified-results)
above; they supersede older test counts elsewhere in historical evidence. If
the module brief requires raw command output or screenshots of every admin
workflow, capture those from the final application with synthetic data; do not
treat an automated test as a screenshot or vice versa.

## Security test targets

- Invalid credentials do not authenticate.
- Unauthenticated users are redirected to login after logout.
- Student routes reject another student's case with 403.
- Staff routes reject cases assigned to another staff member with 403.
- Case descriptions are encrypted in the database and decrypted when read by the application.
- Staff routes reject cases assigned to another staff member.
- Administrator routes reject student and staff roles.
- CSRF is enabled outside test configuration.
- Input length and allowlists are rejected.
- Audit entries are created for significant actions.
- Login and registration POSTs are throttled, and request bodies above 1 MiB are rejected.

## STRIDE threat-to-test traceability

The test names below are in `tests/test_app.py`. Results refer to the latest full run recorded above. A passing test demonstrates the stated scenario only and does not prove that the system is immune to the broader threat.

| STRIDE threat | Business risk | Test evidence | Result and residual risk |
|---|---|---|---|
| Spoofing | A person using another user's credentials could access restricted support records. | `test_login_and_password_hash`; `test_role_portal_selection_and_role_matched_login`; `test_invalid_login_and_logout`; MFA enrollment/login/replay and required-policy tests | MFA tests cover TOTP and replay protection. Stolen devices, compromised recovery codes and weak or leaked passwords remain risks. |
| Tampering | A user could alter a request, omit CSRF protection, or forge assignment/status changes. | `test_csrf_rejects_post_without_token`; `test_student_can_edit_new_unassigned_case_and_see_safe_history`; `test_student_case_submission_rejects_invalid_category`; `test_staff_cannot_forge_case_assignment`; `test_sqlite_foreign_keys_reject_orphan_case_notes` | Passed. These tests cover selected request and database integrity controls, not every possible tampering attempt. |
| Repudiation | A user could dispute a submission or assignment change. | `test_student_can_withdraw_new_case_without_deleting_history` checks the withdrawal audit record; `test_administrator_assignment_changes_are_recorded` checks durable assignment history. | Passed. The tests do not verify every audit event, field, or operational log-retention process. |
| Information disclosure | A student or staff member could read another person's case or a staff-only note; a database reader could view protected free text. | `test_student_cannot_view_another_students_case`; `test_staff_cannot_view_case_assigned_to_another_staff`; `test_admin_can_create_department_and_scope_staff_case_queue`; `test_missing_staff_department_relation_grants_no_unassigned_categories`; `test_case_event_emails_go_only_to_relevant_users_without_case_text`; `test_admin_system_status_is_read_only_and_hides_secrets`; `test_student_can_edit_new_unassigned_case_and_see_safe_history`; `test_student_can_create_case`; `test_staff_can_claim_and_update_unassigned_case` | Passed. Tests verify selected authorization and at-rest encryption behaviours; host compromise or encryption-key exposure remains a risk. |
| Denial of service | Excessive requests could make support workflows unavailable. | `test_login_and_registration_limits_repeated_posts`; `test_request_body_size_is_bounded`; `test_authenticated_case_dashboard_remains_available_under_bounded_load` | Passed for bounded local test-client and 25-request dashboard checks. The measured check used five workers and 50 synthetic cases; it does not demonstrate network-flood resistance or production capacity. Per-IP counters use in-memory storage by default; broader deployment needs shared storage and host/reverse-proxy controls. |
| Elevation of privilege | A student could reach administrator/staff functions, or an account could grant itself unauthorized privileges. | `test_student_cannot_use_staff_or_admin_routes`; `test_role_portal_selection_and_role_matched_login`; `test_administrator_cannot_change_own_role`; `test_staff_cannot_forge_case_assignment` | Passed. The tests cover these routes and role-changing cases, not compromised administrator credentials. |

This mapping records verified coverage and gaps; it does not claim that every STRIDE threat has been mitigated or tested.

## Command

```powershell
pytest -v --cov=app --cov-report=term-missing
```

## Dependency vulnerability audit

`requirements-dev.txt` pins `pip-audit` for repeatable local checks.
`.github/workflows/dependency-audit.yml` scans the installed runtime and test
dependencies on pushes, pull requests, and a weekly schedule. Findings must be
reviewed before updating packages; do not suppress advisories without recording
the reason and an owner for remediation. An earlier local attempt failed PyPI
TLS certificate validation; the subsequent 6 December 2026 run succeeded after
configuring `pip-system-certs` with TLS verification enabled. See [Latest
verified results](#latest-verified-results) for the exact command, result and
dependency-scope limitation.

Test evidence must be captured from the actual run and added to the final assessment appendices. Screenshots or a pasted passing output should be dated.
