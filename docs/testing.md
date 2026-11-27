# Test Plan and Evidence

## Test environment

Run with an isolated in-memory SQLite database. CSRF is disabled only in test configuration; production configuration enables it.

## Functional tests

| Test | Behaviour |
|---|---|
| Password hash | Password verifies and plaintext is not stored |
| Student case creation | Valid case is persisted |
| Object-level authorisation | Student cannot view another student's case |
| Staff update | Staff can update an unassigned or assigned case |
| Administrator workflow | Administrator can create and disable a user |

## Security test targets

- Invalid credentials do not authenticate.
- Student routes reject another student's case with 403.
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
