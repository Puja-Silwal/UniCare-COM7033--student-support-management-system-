# UniCare test execution evidence

Run date: 6 December 2026. Tests used synthetic data. Functional-check operational and audit databases were created under the operating system temporary directory and removed when the script exited. No application database was used.

## Part A — Dependency audit

Attempts were made in the requested order. The first successful audit ended the sequence; Bandit was not run.

1. Command: `py -m pip install --upgrade pip pip-audit certifi` completed. Certifi bundle paths were assigned to both `SSL_CERT_FILE` and `REQUESTS_CA_BUNDLE`. `py -m pip_audit -r requirements.txt` failed with TLS certificate validation:

   ```text
   urllib3.exceptions.SSLError: [SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed: unable to get local issuer certificate
   requests.exceptions.SSLError: HTTPSConnectionPool(host='pypi.org', port=443): Max retries exceeded with url: /pypi/flask/3.1.3/json (Caused by SSLError(SSLCertVerificationError(1, '[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed: unable to get local issuer certificate (_ssl.c:1032)')))
   ```

2. `py -m pip_audit -r requirements.txt --cert <certifi bundle path>` failed; this installed pip-audit CLI does not accept `--cert` in this invocation. Exact CLI error:

   ```text
   pip-audit: error: argument project_path: not allowed with argument -r/--requirement
   ```

3. `py -m pip install pip-system-certs` completed, then `py -m pip_audit -r requirements.txt` completed successfully:

   ```text
   No known vulnerabilities found
   ```

   This is the exact result for the dependencies declared in `requirements.txt` at run time; it is not a guarantee against undisclosed vulnerabilities or other dependency groups.

Packages in the `py` Python 3.13.17 environment after these checks: pip 26.3, pip-audit 2.10.1, pip-system-certs 5.3, certifi 2026.11.20, tomli 2.5.0, and tomli-w 1.2.0. `pip`, `pip-audit`, and `pip-system-certs` were installed/upgraded in the current user environment only. Certifi was already present. No requirements file was changed.

## Part B — Existing test suite and coverage

`py -m pytest -q`:

```text
114 passed in 124.06s (0:02:04)
```

`py -m coverage run --source=app -m pytest`:

```text
114 passed in 138.89s (0:02:18)
```

`py -m coverage report -m` total:

```text
2128 statements, 279 missed, 87% coverage
```

No test failures or errors occurred in either suite run. Lower-covered application modules in this run: `app/main.py` 70%, `app/crypto.py` 81%, `app/auth.py` 82%, and `app/admin.py` 85%; `app/cases.py` was 85%. Coverage does not prove correctness of unexecuted paths. Coverage data was stored in a unique system temporary location and removed after reporting.

## Part C — Isolated checks

The reproducible runner is [run_checks.py](./run_checks.py); detailed actual status codes and evidence are in [check_results.md](./check_results.md). It creates fresh temporary operational/audit SQLite files, uses five synthetic users and generated throwaway passwords, enables CSRF and disables rate limiting for the functional checks. Each POST fetches a CSRF token from its form first, except T06, which intentionally omits the token.

```text
TOTAL PASS=11 FAIL=0 ERROR=0
```

T01-T11 all passed after the focused fixes. T08 now accepts mixed-case and lowercase usernames after registration normalization. T10 leaves both Closed and Withdrawn cases in their original terminal states; the rejected attempt to archive a Withdrawn case is audited without recording a false status transition. Focused regressions: 6 passed. The individual check output is recorded in `check_results.md`.

The supplied check list ended at T11 but referred to T12-T23 and requested a rate-limited app for T23. Those test definitions and T23's expected behavior were not supplied, so T12-T23 and the rate-limit-specific T23 check are **NOT RUN**. Their outcomes are not inferred.

## Scope and files

Code/test files changed for this task: `app/auth.py`, `app/cases.py`, `app/templates/auth/login.html`, and `tests/test_app.py`. Existing uncommitted work in `app/auth.py`, `app/cases.py`, and `tests/test_app.py` was present before this task and was preserved. The execution artifacts are in this folder: `run_checks.py`, `check_results.md`, and this summary. No production database, requirements file, or existing evidence was changed. No commits, pushes, deployments, or uploads were made.
