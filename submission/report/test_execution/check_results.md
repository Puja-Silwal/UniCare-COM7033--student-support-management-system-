# UniCare isolated functional/security check results

Synthetic data only. Operational and audit SQLite files were created under a system tempfile directory and removed when the run ended.
The functional app enabled real CSRF validation and disabled rate limiting as requested. Passwords were generated at runtime, used in memory, and not printed or saved.

| ID | Expected | Actual evidence | Result |
|---|---|---|---|
| T01 | Anonymous requests to protected user and every /admin/ URL are non-200. | checked 18 URLs; status counts {302: 3, 401: 11, 405: 4}; no HTTP 200 | PASS |
| T02 | Student requests to every /admin/ URL are non-200. | checked 14 admin URLs as student; status counts {403: 10, 405: 4}; no HTTP 200 | PASS |
| T03 | Student cannot open another student's case. | GET /cases/1 returned HTTP 403 | PASS |
| T04 | Staff cannot open another staff member's assigned case. | GET another staff member's assigned case returned HTTP 403 | PASS |
| T05 | Staff is refused /admin/reports. | GET /admin/reports returned HTTP 403 | PASS |
| T06 | POST without a CSRF token is rejected. | tokenless POST /login returned HTTP 400 | PASS |
| T07 | Five wrong passwords lock the account; correct password remains refused with generic message. | five wrong-password POSTs returned {200: 5}; correct password HTTP 200, dashboard HTTP 302, lock active=True, generic error=True | PASS |
| T08 | A user registered as Test.User can sign in using both Test.User and test.user. | registration HTTP 302; exact-case dashboard 200; lowercase dashboard 200 | PASS |
| T09 | Duplicate username/email/student ID and invalid email return clean errors, never HTTP 500. | duplicate/invalid submissions status+message checks: [('duplicate username', 200, True), ('duplicate email', 200, True), ('duplicate student ID', 200, True), ('invalid email', 200, True)] | PASS |
| T10 | Archiving Closed and Withdrawn cases preserves each existing terminal state. | before/archive HTTP/after: [('Closed', 302, 'Closed'), ('Withdrawn', 302, 'Withdrawn')] | PASS |
| T11 | SQLi payloads do not bypass auth/scope; description, message and staff-note XSS payloads render escaped and notes stay private. | security payload observations: {'SQLi login refused': True, 'SQLi dashboard search scoped': True, 'description escaped': True, 'message escaped': True, 'staff note escaped/private': True, 'staff login HTTP': 302, 'search HTTP': 200} | PASS |

Summary: PASS 11, FAIL 0, ERROR 0.

T12-T23 were not included in the supplied instructions. T23 is therefore NOT RUN; its separate rate-limited app cannot be exercised accurately until its exact test steps and expected outcome are provided.

This runner does not modify application or test sources. The focused fixes and regression tests for this run are described in execution_summary.md.
