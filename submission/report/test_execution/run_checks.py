"""Run the provided UniCare checks with synthetic data and disposable SQLite files.

Run from the repository root with:
    py submission/report/test_execution/run_checks.py

All operational/audit databases are created under tempfile and removed when the
process exits. Results are written beside this script; credentials are generated
at runtime, used only in memory, and never printed.
"""

from __future__ import annotations

import os
import re
import secrets
import sys
import tempfile
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path
from typing import Callable

from cryptography.fernet import Fernet

PROJECT_ROOT = Path(__file__).resolve().parents[3]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app import create_app, db  # noqa: E402
from app.models import SupportCase, User  # noqa: E402


class CSRFTokenParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.token: str | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() != "input":
            return
        values = dict(attrs)
        if values.get("name") == "csrf_token":
            self.token = values.get("value")


def csrf_token_from(response) -> str:
    parser = CSRFTokenParser()
    parser.feed(response.get_data(as_text=True))
    if not parser.token:
        raise RuntimeError(
            f"GET {response.request.path} returned {response.status_code} "
            "but no CSRF input was present."
        )
    return parser.token


def post_with_form_token(client, target: str, form_page: str, data: dict):
    form_response = client.get(form_page)
    if form_response.status_code != 200:
        raise RuntimeError(
            f"Could not fetch form {form_page}: HTTP {form_response.status_code}."
        )
    token = csrf_token_from(form_response)
    payload = dict(data)
    payload["csrf_token"] = token
    return client.post(target, data=payload, follow_redirects=False)


def synthetic_password() -> str:
    # 32+ random characters; never persisted or included in test output.
    return secrets.token_urlsafe(24)


def sqlite_uri(path: Path) -> str:
    return f"sqlite:///{path.as_posix()}"


def make_app(temp_root: Path, *, rate_limits: bool):
    repo = PROJECT_ROOT.resolve()
    resolved_temp = temp_root.resolve()
    if resolved_temp == repo or repo in resolved_temp.parents:
        raise RuntimeError("Refusing to place temporary databases inside the repository.")

    operational = resolved_temp / "unicare-functional.sqlite"
    audit = resolved_temp / "unicare-audit.sqlite"
    app = create_app(
        {
            "TESTING": False,
            "WTF_CSRF_ENABLED": True,
            "SECRET_KEY": secrets.token_urlsafe(48),
            "ENCRYPTION_KEY": Fernet.generate_key().decode("ascii"),
            "SQLALCHEMY_DATABASE_URI": sqlite_uri(operational),
            "SQLALCHEMY_BINDS": {"audit": sqlite_uri(audit)},
            "RATELIMIT_STORAGE_URI": "memory://",
            "RATELIMIT_ENABLED": rate_limits,
            "MFA_REQUIRED": False,
            "SESSION_COOKIE_SECURE": False,
            "MAIL_SERVER": None,
            "MAIL_USERNAME": None,
            "MAIL_PASSWORD": None,
            "MAIL_DEFAULT_SENDER": None,
        }
    )

    credentials: dict[str, dict[str, str]] = {}
    with app.app_context():
        db.create_all()
        specifications = (
            ("student_one", "alex.student", "Alex", "Taylor", "student", "SYN-001"),
            ("student_two", "jordan.student", "Jordan", "Lee", "student", "SYN-002"),
            ("staff_one", "sam.staff", "Sam", "Rivera", "staff", None),
            ("staff_two", "priya.staff", "Priya", "Shah", "staff", None),
            ("admin", "amara.admin", "Amara", "Okafor", "administrator", None),
        )
        users: dict[str, User] = {}
        for key, username, first, surname, role, student_id in specifications:
            password = synthetic_password()
            user = User(
                username=username,
                first_name=first,
                surname=surname,
                email=f"{key.replace('_', '.')}@example.com",
                role=role,
                student_id=student_id,
                course="Synthetic Computing" if role == "student" else None,
                is_active=True,
                is_approved=True,
            )
            user.set_password(password)
            db.session.add(user)
            users[key] = user
            credentials[key] = {"username": username, "password": password, "role": role}
        db.session.flush()

        other_case = SupportCase(
            student_id=users["student_two"].id,
            category="Academic",
            description="Synthetic second-student case; never real case data.",
            status="New",
        )
        staff_case = SupportCase(
            student_id=users["student_one"].id,
            category="Academic",
            description="Synthetic assigned case for staff authorization checks.",
            status="In Progress",
            assigned_to_id=users["staff_one"].id,
        )
        closed_case = SupportCase(
            student_id=users["student_two"].id,
            category="Other",
            description="Synthetic case used for closed-archive validation.",
            status="Closed",
        )
        withdrawn_case = SupportCase(
            student_id=users["student_two"].id,
            category="Other",
            description="Synthetic case used for withdrawn-archive validation.",
            status="Withdrawn",
        )
        db.session.add_all([other_case, staff_case, closed_case, withdrawn_case])
        db.session.commit()
        ids = {
            "student_one": users["student_one"].id,
            "student_two": users["student_two"].id,
            "staff_one": users["staff_one"].id,
            "staff_two": users["staff_two"].id,
            "admin": users["admin"].id,
            "other_case": other_case.id,
            "staff_case": staff_case.id,
            "closed_case": closed_case.id,
            "withdrawn_case": withdrawn_case.id,
        }
    return app, credentials, ids


def login(client, credentials: dict[str, str], *, username: str | None = None,
          password: str | None = None):
    role = credentials["role"]
    page = f"/login?role={role}"
    form = client.get(page)
    if form.status_code != 200:
        raise RuntimeError(f"GET {page} returned HTTP {form.status_code}.")
    token = csrf_token_from(form)
    return client.post(
        "/login",
        data={
            "csrf_token": token,
            "role": role,
            "username": username if username is not None else credentials["username"],
            "password": password if password is not None else credentials["password"],
        },
        follow_redirects=False,
    )


def status_counts(statuses: list[int]) -> str:
    return str(dict(sorted(Counter(statuses).items())))


def synthetic_admin_paths(app, ids: dict[str, int]) -> list[str]:
    with app.app_context():
        paths = {
            re.sub(r"<[^>]+>", "1", rule.rule)
            for rule in app.url_map.iter_rules()
            if rule.rule.startswith("/admin/")
        }
    replacements = {
        "/admin/users/1/profile": f"/admin/users/{ids['student_one']}/profile",
        "/admin/users/1/reset-password": f"/admin/users/{ids['student_one']}/reset-password",
        "/admin/users/1/toggle": f"/admin/users/{ids['student_one']}/toggle",
        "/admin/users/1/reject": f"/admin/users/{ids['student_one']}/reject",
        "/admin/users/1/role": f"/admin/users/{ids['student_one']}/role",
    }
    return sorted({replacements.get(path, path) for path in paths})


def record_check(results: list[dict], check_id: str, expected: str,
                 check: Callable[[], str]) -> None:
    try:
        actual = check()
    except AssertionError as exc:
        results.append(
            {"id": check_id, "expected": expected, "actual": str(exc), "result": "FAIL"}
        )
    except Exception as exc:  # Keep harness errors visible; never call them PASS.
        results.append(
            {
                "id": check_id,
                "expected": expected,
                "actual": f"HARNESS ERROR: {type(exc).__name__}: {exc}",
                "result": "ERROR",
            }
        )
    else:
        results.append(
            {"id": check_id, "expected": expected, "actual": actual, "result": "PASS"}
        )


def run_checks() -> list[dict]:
    results: list[dict] = []
    with tempfile.TemporaryDirectory(prefix="unicare-functional-") as temp_dir:
        temp_root = Path(temp_dir)
        app, credentials, ids = make_app(temp_root, rate_limits=False)
        admin_paths = synthetic_admin_paths(app, ids)

        def check_t01() -> str:
            client = app.test_client()
            paths = [
                "/dashboard",
                "/cases/new",
                "/account",
                "/account/export",
                *admin_paths,
            ]
            statuses = [client.get(path, follow_redirects=False).status_code for path in paths]
            assert all(status != 200 for status in statuses), (
                f"HTTP statuses by path: {list(zip(paths, statuses))}"
            )
            return f"checked {len(paths)} URLs; status counts {status_counts(statuses)}; no HTTP 200"

        record_check(
            results,
            "T01",
            "Anonymous requests to protected user and every /admin/ URL are non-200.",
            check_t01,
        )

        student_client = app.test_client()
        student_login = login(student_client, credentials["student_one"])
        assert student_login.status_code in (302, 303)

        def check_t02() -> str:
            statuses = [
                student_client.get(path, follow_redirects=False).status_code
                for path in admin_paths
            ]
            assert all(status != 200 for status in statuses), (
                f"Admin URL statuses: {list(zip(admin_paths, statuses))}"
            )
            return f"checked {len(admin_paths)} admin URLs as student; status counts {status_counts(statuses)}; no HTTP 200"

        record_check(
            results, "T02", "Student requests to every /admin/ URL are non-200.", check_t02
        )

        def check_t03() -> str:
            response = student_client.get(f"/cases/{ids['other_case']}")
            assert response.status_code in (403, 404), (
                f"GET other student's case returned HTTP {response.status_code}"
            )
            return f"GET /cases/{ids['other_case']} returned HTTP {response.status_code}"

        record_check(results, "T03", "Student cannot open another student's case.", check_t03)

        staff_two_client = app.test_client()
        staff_two_login = login(staff_two_client, credentials["staff_two"])
        assert staff_two_login.status_code in (302, 303)

        def check_t04() -> str:
            response = staff_two_client.get(f"/cases/{ids['staff_case']}")
            assert response.status_code in (403, 404), (
                f"Unassigned staff member received HTTP {response.status_code}"
            )
            return f"GET another staff member's assigned case returned HTTP {response.status_code}"

        record_check(results, "T04", "Staff cannot open another staff member's assigned case.", check_t04)

        def check_t05() -> str:
            response = staff_two_client.get("/admin/reports")
            assert response.status_code in (401, 403), (
                f"GET /admin/reports returned HTTP {response.status_code}"
            )
            return f"GET /admin/reports returned HTTP {response.status_code}"

        record_check(results, "T05", "Staff is refused /admin/reports.", check_t05)

        def check_t06() -> str:
            no_token_client = app.test_client()
            response = no_token_client.post(
                "/login",
                data={"username": "nobody", "password": synthetic_password()},
            )
            assert response.status_code == 400, (
                f"POST /login without CSRF token returned HTTP {response.status_code}"
            )
            return f"tokenless POST /login returned HTTP {response.status_code}"

        record_check(results, "T06", "POST without a CSRF token is rejected.", check_t06)

        def check_t07() -> str:
            client = app.test_client()
            failures = [
                login(
                    client,
                    credentials["student_one"],
                    password=synthetic_password(),
                )
                for _ in range(5)
            ]
            correct = login(client, credentials["student_one"])
            body = correct.get_data(as_text=True)
            dashboard = client.get("/dashboard", follow_redirects=False)
            with app.app_context():
                account = db.session.get(User, ids["student_one"])
                is_locked = bool(account and account.locked_until)
                generic = "Invalid username, password or account type." in body
            assert all(resp.status_code == 200 for resp in failures), (
                f"Wrong-password statuses: {[r.status_code for r in failures]}"
            )
            assert correct.status_code == 200 and dashboard.status_code != 200 and is_locked and generic, (
                f"correct-password HTTP={correct.status_code}, dashboard HTTP={dashboard.status_code}, "
                f"locked={is_locked}, generic-message={generic}"
            )
            return (
                f"five wrong-password POSTs returned {status_counts([r.status_code for r in failures])}; "
                f"correct password HTTP {correct.status_code}, dashboard HTTP {dashboard.status_code}, "
                f"lock active={is_locked}, generic error={generic}"
            )

        record_check(
            results,
            "T07",
            "Five wrong passwords lock the account; correct password remains refused with generic message.",
            check_t07,
        )

        def check_t08() -> str:
            registration_client = app.test_client()
            password = synthetic_password()
            response = post_with_form_token(
                registration_client,
                "/register",
                "/register?role=student",
                {
                    "role": "student",
                    "first_name": "Test",
                    "surname": "User",
                    "email": "test.user@example.com",
                    "username": "Test.User",
                    "password": password,
                    "confirm_password": password,
                    "student_id": "SYN-008",
                    "course": "Synthetic Computing",
                },
            )
            assert response.status_code in (302, 303), (
                f"registration returned HTTP {response.status_code}"
            )
            uppercase_client = app.test_client()
            uppercase_response = login(
                uppercase_client,
                {"username": "test.user", "password": password, "role": "student"},
                username="Test.User",
            )
            uppercase_dashboard = uppercase_client.get("/dashboard", follow_redirects=False)
            lowercase_client = app.test_client()
            lowercase_response = login(
                lowercase_client,
                {"username": "test.user", "password": password, "role": "student"},
                username="test.user",
            )
            lowercase_dashboard = lowercase_client.get("/dashboard", follow_redirects=False)
            uppercase_works = uppercase_dashboard.status_code == 200
            lowercase_works = lowercase_dashboard.status_code == 200
            assert uppercase_works and lowercase_works, (
                f"registered Test.User; exact-case login HTTP {uppercase_response.status_code}, "
                f"dashboard {uppercase_dashboard.status_code}; lowercase login HTTP "
                f"{lowercase_response.status_code}, dashboard {lowercase_dashboard.status_code}"
            )
            return (
                f"registration HTTP {response.status_code}; exact-case dashboard "
                f"{uppercase_dashboard.status_code}; lowercase dashboard "
                f"{lowercase_dashboard.status_code}"
            )

        record_check(
            results,
            "T08",
            "A user registered as Test.User can sign in using both Test.User and test.user.",
            check_t08,
        )

        admin_client = app.test_client()
        admin_login = login(admin_client, credentials["admin"])
        assert admin_login.status_code in (302, 303)

        def check_t09() -> str:
            password = synthetic_password()
            cases = [
                (
                    "duplicate username",
                    "alex.student",
                    "unique.username@example.com",
                    "SYN-009",
                    "synthetic.one@example.com",
                    "That username is already in use.",
                ),
                (
                    "duplicate email",
                    "unique.email",
                    "student.one@example.com",
                    "SYN-010",
                    "student.one@example.com",
                    "That email address is already in use.",
                ),
                (
                    "duplicate student ID",
                    "unique.studentid",
                    "unique.studentid@example.com",
                    "SYN-001",
                    "unique.studentid@example.com",
                    "That student ID is already in use.",
                ),
                (
                    "invalid email",
                    "invalid.email",
                    "not-an-email",
                    "SYN-011",
                    "not-an-email",
                    "Enter a valid email address.",
                ),
            ]
            outcomes = []
            for label, username, email, student_id, posted_email, message in cases:
                response = post_with_form_token(
                    admin_client,
                    "/admin/users/new",
                    "/admin/users/new",
                    {
                        "first_name": "Synthetic",
                        "surname": "Validation",
                        "username": username,
                        "email": posted_email,
                        "password": password,
                        "confirm_password": password,
                        "role": "student",
                        "student_id": student_id,
                        "course": "Synthetic Computing",
                    },
                )
                body = response.get_data(as_text=True)
                outcomes.append((label, response.status_code, message in body))
            assert all(status != 500 and has_message for _, status, has_message in outcomes), (
                f"admin creation validation results: {outcomes}"
            )
            return f"duplicate/invalid submissions status+message checks: {outcomes}"

        record_check(
            results,
            "T09",
            "Duplicate username/email/student ID and invalid email return clean errors, never HTTP 500.",
            check_t09,
        )

        def check_t10() -> str:
            before_after = []
            for key in ("closed_case", "withdrawn_case"):
                case_id = ids[key]
                response = post_with_form_token(
                    admin_client,
                    f"/cases/{case_id}/archive",
                    f"/cases/{case_id}",
                    {},
                )
                with app.app_context():
                    current = db.session.get(SupportCase, case_id)
                    status = current.status if current else None
                before = "Closed" if key == "closed_case" else "Withdrawn"
                before_after.append((before, response.status_code, status))
            unchanged = all(before == after and code in (302, 303) for before, code, after in before_after)
            assert unchanged, f"before/archive HTTP/after: {before_after}"
            return f"before/archive HTTP/after: {before_after}"

        record_check(
            results,
            "T10",
            "Archiving Closed and Withdrawn cases preserves each existing terminal state.",
            check_t10,
        )

        def check_t11() -> str:
            payload = "<script>alert(1)</script>"

            injection_client = app.test_client()
            injection_login = login(
                injection_client,
                credentials["student_one"],
                username="' OR '1'='1",
                password=synthetic_password(),
            )
            injection_dashboard = injection_client.get("/dashboard", follow_redirects=False)
            login_safe = (
                injection_login.status_code == 200
                and injection_dashboard.status_code != 200
                and b"Invalid username, password or account type." in injection_login.data
            )

            search_response = student_client.get(
                "/dashboard", query_string={"q": "' OR 1=1 --"}
            )
            search_safe = (
                search_response.status_code == 200
                and f"#{ids['other_case']}".encode() not in search_response.data
            )

            description = payload + " synthetic description for safe escaping."
            description_post = post_with_form_token(
                student_client,
                "/cases/new",
                "/cases/new?category=Academic",
                {"category": "Academic", "description": description},
            )
            location = description_post.headers.get("Location", "")
            match = re.search(r"/cases/(\d+)", location)
            if description_post.status_code not in (302, 303) or not match:
                raise AssertionError(
                    f"description POST HTTP {description_post.status_code}, redirect={location!r}"
                )
            xss_case_id = int(match.group(1))
            description_page = student_client.get(f"/cases/{xss_case_id}")
            escaped_description = (
                description_page.status_code == 200
                and b"&lt;script&gt;alert(1)&lt;/script&gt;" in description_page.data
                and payload.encode() not in description_page.data
            )

            message_text = payload + " synthetic message."
            message_post = post_with_form_token(
                student_client,
                f"/cases/{xss_case_id}/messages",
                f"/cases/{xss_case_id}",
                {"message": message_text},
            )
            message_page = student_client.get(f"/cases/{xss_case_id}")
            escaped_message = (
                message_post.status_code in (302, 303)
                and b"&lt;script&gt;alert(1)&lt;/script&gt;" in message_page.data
                and payload.encode() not in message_page.data
            )

            staff_client = app.test_client()
            staff_login = login(staff_client, credentials["staff_one"])
            note_text = payload + " synthetic internal note."
            note_post = post_with_form_token(
                staff_client,
                f"/cases/{ids['staff_case']}/update",
                f"/cases/{ids['staff_case']}",
                {
                    "status": "In Progress",
                    "priority": "Normal",
                    "internal_notes": note_text,
                },
            )
            staff_page = staff_client.get(f"/cases/{ids['staff_case']}")
            student_private_page = student_client.get(f"/cases/{ids['staff_case']}")
            escaped_note = (
                note_post.status_code in (302, 303)
                and b"&lt;script&gt;alert(1)&lt;/script&gt;" in staff_page.data
                and payload.encode() not in staff_page.data
                and note_text.encode() not in student_private_page.data
            )
            observations = {
                "SQLi login refused": login_safe,
                "SQLi dashboard search scoped": search_safe,
                "description escaped": escaped_description,
                "message escaped": escaped_message,
                "staff note escaped/private": escaped_note,
                "staff login HTTP": staff_login.status_code,
                "search HTTP": search_response.status_code,
            }
            assert all(
                value is True
                for key, value in observations.items()
                if key not in ("staff login HTTP", "search HTTP")
            ), f"security payload observations: {observations}"
            return f"security payload observations: {observations}"

        record_check(
            results,
            "T11",
            "SQLi payloads do not bypass auth/scope; description, message and staff-note XSS payloads render escaped and notes stay private.",
            check_t11,
        )

        with app.app_context():
            db.session.remove()
            for engine in db.engines.values():
                engine.dispose()

    return results


def write_report(results: list[dict]) -> Path:
    output = Path(__file__).with_name("check_results.md")
    counts = Counter(item["result"] for item in results)
    lines = [
        "# UniCare isolated functional/security check results",
        "",
        "Synthetic data only. Operational and audit SQLite files were created under a system tempfile directory and removed when the run ended.",
        "The functional app enabled real CSRF validation and disabled rate limiting as requested. Passwords were generated at runtime, used in memory, and not printed or saved.",
        "",
        "| ID | Expected | Actual evidence | Result |",
        "|---|---|---|---|",
    ]
    for item in results:
        evidence = item["actual"].replace("|", "\\|").replace("\n", " ")
        expected = item["expected"].replace("|", "\\|").replace("\n", " ")
        lines.append(f"| {item['id']} | {expected} | {evidence} | {item['result']} |")
    lines.extend(
        [
            "",
            f"Summary: PASS {counts['PASS']}, FAIL {counts['FAIL']}, ERROR {counts['ERROR']}.",
            "",
            "T12-T23 were not included in the supplied instructions. T23 is therefore NOT RUN; its separate rate-limited app cannot be exercised accurately until its exact test steps and expected outcome are provided.",
            "",
            "This runner does not modify application or test sources. The focused fixes and regression tests for this run are described in execution_summary.md.",
        ]
    )
    output.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return output


if __name__ == "__main__":
    check_results = run_checks()
    report_path = write_report(check_results)
    summary = Counter(item["result"] for item in check_results)
    for item in check_results:
        print(
            f"{item['id']} | expected={item['expected']} | "
            f"actual={item['actual']} | {item['result']}"
        )
    print(
        f"TOTAL PASS={summary['PASS']} FAIL={summary['FAIL']} ERROR={summary['ERROR']}"
    )
    print(f"Report: {report_path}")
