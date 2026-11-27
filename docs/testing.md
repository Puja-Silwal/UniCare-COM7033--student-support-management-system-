# Test Plan and Evidence

## Test environment

Run with an isolated in-memory SQLite database. CSRF is disabled only in test configuration; production configuration enables it.

## Functional tests

| Test | Behaviour |
|---|---|
| Password hash | Password verifies and plaintext is not stored |
| Login and logout | Invalid credentials do not authenticate; logout ends the session |
| Student registration | Valid user is created as student and can sign in |
| Invalid registration | Invalid email, username or short password is rejected |
| Duplicate registration | Existing student ID cannot be registered again |
| Student case creation | Valid case is persisted with encrypted description at rest |
| Invalid case input | Unsupported category is rejected |
| Object-level authorisation | Student cannot view another student's case |
| Role restrictions | Student cannot use staff update or administrator routes |
| Staff claim and update | Staff claims an unassigned case before updating it |
| Staff authorization | Staff cannot view or claim another staff member's case or forge a reassignment |
| Administrator workflow | Administrator can create and disable a user |
| Role administration | Administrator can change another user's role but not their own |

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
