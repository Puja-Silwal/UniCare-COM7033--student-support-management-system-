# Test Plan and Evidence

## Test environment

Run with an isolated in-memory SQLite database. CSRF is disabled only in test configuration; production configuration enables it.

## Functional tests

| Test | Behaviour |
|---|---|
| Password hash | Password verifies and plaintext is not stored |
| Role portal login | Landing page offers all roles; credentials cannot sign in through a different selected role |
| Login and logout | Invalid credentials do not authenticate; logout ends the session |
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

On 2026-11-27, `.venv\Scripts\python.exe -m pytest -q` completed with **28 passed in 68.38 seconds**.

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

## Command

```powershell
pytest -v --cov=app --cov-report=term-missing
```

Test evidence must be captured from the actual run and added to the final assessment appendices. Screenshots or a pasted passing output should be dated.
