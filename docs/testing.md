# Test Plan and Evidence

## Test environment

Run with an isolated in-memory SQLite database. CSRF is disabled only in test configuration; production configuration enables it.

## Functional tests

| Test | Behaviour |
|---|---|
| Password hash | Password verifies and plaintext is not stored |
| Role portal login | Landing page offers all roles; credentials cannot sign in through a different selected role |
| Login and logout | Invalid credentials do not authenticate; logout ends the session |
| Secret configuration | Application startup rejects missing session or encryption keys |
| Student registration | Valid user is created as student and can sign in |
| Profile fields | First name, surname, phone number and study level are saved |
| Invalid registration | Invalid email, username or short password is rejected |
| Duplicate registration | Existing student ID cannot be registered again |
| Student case creation | Valid case is persisted with encrypted description at rest |
| Category-first request | Student chooses a category before the description form is shown |
| Case search and filters | Role-scoped search, category/status filters and date range return matching cases |
| Student case changes | Student can edit or withdraw only a new, unassigned own case |
| Case history | Authorised case history is shown without exposing internal notes to students |
| Internal notes | Notes are stored as separate encrypted records and remain staff-only |
| Assignment history | Claiming and changing an assignment creates a durable history record |
| SQLite integrity | Foreign-key enforcement rejects orphan case records |
| Schema migration | Legacy records and encrypted content survive a backed-up, repeatable migration |
| Invalid case input | Unsupported category is rejected |
| Object-level authorisation | Student cannot view another student's case |
| Role restrictions | Student cannot use staff update or administrator routes |
| Staff claim and update | Staff claims an unassigned case before updating it |
| Staff authorization | Staff cannot view or claim another staff member's case or forge a reassignment |
| Administrator workflow | Administrator can create and disable a user |
| Administrator filters | Administrator can search users and filter by role and account status |
| Role administration | Administrator can change another user's role but not their own |

## Latest run

On 2026-11-27, `.venv\Scripts\python.exe -m pytest -q` completed with **29 passed in 76.44 seconds**.

## Screenshot evidence

Captured from the running local application on 27 November 2026:

| Screen | Evidence |
|---|---|
| Student, Staff and Admin entry page | [01-role-portals.png](./evidence/01-role-portals.png) |
| Student sign-in | [02-student-login.png](./evidence/02-student-login.png) |
| Staff sign-in | [03-staff-login.png](./evidence/03-staff-login.png) |
| Admin sign-in | [04-admin-login.png](./evidence/04-admin-login.png) |
| Student registration | [05-student-registration.png](./evidence/05-student-registration.png) |
| Student support-area choices | [06-category-selection.png](./evidence/06-category-selection.png) |
| Complaint details form | [07-category-complaint-form.png](./evidence/07-category-complaint-form.png) |
| Responsive portal overview | [08-role-portals-final.png](./evidence/08-role-portals-final.png) |
| Student dashboard with a submitted test case | [09-student-dashboard.png](./evidence/09-student-dashboard.png) |
| Student case submission and history | [10-student-case-submitted.png](./evidence/10-student-case-submitted.png) |
| Staff case queue | [11-staff-dashboard.png](./evidence/11-staff-dashboard.png) |
| Staff case view and management controls | [12-staff-case-view.png](./evidence/12-staff-case-view.png) |
| Administrator case dashboard | [13-admin-dashboard.png](./evidence/13-admin-dashboard.png) |
| Administrator user management | [14-admin-user-management.png](./evidence/14-admin-user-management.png) |
| Administrator audit log | [15-admin-audit-log.png](./evidence/15-admin-audit-log.png) |

Screenshots 09–15 use demo accounts and one clearly labelled synthetic case in a separate evidence database; they do not contain real case information and did not modify the live database.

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

## STRIDE threat-to-test traceability

The test names below are in `tests/test_app.py`. Results refer to the full 28-test run recorded above; the suite passed on 2026-11-27. A passing test demonstrates the stated scenario only and does not prove that the system is immune to the broader threat.

| STRIDE threat | Business risk | Test evidence | Result and residual risk |
|---|---|---|---|
| Spoofing | A person using another user's credentials could access restricted support records. | `test_login_and_password_hash`; `test_role_portal_selection_and_role_matched_login`; `test_invalid_login_and_logout` | Passed. Stolen or weak credentials and the absence of MFA remain risks. |
| Tampering | A user could alter a request, omit CSRF protection, or forge assignment/status changes. | `test_csrf_rejects_post_without_token`; `test_student_can_edit_new_unassigned_case_and_see_safe_history`; `test_student_case_submission_rejects_invalid_category`; `test_staff_cannot_forge_case_assignment`; `test_sqlite_foreign_keys_reject_orphan_case_notes` | Passed. These tests cover selected request and database integrity controls, not every possible tampering attempt. |
| Repudiation | A user could dispute a submission or assignment change. | `test_student_can_withdraw_new_case_without_deleting_history` checks the withdrawal audit record; `test_administrator_assignment_changes_are_recorded` checks durable assignment history. | Passed. The tests do not verify every audit event, field, or operational log-retention process. |
| Information disclosure | A student or staff member could read another person's case or a staff-only note; a database reader could view protected free text. | `test_student_cannot_view_another_students_case`; `test_staff_cannot_view_case_assigned_to_another_staff`; `test_student_can_edit_new_unassigned_case_and_see_safe_history`; `test_student_can_create_case`; `test_staff_can_claim_and_update_unassigned_case` | Passed. Tests verify selected authorization and at-rest encryption behaviours; host compromise or encryption-key exposure remains a risk. |
| Denial of service | Excessive requests could make support workflows unavailable. | No rate-limit or load test is currently implemented. `test_registration_rejects_invalid_input` checks invalid registration values but does not demonstrate resistance to request flooding. | Not tested. Application-level login throttling and load testing remain outstanding; host-level protections are required. |
| Elevation of privilege | A student could reach administrator/staff functions, or an account could grant itself unauthorized privileges. | `test_student_cannot_use_staff_or_admin_routes`; `test_role_portal_selection_and_role_matched_login`; `test_administrator_cannot_change_own_role`; `test_staff_cannot_forge_case_assignment` | Passed. The tests cover these routes and role-changing cases, not compromised administrator credentials. |

This mapping records verified coverage and gaps; it does not claim that every STRIDE threat has been mitigated or tested.

## Command

```powershell
pytest -v --cov=app --cov-report=term-missing
```

Test evidence must be captured from the actual run and added to the final assessment appendices. Screenshots or a pasted passing output should be dated.
