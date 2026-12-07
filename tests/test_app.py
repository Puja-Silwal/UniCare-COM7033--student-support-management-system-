import hashlib
import json
import re
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlparse

import pytest
import pyotp
from sqlalchemy import event, inspect
from sqlalchemy.exc import DBAPIError, IntegrityError

from app import create_app, db, limiter
from app.crypto import EncryptedText
from app.models import (
    AuditLog,
    CaseAssignment,
    CaseHistory,
    CaseMessage,
    CaseNote,
    CaseSatisfactionRating,
    DepartmentCategory,
    MFARecoveryCode,
    PasswordResetToken,
    SupportDepartment,
    SupportCase,
    StaffCaseOutcome,
    User,
)


@pytest.fixture
def app():
    app = create_app(
        {
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
            "SQLALCHEMY_BINDS": {"audit": "sqlite:///:memory:"},
            "RATELIMIT_STORAGE_URI": "memory://",
            "WTF_CSRF_ENABLED": False,
            "SECRET_KEY": "test-secret",
            "ENCRYPTION_KEY": "test-encryption-key",
        }
    )
    with app.app_context():
        db.create_all()
        student = User(
            username="student",
            full_name="Test Student",
            email="student@example.com",
            role="student",
            student_id="U123",
            course="Computing",
        )
        student.set_password("StudentPass123!")
        staff = User(
            username="staff",
            full_name="Test Staff",
            email="staff@example.com",
            role="staff",
        )
        staff.set_password("StaffPass123!")
        admin = User(
            username="admin",
            full_name="Test Admin",
            email="admin@example.com",
            role="administrator",
        )
        admin.set_password("AdminPass123!")
        db.session.add_all([student, staff, admin])
        db.session.commit()
    yield app
    with app.app_context():
        db.session.remove()
        db.drop_all()
        for engine in db.engines.values():
            engine.dispose()


@pytest.fixture
def client(app):
    return app.test_client()


def login(client, username):
    return client.post(
        "/login",
        data={
            "username": username,
            "password": {
                "student": "StudentPass123!",
                "staff": "StaffPass123!",
                "admin": "AdminPass123!",
            }[username],
        },
    )


def test_login_and_password_hash(app):
    with app.app_context():
        student = User.query.filter_by(username="student").one()
        assert student.check_password("StudentPass123!")
        assert not student.check_password("wrong-password")
        assert student.password_hash != "StudentPass123!"


@pytest.mark.parametrize(
    "identifier",
    [
        "STUDENT",
        "StUdEnT",
        "STUDENT@EXAMPLE.COM",
        "Student@Example.Com",
    ],
)
def test_login_accepts_case_insensitive_username_or_email(client, identifier):
    response = client.post(
        "/login",
        data={"username": identifier, "password": "StudentPass123!"},
    )

    assert response.status_code == 302
    assert response.headers["Location"].endswith("/dashboard")


def test_login_rejects_ambiguous_case_insensitive_identity(client, app):
    with app.app_context():
        collision = User(
            username="student@example.com",
            first_name="Synthetic",
            surname="Collision",
            email="collision@example.com",
            role="student",
            student_id="U-COLLISION",
            course="Computing",
        )
        collision.set_password("CollisionPass123!")
        db.session.add(collision)
        db.session.commit()

    response = client.post(
        "/login",
        data={"username": "student@example.com", "password": "StudentPass123!"},
    )

    assert response.status_code == 200
    assert b"Invalid username, password or account type." in response.data
    assert client.get("/dashboard").status_code == 302


def test_role_portal_selection_and_role_matched_login(client):
    response = client.get("/")
    assert response.status_code == 200
    assert b"BIGIPU University" in response.data
    assert b"bigipu-logo.jpg" in response.data
    assert b"Student" in response.data
    assert b"Staff" in response.data
    assert b"Admin" in response.data
    assert b"Apply for staff access" in response.data
    logo_response = client.get("/static/images/bigipu-logo.jpg")
    try:
        assert logo_response.status_code == 200
        assert logo_response.mimetype == "image/jpeg"
    finally:
        logo_response.close()

    response = client.get("/login?role=staff")
    assert b"Staff sign in" in response.data
    assert b"Create an account" not in response.data
    assert b"Apply for a staff account" in response.data
    assert b"reviewed before access" in response.data
    assert b"Forgot your password?" in response.data

    response = client.get("/login?role=administrator")
    assert b"System-wide oversight and access control" in response.data
    assert b"Approve staff and administrator applications" in response.data
    assert b"Applying does not grant access" in response.data
    assert b"Apply for an administrator account" in response.data
    assert b"Test Student" not in response.data

    response = client.post(
        "/login",
        data={
            "role": "staff",
            "username": "student",
            "password": "StudentPass123!",
        },
    )
    assert response.status_code == 200
    assert b"Invalid username, password or account type." in response.data
    assert client.get("/dashboard").status_code == 302


def test_accessibility_baseline_markup_is_present(client):
    css = Path("app/static/css/style.css").read_text(encoding="utf-8")
    assert ":focus-visible" in css
    assert ".sr-only" in css

    template_root = Path("app/templates")
    for template_path in template_root.rglob("*.html"):
        template = template_path.read_text(encoding="utf-8")
        for table in re.findall(r"<table\b.*?</table>", template, re.DOTALL):
            assert re.search(r"<caption\b", table), template_path
            for header in re.findall(r"<th\b[^>]*>", table):
                assert re.search(r'\bscope="(?:col|row)"', header), template_path

    response = client.get("/")
    assert b'class="skip-link"' in response.data
    response = client.get("/login?role=student")
    assert b'<label for="username">' in response.data
    assert b'<label for="password">' in response.data


def test_common_http_errors_use_friendly_accessible_pages(client, app):
    app.config["PROPAGATE_EXCEPTIONS"] = False

    @app.route("/__task8-too-many-requests")
    def task8_too_many_requests():
        from flask import abort

        abort(429)

    @app.route("/__task8-bad-request")
    def task8_bad_request():
        from flask import abort

        abort(400)

    @app.route("/__task8-server-error")
    def task8_server_error():
        raise RuntimeError("test-only server failure")

    responses = {
        400: client.get("/__task8-bad-request"),
        401: client.get("/admin/"),
        403: None,
        404: client.get("/__task8-missing"),
        405: client.post("/"),
        429: client.get("/__task8-too-many-requests"),
        500: client.get("/__task8-server-error"),
    }
    login(client, "student")
    responses[403] = client.get("/admin/")

    for status_code, response in responses.items():
        assert response.status_code == status_code
        assert b"UniCare" in response.data
        assert b"error-heading" in response.data

    assert b"Please wait before trying again" in responses[429].data
    assert b"Something went wrong" in responses[500].data
    assert b"test-only server failure" not in responses[500].data


def test_default_configuration_is_local_only_and_adds_security_headers(client):
    response = client.get("/")
    assert response.status_code == 200
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["X-Frame-Options"] == "DENY"
    assert response.headers["Referrer-Policy"] == "strict-origin-when-cross-origin"
    assert "default-src 'self'" in response.headers["Content-Security-Policy"]
    assert "Strict-Transport-Security" not in response.headers


def test_production_requires_persistent_environment_configuration(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("AUDIT_DATABASE_URL", raising=False)
    monkeypatch.delenv("RATELIMIT_STORAGE_URI", raising=False)
    with pytest.raises(RuntimeError, match="DATABASE_URL"):
        create_app(
            {
                "SECRET_KEY": "x" * 40,
                "ENCRYPTION_KEY": "y" * 40,
            }
        )


def test_production_sets_secure_cookies_and_hsts_for_https(monkeypatch, tmp_path):
    app_database = tmp_path / "unicare.db"
    audit_database = tmp_path / "unicare-audit.db"
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{app_database}")
    monkeypatch.setenv("AUDIT_DATABASE_URL", f"sqlite:///{audit_database}")
    monkeypatch.setenv("RATELIMIT_STORAGE_URI", "redis://localhost:6379/0")
    monkeypatch.setenv("MAIL_SERVER", "smtp.example.test")
    monkeypatch.setenv("MAIL_DEFAULT_SENDER", "unicare@example.test")
    monkeypatch.setenv("PASSWORD_RESET_BASE_URL", "https://unicare.example.test")
    monkeypatch.setattr(limiter, "init_app", lambda app: None)

    app = create_app(
        {
            "SECRET_KEY": "x" * 40,
            "ENCRYPTION_KEY": "y" * 40,
            "TESTING": True,
            "WTF_CSRF_ENABLED": False,
            "MAIL_USE_TLS": True,
        }
    )
    assert app.config["ENVIRONMENT"] == "production"
    assert app.config["SESSION_COOKIE_SECURE"] is True
    with app.test_client() as client:
        response = client.get("/", base_url="https://unicare.example.test")
        assert response.headers["Strict-Transport-Security"].startswith("max-age=")
    with app.app_context():
        db.session.remove()
        db.drop_all()
        for engine in db.engines.values():
            engine.dispose()


def test_sensitive_account_responses_are_not_cached(client):
    login(client, "student")

    account_response = client.get("/account")
    export_response = client.get("/account/export")

    for response in (account_response, export_response):
        assert response.headers["Cache-Control"] == "no-store"
        assert response.headers["Pragma"] == "no-cache"
        assert response.headers["Referrer-Policy"] == "no-referrer"


def test_concurrent_audit_writes_remain_chain_valid(tmp_path):
    app = create_app(
        {
            "ENVIRONMENT": "development",
            "TESTING": True,
            "WTF_CSRF_ENABLED": False,
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path / 'app.db'}",
            "SQLALCHEMY_BINDS": {
                "audit": f"sqlite:///{tmp_path / 'audit.db'}",
            },
            "RATELIMIT_STORAGE_URI": "memory://",
            "SECRET_KEY": "audit-concurrency-secret",
            "ENCRYPTION_KEY": "audit-concurrency-encryption",
        }
    )

    def write_audit_entry(index):
        with app.app_context(), app.test_request_context(
            "/", environ_base={"REMOTE_ADDR": "127.0.0.1"}
        ):
            try:
                from app.audit import record_audit

                record_audit(1, "CONCURRENT_TEST", "User", 1, f"ENTRY_{index}")
                db.session.commit()
            finally:
                db.session.remove()

    with ThreadPoolExecutor(max_workers=4) as executor:
        list(executor.map(write_audit_entry, range(12)))

    with app.app_context():
        from app.audit import verify_audit_chain

        assert AuditLog.query.filter_by(action="CONCURRENT_TEST").count() == 12
        assert verify_audit_chain()
        db.session.remove()
        for engine in db.engines.values():
            engine.dispose()


def test_html_report_uses_page_limited_sql_query(client, app):
    with app.app_context():
        student_id = User.query.filter_by(username="student").one().id
        db.session.add_all(
            [
                SupportCase(
                    student_id=student_id,
                    category="Academic",
                    description=f"SQL report page case {index}",
                )
                for index in range(11)
            ]
        )
        db.session.commit()

    statements = []
    with app.app_context():
        engine = db.engine

    def capture_statement(
        _connection, _cursor, statement, _parameters, _context, _executemany
    ):
        statements.append(statement.lower())

    event.listen(engine, "before_cursor_execute", capture_statement)
    try:
        login(client, "admin")
        response = client.get("/admin/reports?page=2")
    finally:
        event.remove(engine, "before_cursor_execute", capture_statement)

    assert response.status_code == 200
    assert any(
        "support_case" in statement and "limit" in statement
        for statement in statements
    )


def test_production_dependencies_exclude_development_packages():
    runtime = Path("requirements.txt").read_text(encoding="utf-8")
    development = Path("requirements-dev.txt").read_text(encoding="utf-8")
    production = Path("requirements-prod.txt").read_text(encoding="utf-8")

    assert "pytest" not in runtime
    assert "playwright" not in runtime
    assert "pytest==" in development
    assert "playwright==" in development
    assert "gunicorn==" in production


def test_student_selects_category_before_writing_request(client):
    login(client, "student")
    response = client.get("/cases/new")
    assert response.status_code == 200
    assert b"Financial" in response.data
    assert b'name="description"' not in response.data

    response = client.get("/cases/new?category=Financial")
    assert response.status_code == 200
    assert b"Selected support area: <strong>Financial</strong>" in response.data
    assert b'name="description"' in response.data
    assert client.get("/cases/new?category=NotARealCategory").status_code == 400


def test_invalid_login_and_logout(client):
    response = client.post(
        "/login",
        data={
            "username": "student",
            "password": "incorrect-password",
        },
    )
    assert response.status_code == 200

    login(client, "student")
    response = client.post("/logout")
    assert response.status_code == 302
    response = client.get("/dashboard")
    assert response.status_code == 302
    assert response.location.startswith("/login?next=")


def test_five_failed_logins_lock_account_and_success_resets_session_state(client, app):
    for _ in range(5):
        response = client.post(
            "/login",
            data={"username": "student", "password": "incorrect-password"},
        )
        assert response.status_code == 200

    with app.app_context():
        student = User.query.filter_by(username="student").one()
        assert student.failed_login_attempts == 5
        assert student.locked_until is not None

    response = client.post(
        "/login",
        data={"username": "student", "password": "StudentPass123!"},
        environ_base={"REMOTE_ADDR": "192.0.2.10"},
    )
    assert response.status_code == 200

    with app.app_context():
        student = User.query.filter_by(username="student").one()
        student.locked_until = datetime.now(timezone.utc).replace(tzinfo=None)
        db.session.commit()

    response = client.post(
        "/login",
        data={"username": "student", "password": "StudentPass123!"},
        environ_base={"REMOTE_ADDR": "192.0.2.11"},
    )
    assert response.status_code == 302
    with client.session_transaction() as session:
        assert session.permanent
    with app.app_context():
        student = User.query.filter_by(username="student").one()
        assert student.failed_login_attempts == 0
        assert student.locked_until is None
    assert app.config["PERMANENT_SESSION_LIFETIME"].total_seconds() == 15 * 60


def test_totp_enrollment_encrypts_secret_and_recovery_codes_are_one_time(client, app):
    login(client, "student")
    response = client.post(
        "/account/mfa/setup",
        data={"current_password": "StudentPass123!"},
    )
    assert response.status_code == 302
    with app.app_context():
        student = User.query.filter_by(username="student").one()
        secret = student.mfa_secret
        assert secret
        assert not student.mfa_enabled
        stored_secret = db.session.execute(
            db.text('SELECT mfa_secret FROM "user" WHERE username = "student"')
        ).scalar_one()
        assert stored_secret != secret

    response = client.post(
        "/account/mfa/confirm",
        data={"mfa_code": pyotp.TOTP(secret).now()},
    )
    assert response.status_code == 200
    assert b"Save these recovery codes now." in response.data
    recovery_codes = re.findall(rb"<li><code>([A-F0-9]{16})</code></li>", response.data)
    assert len(recovery_codes) == 10
    recovery_code = recovery_codes[0].decode("ascii")

    with app.app_context():
        student = User.query.filter_by(username="student").one()
        assert student.mfa_enabled
        assert MFARecoveryCode.query.filter_by(user_id=student.id).count() == 10
        assert recovery_code not in [
            row.code_hash
            for row in MFARecoveryCode.query.filter_by(user_id=student.id).all()
        ]

    client.post("/logout")
    response = client.post(
        "/login",
        data={
            "username": "student",
            "password": "StudentPass123!",
        },
    )
    assert response.status_code == 200
    assert b"Invalid username, password or account type." in response.data

    response = client.post(
        "/login",
        data={
            "username": "student",
            "password": "StudentPass123!",
            "mfa_code": recovery_code,
        },
    )
    assert response.status_code == 302
    with app.app_context():
        student = User.query.filter_by(username="student").one()
        assert MFARecoveryCode.query.filter_by(user_id=student.id).count() == 9

    client.post("/logout")
    response = client.post(
        "/login",
        data={
            "username": "student",
            "password": "StudentPass123!",
            "mfa_code": recovery_code,
        },
    )
    assert response.status_code == 200
    assert b"Invalid username, password or account type." in response.data


def test_totp_codes_cannot_be_replayed(app):
    from app.auth import _matching_totp_counter

    with app.app_context():
        student = User.query.filter_by(username="student").one()
        student.mfa_secret = pyotp.random_base32()
        code = pyotp.TOTP(student.mfa_secret).now()
        counter = _matching_totp_counter(student, code)
        assert counter is not None
        student.mfa_last_counter = counter
        assert _matching_totp_counter(student, code) is None


def test_totp_login_verifies_and_rejects_replayed_codes(client, app):
    with app.app_context():
        student = User.query.filter_by(username="student").one()
        student.mfa_secret = pyotp.random_base32()
        student.mfa_enabled = True
        student.mfa_last_counter = -1
        secret = student.mfa_secret
        db.session.commit()
        totp = pyotp.TOTP(secret)
        code = totp.generate_otp(totp.timecode(datetime.now(timezone.utc)) + 1)

    response = client.post(
        "/login",
        data={
            "username": "student",
            "password": "StudentPass123!",
            "mfa_code": code,
        },
    )
    assert response.status_code == 302
    with app.app_context():
        student = User.query.filter_by(username="student").one()
        assert student.mfa_last_counter > -1

    client.post("/logout")
    response = client.post(
        "/login",
        data={
            "username": "student",
            "password": "StudentPass123!",
            "mfa_code": code,
        },
    )
    assert response.status_code == 200
    assert b"Invalid username, password or account type." in response.data


def test_required_mfa_blocks_routes_until_enrollment_is_verified(client, app):
    app.config["MFA_REQUIRED"] = True
    response = login(client, "student")
    assert response.status_code == 302
    assert response.location.endswith("/account")
    assert client.get("/dashboard").location.endswith("/account")

    response = client.post(
        "/account/mfa/setup",
        data={"current_password": "StudentPass123!"},
    )
    assert response.status_code == 302
    with app.app_context():
        secret = User.query.filter_by(username="student").one().mfa_secret
    response = client.post(
        "/account/mfa/confirm",
        data={"mfa_code": pyotp.TOTP(secret).now()},
    )
    assert response.status_code == 200
    assert b"cannot be disabled" in response.data
    assert client.get("/dashboard").status_code == 200
    assert client.post(
        "/account/mfa/disable",
        data={
            "current_password": "StudentPass123!",
            "mfa_code": pyotp.TOTP(secret).now(),
        },
    ).status_code == 403


def test_login_and_registration_limits_repeated_posts(client):
    login_responses = [
        client.post("/login", data={"username": "missing", "password": "wrong"})
        for _ in range(6)
    ]
    assert [response.status_code for response in login_responses] == [
        200,
        200,
        200,
        200,
        200,
        429,
    ]

    registration_responses = [client.post("/register", data={}) for _ in range(4)]
    assert [response.status_code for response in registration_responses] == [
        200,
        200,
        200,
        429,
    ]


def test_request_body_size_is_bounded(client):
    response = client.post(
        "/login",
        data=b"x" * (1024 * 1024 + 1),
        content_type="application/x-www-form-urlencoded",
    )
    assert response.status_code == 413


def test_csrf_rejects_post_without_token():
    csrf_app = create_app(
        {
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
            "SQLALCHEMY_BINDS": {"audit": "sqlite:///:memory:"},
            "RATELIMIT_STORAGE_URI": "memory://",
            "SECRET_KEY": "csrf-test-secret",
            "ENCRYPTION_KEY": "csrf-test-encryption-key",
            "WTF_CSRF_ENABLED": True,
        }
    )
    try:
        response = csrf_app.test_client().post(
            "/login",
            data={
                "username": "student",
                "password": "StudentPass123!",
            },
        )
        assert response.status_code == 400
    finally:
        with csrf_app.app_context():
            db.session.remove()
            db.drop_all()
            for engine in db.engines.values():
                engine.dispose()


def test_app_requires_secret_keys(monkeypatch):
    monkeypatch.delenv("SECRET_KEY", raising=False)
    monkeypatch.delenv("ENCRYPTION_KEY", raising=False)
    with pytest.raises(RuntimeError, match="Configure SECRET_KEY and ENCRYPTION_KEY"):
        create_app({"SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:"})


def test_custom_database_requires_a_separate_audit_database(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("AUDIT_DATABASE_URL", raising=False)
    with pytest.raises(RuntimeError, match="Set AUDIT_DATABASE_URL"):
        create_app(
            {
                "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
                "SECRET_KEY": "test-secret",
                "ENCRYPTION_KEY": "test-encryption-key",
            }
        )


def test_audit_database_cannot_share_the_application_database(tmp_path):
    database_path = tmp_path / "shared.db"
    database_uri = "sqlite:///" + database_path.as_posix()
    with pytest.raises(
        RuntimeError,
        match="AUDIT_DATABASE_URL must point to a separate",
    ):
        create_app(
            {
                "SQLALCHEMY_DATABASE_URI": database_uri,
                "SQLALCHEMY_BINDS": {"audit": database_uri},
                "SECRET_KEY": "test-secret",
                "ENCRYPTION_KEY": "test-encryption-key",
            }
        )
    assert not database_path.exists()


def test_student_can_register_and_sign_in(client, app):
    response = client.post(
        "/register",
        data={
            "first_name": "New",
            "surname": "Student",
            "student_id": "U456",
            "course": "Nursing",
            "study_level": "Undergraduate",
            "phone_number": "0113 555 0100",
            "email": "new.student@example.com",
            "username": "new.student",
            "password": "NewStudentPass123!",
            "confirm_password": "NewStudentPass123!",
        },
    )
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/login")

    with app.app_context():
        user = User.query.filter_by(username="new.student").one()
        assert user.role == "student"
        assert user.first_name == "New"
        assert user.surname == "Student"
        assert user.full_name == "New Student"
        assert user.phone_number == "0113 555 0100"
        assert user.study_level == "Undergraduate"
        assert user.check_password("NewStudentPass123!")
        assert user.password_hash != "NewStudentPass123!"
        assert user.is_active
        assert user.is_approved

    response = client.post(
        "/login",
        data={
            "username": "new.student",
            "password": "NewStudentPass123!",
        },
    )
    assert response.status_code == 302


def test_staff_registration_waits_for_admin_approval_before_login(client, app):
    response = client.post(
        "/register",
        data={
            "role": "staff",
            "first_name": "New",
            "surname": "Supporter",
            "email": "new.staff@example.com",
            "username": "new.staff",
            "password": "NewStaffPass123!",
            "confirm_password": "NewStaffPass123!",
        },
    )
    assert response.status_code == 302
    assert response.location.endswith("/login?role=staff")

    with app.app_context():
        applicant = User.query.filter_by(username="new.staff").one()
        applicant_id = applicant.id
        assert applicant.role == "staff"
        assert not applicant.is_active
        assert not applicant.is_approved
        assert applicant.student_id is None

    response = client.post(
        "/login",
        data={
            "role": "staff",
            "username": "new.staff",
            "password": "NewStaffPass123!",
        },
    )
    assert response.status_code == 200
    assert b"Your account is awaiting administrator approval." in response.data

    login(client, "admin")
    response = client.post(
        f"/admin/users/{applicant_id}/toggle",
        follow_redirects=True,
    )
    assert response.status_code == 200
    assert b"approved and activated" in response.data
    with app.app_context():
        applicant = db.session.get(User, applicant_id)
        assert applicant.is_active
        assert applicant.is_approved
        assert AuditLog.query.filter_by(
            action="STAFF_ACCOUNT_APPROVED",
            target_id=applicant_id,
        ).count() == 1

    client.post("/logout")
    response = client.post(
        "/login",
        data={
            "role": "staff",
            "username": "new.staff",
            "password": "NewStaffPass123!",
        },
    )
    assert response.status_code == 302
    assert client.get("/dashboard").status_code == 200


def test_privileged_registration_rejects_password_confirmation_mismatch(client, app):
    response = client.post(
        "/register",
        data={
            "role": "staff",
            "first_name": "Mismatch",
            "surname": "Applicant",
            "email": "mismatch.staff@example.com",
            "username": "mismatch.staff",
            "password": "ValidStaffPass123!",
            "confirm_password": "DifferentStaffPass123!",
        },
        follow_redirects=True,
    )
    assert response.status_code == 200
    assert b"Password and confirmation do not match." in response.data
    with app.app_context():
        assert User.query.filter_by(username="mismatch.staff").first() is None


def test_student_password_change_and_private_data_export(client, app):
    login(client, "student")
    client.post(
        "/cases/new",
        data={
            "category": "Academic",
            "description": "I need advice about my upcoming assessment.",
            "consent_to_share": "yes",
        },
    )
    with app.app_context():
        case = SupportCase.query.one()
        case_id = case.id
        other_student = User(
            username="other.student",
            full_name="Other Student",
            email="other.student@example.com",
            role="student",
        )
        other_student.set_password("OtherStudentPass123!")
        db.session.add(other_student)
        db.session.flush()
        db.session.add(
            SupportCase(
                student_id=other_student.id,
                category="Financial",
                description="Another student's private request.",
                status="New",
            )
        )
        db.session.add(
            CaseNote(
                case_id=case_id,
                author_id=User.query.filter_by(username="staff").one().id,
                note="Staff-only note excluded from the student export.",
            )
        )
        db.session.commit()

    client.post(
        f"/cases/{case_id}/messages",
        data={"message": "Please tell me about the support options."},
    )
    response = client.get("/account/export")
    assert response.status_code == 200
    assert response.mimetype == "application/json"
    assert "attachment;" in response.headers["Content-Disposition"]
    exported = json.loads(response.get_data(as_text=True))
    assert exported["profile"]["username"] == "student"
    assert len(exported["support_cases"]) == 1
    assert exported["support_cases"][0]["id"] == case_id
    assert exported["support_cases"][0]["consent_to_share"]
    assert exported["support_cases"][0]["messages"][0]["message"] == (
        "Please tell me about the support options."
    )
    export_text = json.dumps(exported)
    assert "Staff-only note excluded" not in export_text
    assert "Another student's private request" not in export_text
    assert "password_hash" not in exported["profile"]

    response = client.post(
        "/account/password",
        data={
            "current_password": "wrong-current-password",
            "new_password": "NewStudentPass123!",
            "confirm_password": "NewStudentPass123!",
        },
    )
    assert response.status_code == 302
    with app.app_context():
        assert User.query.filter_by(username="student").one().check_password(
            "StudentPass123!"
        )

    response = client.post(
        "/account/password",
        data={
            "current_password": "StudentPass123!",
            "new_password": "NewStudentPass123!",
            "confirm_password": "NewStudentPass123!",
        },
    )
    assert response.status_code == 302
    assert response.location.endswith("/login")
    assert client.get("/dashboard").status_code == 302
    with app.app_context():
        student = User.query.filter_by(username="student").one()
        assert student.check_password("NewStudentPass123!")
        assert AuditLog.query.filter_by(
            action="ACCOUNT_DATA_EXPORTED",
            actor_id=student.id,
        ).count() == 1
        assert AuditLog.query.filter_by(
            action="PASSWORD_CHANGED",
            actor_id=student.id,
        ).count() == 1


def test_password_reset_request_is_generic_and_emails_single_use_link(
    client, app, monkeypatch
):
    sent_emails = []
    monkeypatch.setattr(
        "app.auth._send_password_reset_email",
        lambda recipient, reset_url: sent_emails.append((recipient, reset_url)),
    )
    app.config["PASSWORD_RESET_BASE_URL"] = "http://localhost:5000"

    response = client.post(
        "/forgot-password",
        data={"email": "STUDENT@example.com"},
        follow_redirects=True,
    )
    generic_message = (
        b"If an active account uses that email address and email delivery is configured, a reset link "
        b"will arrive shortly."
    )
    assert generic_message in response.data
    assert len(sent_emails) == 1
    assert sent_emails[0][0] == "student@example.com"
    token = urlparse(sent_emails[0][1]).path.rsplit("/", 1)[-1]
    with app.app_context():
        reset_token = PasswordResetToken.query.one()
        assert reset_token.token_hash != token
        assert reset_token.token_hash == hashlib.sha256(
            token.encode("utf-8")
        ).hexdigest()

    response = client.post(
        "/forgot-password",
        data={"email": "not-registered@example.com"},
        follow_redirects=True,
    )
    assert generic_message in response.data
    assert len(sent_emails) == 1


def test_password_reset_consumes_link_and_revokes_existing_sessions(
    client, app, monkeypatch
):
    sent_emails = []
    monkeypatch.setattr(
        "app.auth._send_password_reset_email",
        lambda recipient, reset_url: sent_emails.append(reset_url),
    )
    login(client, "student")
    client.post("/forgot-password", data={"email": "student@example.com"})
    token = urlparse(sent_emails[0]).path.rsplit("/", 1)[-1]
    response = client.get(f"/reset-password/{token}")
    assert response.status_code == 200
    assert b"Reset your password" in response.data
    assert response.headers["Cache-Control"] == "no-store"
    assert response.headers["Referrer-Policy"] == "no-referrer"

    response = client.post(
        f"/reset-password/{token}",
        data={
            "password": "ReplacementPass123!",
            "confirm_password": "ReplacementPass123!",
        },
    )
    assert response.status_code == 302
    assert response.location.endswith("/login")
    assert client.get("/dashboard").status_code == 302
    with app.app_context():
        student = User.query.filter_by(username="student").one()
        assert student.check_password("ReplacementPass123!")
        assert not PasswordResetToken.query.filter_by(user_id=student.id).count()
        assert AuditLog.query.filter_by(
            action="PASSWORD_RESET",
            actor_id=student.id,
        ).count() == 1
    assert client.get(f"/reset-password/{token}").status_code == 400


def test_password_reset_rejects_expired_link(client, app):
    token = "expired-reset-token"
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    with app.app_context():
        student = User.query.filter_by(username="student").one()
        db.session.add(
            PasswordResetToken(
                user_id=student.id,
                token_hash=hashlib.sha256(token.encode("utf-8")).hexdigest(),
                created_at=now - timedelta(minutes=31),
                expires_at=now - timedelta(minutes=1),
            )
        )
        db.session.commit()

    assert client.get(f"/reset-password/{token}").status_code == 400


def test_registration_rejects_invalid_input(client, app):
    response = client.post(
        "/register",
        data={
            "full_name": "Invalid Student",
            "student_id": "U789",
            "course": "Nursing",
            "email": "not-an-email",
            "username": "x",
            "password": "short",
        },
    )
    assert response.status_code == 200
    with app.app_context():
        assert User.query.filter_by(student_id="U789").first() is None


def test_registration_rejects_duplicate_student_id(client, app):
    response = client.post(
        "/register",
        data={
            "full_name": "Another Student",
            "student_id": "U123",
            "course": "Nursing",
            "email": "another@example.com",
            "username": "another.student",
            "password": "AnotherStudentPass123!",
        },
    )
    assert response.status_code == 200
    with app.app_context():
        assert User.query.filter_by(username="another.student").first() is None


def test_student_can_create_case(client, app):
    login(client, "student")
    response = client.post(
        "/cases/new",
        data={
            "category": "Academic",
            "description": "I need support with my upcoming assessment and study plan.",
        },
        follow_redirects=True,
    )
    assert response.status_code == 200
    with app.app_context():
        assert SupportCase.query.count() == 1
        stored_description = db.session.execute(
            db.text("SELECT description FROM support_case")
        ).scalar_one()
        assert (
            stored_description
            != "I need support with my upcoming assessment and study plan."
        )
        assert (
            SupportCase.query.one().description
            == "I need support with my upcoming assessment and study plan."
        )


@pytest.mark.parametrize("decision", ("approve", "reject"))
def test_admin_registration_waits_for_existing_admin_decision(
    client, app, decision
):
    username = f"admin.applicant.{decision}"
    email = f"{username}@example.com"
    password = "AdminApplicantPass123!"
    response = client.post(
        "/register",
        data={
            "role": "administrator",
            "first_name": "New",
            "surname": "Administrator",
            "email": email,
            "username": username,
            "password": password,
            "confirm_password": password,
        },
    )
    assert response.status_code == 302
    assert response.location.endswith("/login?role=administrator")

    with app.app_context():
        applicant = User.query.filter_by(username=username).one()
        applicant_id = applicant.id
        assert applicant.role == "administrator"
        assert not applicant.is_active
        assert not applicant.is_approved
        assert applicant.student_id is None

    response = client.post(
        "/login",
        data={
            "role": "administrator",
            "username": username,
            "password": "WrongApplicantPass123!",
        },
    )
    assert response.status_code == 200
    assert b"Invalid username, password or account type." in response.data
    assert b"awaiting administrator approval" not in response.data

    response = client.post(
        "/login",
        data={
            "role": "administrator",
            "username": username,
            "password": password,
        },
    )
    assert response.status_code == 200
    assert b"Your account is awaiting administrator approval." in response.data
    assert client.get("/admin/").status_code == 401

    with app.app_context():
        applicant = User.query.filter_by(username=username).one()
        assert applicant.failed_login_attempts == 0

    login(client, "admin")
    response = client.get("/admin/")
    assert b"<strong>1</strong><span>Admin pending</span>" in response.data
    response = client.get("/admin/users?status=pending&role=administrator")
    assert response.status_code == 200
    assert username.encode() in response.data
    assert b"Administrator applicant" in response.data
    assert b"Approve administrator" in response.data

    if decision == "approve":
        response = client.post(
            f"/admin/users/{applicant_id}/toggle",
            follow_redirects=True,
        )
        assert b"Administrator application approved and activated." in response.data
        with app.app_context():
            applicant = db.session.get(User, applicant_id)
            assert applicant.is_active
            assert applicant.is_approved
            assert AuditLog.query.filter_by(
                action="ADMIN_APPLICATION_APPROVED",
                target_id=applicant_id,
            ).count() == 1

        client.post("/logout")
        response = client.post(
            "/login",
            data={
                "role": "administrator",
                "username": username,
                "password": password,
            },
        )
        assert response.status_code == 302
        assert response.location.endswith("/admin/")
    else:
        response = client.post(
            f"/admin/users/{applicant_id}/reject",
            follow_redirects=True,
        )
        assert b"Administrator application rejected and removed." in response.data
        with app.app_context():
            assert db.session.get(User, applicant_id) is None
            assert AuditLog.query.filter_by(
                action="ADMIN_APPLICATION_REJECTED",
                target_id=applicant_id,
            ).count() == 1


def test_sqlite_foreign_keys_reject_orphan_case_notes(app):
    with app.app_context():
        db.session.add(CaseNote(case_id=999, note="This note has no case."))
        with pytest.raises(IntegrityError):
            db.session.commit()
        db.session.rollback()


def test_versioned_migration_preserves_legacy_records(app, tmp_path):
    legacy_path = tmp_path / "legacy.db"
    now = datetime.now(timezone.utc).isoformat()
    with app.app_context():
        encrypted_description = EncryptedText().process_bind_param(
            "Legacy case description retained after migration.", None
        )
        encrypted_note = EncryptedText().process_bind_param(
            "Legacy internal note retained after migration.", None
        )

    with closing(sqlite3.connect(legacy_path)) as connection:
        connection.executescript("""
            CREATE TABLE "user" (
                id INTEGER PRIMARY KEY,
                username VARCHAR(100) NOT NULL UNIQUE,
                full_name VARCHAR(150) NOT NULL,
                email VARCHAR(254) NOT NULL UNIQUE,
                password_hash VARCHAR(255) NOT NULL,
                role VARCHAR(20) NOT NULL,
                student_id VARCHAR(20) UNIQUE,
                course VARCHAR(150),
                is_active BOOLEAN NOT NULL,
                created_at DATETIME NOT NULL
            );
            CREATE TABLE support_case (
                id INTEGER PRIMARY KEY,
                student_id INTEGER NOT NULL,
                category VARCHAR(30) NOT NULL,
                description TEXT NOT NULL,
                status VARCHAR(30) NOT NULL,
                assigned_to_id INTEGER,
                internal_notes TEXT,
                submission_date DATETIME NOT NULL,
                last_updated DATETIME NOT NULL
            );
            CREATE TABLE audit_log (
                id INTEGER PRIMARY KEY,
                actor_id INTEGER,
                action VARCHAR(100) NOT NULL,
                target_type VARCHAR(50) NOT NULL,
                target_id INTEGER,
                details TEXT,
                created_at DATETIME NOT NULL,
                ip_address VARCHAR(45)
            );
            """)
        connection.execute(
            'INSERT INTO "user" VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
            (
                1,
                "legacy.student",
                "Asha Student",
                "asha@example.com",
                "hash",
                "student",
                "U100",
                "Computing",
                1,
                now,
            ),
        )
        connection.execute(
            'INSERT INTO "user" VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
            (
                2,
                "legacy.staff",
                "Sam Support",
                "sam@example.com",
                "hash",
                "staff",
                None,
                None,
                1,
                now,
            ),
        )
        connection.execute(
            "INSERT INTO support_case VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                1,
                1,
                "Academic",
                encrypted_description,
                "In Progress",
                2,
                encrypted_note,
                now,
                now,
            ),
        )
        connection.executemany(
            "INSERT INTO audit_log VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (1, 1, "CASE_CREATED", "SupportCase", 1, None, now, None),
                (2, 2, "CASE_CLAIMED", "SupportCase", 1, None, now, None),
                (
                    3,
                    2,
                    "CASE_UPDATED",
                    "SupportCase",
                    1,
                    "Status changed to In Progress",
                    now,
                    None,
                ),
            ],
        )
        connection.commit()

    database_uri = "sqlite:///" + str(legacy_path).replace("\\", "\\\\")
    audit_uri = "sqlite:///" + (tmp_path / "audit.db").as_posix()
    migrated_app = create_app(
        {
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": database_uri,
            "SQLALCHEMY_BINDS": {"audit": audit_uri},
            "RATELIMIT_STORAGE_URI": "memory://",
            "SECRET_KEY": "migration-test-secret",
            "ENCRYPTION_KEY": app.config["ENCRYPTION_KEY"],
            "WTF_CSRF_ENABLED": False,
        }
    )
    try:
        with migrated_app.app_context():
            student = User.query.filter_by(username="legacy.student").one()
            staff = User.query.filter_by(username="legacy.staff").one()
            case = SupportCase.query.one()
            assert student.is_approved
            assert staff.is_approved
            assert (student.first_name, student.surname) == ("Asha", "Student")
            assert student.full_name == "Asha Student"
            assert (
                case.description == "Legacy case description retained after migration."
            )
            assert (
                CaseNote.query.one().note
                == "Legacy internal note retained after migration."
            )
            assert CaseHistory.query.filter_by(case_id=case.id).count() == 3
            assert (
                CaseAssignment.query.filter_by(
                    case_id=case.id, action="assigned", staff_id=2
                ).count()
                == 1
            )
            assert AuditLog.query.count() == 3
            from app.audit import verify_audit_chain

            assert verify_audit_chain()
            assert "audit_log" not in inspect(db.engine).get_table_names()
            assert "audit_log" in inspect(db.engines["audit"]).get_table_names()
            assert {
                "staff_case_outcomes",
                "case_satisfaction_ratings",
            } <= set(inspect(db.engine).get_table_names())
            columns = {
                row[1]
                for row in db.session.execute(db.text('PRAGMA table_info("user")'))
            }
            case_columns = {
                row[1]
                for row in db.session.execute(
                    db.text("PRAGMA table_info(support_case)")
                )
            }
            assert "full_name" not in columns
            assert {
                "first_name",
                "surname",
                "phone_number",
                "study_level",
                "failed_login_attempts",
                "locked_until",
                "session_version",
                "mfa_secret",
                "mfa_enabled",
                "mfa_last_counter",
                "is_approved",
                "department_id",
            } <= columns
            assert "internal_notes" not in case_columns
            assert {
                "admin_review_requested",
                "admin_review_reason",
            } <= case_columns

            from app.migrations import upgrade_schema

            assert upgrade_schema(db.engine) is None
            assert CaseHistory.query.count() == 3
            assert CaseNote.query.count() == 1

        assert list(tmp_path.glob("legacy.before-schema-v6.*.db"))
        assert list(tmp_path.glob("legacy.before-audit-separation.*.db"))
        assert list(tmp_path.glob("audit.before-audit-hash-chain.*.db"))
    finally:
        with migrated_app.app_context():
            db.session.remove()
            for engine in db.engines.values():
                engine.dispose()


def test_admin_can_create_department_and_scope_staff_case_queue(client, app):
    with app.app_context():
        student = User.query.filter_by(username="student").one()
        staff = User.query.filter_by(username="staff").one()
        cases = [
            SupportCase(
                student_id=student.id,
                category=category,
                description=f"A test request for {category.lower()} support.",
            )
            for category in ("Academic", "Wellbeing")
        ]
        db.session.add_all(cases)
        db.session.commit()
        academic_case_id, wellbeing_case_id = [case.id for case in cases]
        staff_id = staff.id

    login(client, "admin")
    response = client.post(
        "/admin/departments",
        data={"name": "Wellbeing Support", "description": "Wellbeing requests"},
        follow_redirects=True,
    )
    assert response.status_code == 200
    with app.app_context():
        department = SupportDepartment.query.filter_by(
            name="Wellbeing Support"
        ).one()
        department_id = department.id

    response = client.post(
        f"/admin/departments/{department_id}",
        data={
            "name": "Wellbeing Support",
            "description": "Wellbeing requests",
            "is_active": "yes",
            "categories": ["Wellbeing"],
            "staff_ids": [str(staff_id)],
        },
        follow_redirects=True,
    )
    assert response.status_code == 200
    with app.app_context():
        staff = db.session.get(User, staff_id)
        assert staff.department_id == department_id
        assert [item.category for item in staff.department.categories] == [
            "Wellbeing"
        ]

    staff_client = app.test_client()
    login(staff_client, "staff")
    response = staff_client.get("/dashboard")
    assert response.status_code == 200
    assert f'href="/cases/{wellbeing_case_id}"'.encode() in response.data
    assert f'href="/cases/{academic_case_id}"'.encode() not in response.data
    assert staff_client.get(f"/cases/{academic_case_id}").status_code == 403
    assert staff_client.post(f"/cases/{academic_case_id}/claim").status_code == 403
    assert staff_client.get(f"/cases/{wellbeing_case_id}").status_code == 200
    assert staff_client.post(f"/cases/{wellbeing_case_id}/claim").status_code == 302


def test_missing_staff_department_relation_grants_no_unassigned_categories():
    from app.cases import _staff_department_categories

    user = SimpleNamespace(department_id=999, department=None)
    assert _staff_department_categories(user) == set()


def test_case_dashboard_search_and_date_filters(client):
    login(client, "student")
    client.post(
        "/cases/new",
        data={
            "category": "Academic",
            "description": "I need advice about my upcoming assessment.",
        },
    )
    client.post(
        "/cases/new",
        data={
            "category": "Financial",
            "description": "I need advice about a financial concern.",
        },
    )

    response = client.get(
        "/dashboard?q=Academic&category=Academic&status=New"
        "&from_date=2020-01-01&to_date=2100-01-01"
    )
    assert response.status_code == 200
    assert b"#1" in response.data
    assert b"#2" not in response.data
    assert b"Total cases" in response.data
    assert b"1" in response.data
    assert (
        client.get("/dashboard?from_date=2030-01-01&to_date=2020-01-01").status_code
        == 400
    )


def test_staff_can_search_authorised_cases(client):
    login(client, "student")
    client.post(
        "/cases/new",
        data={
            "category": "Academic",
            "description": "I need advice about my upcoming assessment.",
        },
    )
    client.post("/logout")
    login(client, "staff")
    response = client.get("/dashboard?q=Test%20Student&category=Academic&status=New")
    assert response.status_code == 200
    assert b"#1" in response.data
    assert b"Test Student" in response.data


def test_case_dashboard_paginates_stably_and_keeps_summary_counts(client, app):
    timestamp = datetime(2025, 1, 1, 12, 0)
    with app.app_context():
        student_id = User.query.filter_by(username="student").one().id
        statuses = ["New"] * 12 + ["In Progress"] * 6 + ["Closed"] * 5
        cases = [
            SupportCase(
                student_id=student_id,
                category="Academic",
                description=f"Pagination test case {index}.",
                status=status,
                last_updated=timestamp,
            )
            for index, status in enumerate(statuses)
        ]
        db.session.add_all(cases)
        db.session.commit()
        expected_ids = sorted((case.id for case in cases), reverse=True)

    login(client, "admin")
    responses = [
        client.get("/dashboard"),
        client.get("/dashboard?page=2"),
        client.get("/dashboard?page=3"),
    ]
    page_ids = [
        re.findall(rb"<td>#(\d+)</td>", response.data)
        for response in responses
    ]
    assert [len(ids) for ids in page_ids] == [10, 10, 3]
    assert [int(case_id) for ids in page_ids for case_id in ids] == expected_ids
    assert len({case_id for ids in page_ids for case_id in ids}) == 23

    for response in responses:
        assert re.search(
            rb'<span class="summary-label">Total cases</span>\s*<strong>23</strong>',
            response.data,
        )
        assert re.search(
            rb'<span class="summary-label">New</span>\s*<strong>12</strong>',
            response.data,
        )
        assert re.search(
            rb'<span class="summary-label">In progress</span>\s*<strong>6</strong>',
            response.data,
        )
        assert re.search(
            rb'<span class="summary-label">Closed</span>\s*<strong>5</strong>',
            response.data,
        )

    for invalid_page in ("invalid", "0", "-2"):
        response = client.get(f"/dashboard?page={invalid_page}")
        assert re.findall(rb"<td>#(\d+)</td>", response.data) == page_ids[0]

    out_of_range = client.get("/dashboard?page=999999999999999999999")
    assert out_of_range.status_code == 302
    assert "page=3" in out_of_range.headers["Location"]


def test_case_dashboard_pagination_preserves_filters(client, app):
    timestamp = datetime(2025, 2, 1, 12, 0)
    with app.app_context():
        student_id = User.query.filter_by(username="student").one().id
        matching_cases = [
            SupportCase(
                student_id=student_id,
                category="Academic",
                description=f"Filtered pagination test case {index}.",
                status="New",
                priority="High",
                submission_date=timestamp,
                last_updated=timestamp,
            )
            for index in range(11)
        ]
        nonmatching_case = SupportCase(
            student_id=student_id,
            category="Academic",
            description="This case has a different priority.",
            status="New",
            priority="Normal",
            submission_date=timestamp,
            last_updated=timestamp,
        )
        db.session.add_all([*matching_cases, nonmatching_case])
        db.session.commit()
        expected_ids = sorted(
            (case.id for case in matching_cases), reverse=True
        )
        nonmatching_id = nonmatching_case.id

    login(client, "admin")
    filter_query = (
        "q=Academic&category=Academic&status=New&priority=High"
        "&from_date=2025-02-01&to_date=2025-02-01"
    )
    first_page = client.get(f"/dashboard?{filter_query}")
    next_link = re.search(rb'rel="next" href="([^"]+)"', first_page.data)
    assert next_link is not None
    next_url = next_link.group(1).decode().replace("&amp;", "&")
    parsed_next_url = urlparse(next_url)
    next_query = parse_qs(parsed_next_url.query)
    assert next_query == {
        "category": ["Academic"],
        "from_date": ["2025-02-01"],
        "page": ["2"],
        "priority": ["High"],
        "q": ["Academic"],
        "status": ["New"],
        "to_date": ["2025-02-01"],
    }

    second_page = client.get(f"{parsed_next_url.path}?{parsed_next_url.query}")
    assert re.findall(rb"<td>#(\d+)</td>", first_page.data) == [
        str(case_id).encode() for case_id in expected_ids[:10]
    ]
    assert re.findall(rb"<td>#(\d+)</td>", second_page.data) == [
        str(case_id).encode() for case_id in expected_ids[10:]
    ]
    assert f"#{nonmatching_id}".encode() not in first_page.data
    assert f"#{nonmatching_id}".encode() not in second_page.data
    assert b"11 cases found. Showing 1 to 10 on this page." in first_page.data
    assert b"11 cases found. Showing 11 to 11 on this page." in second_page.data
    for response in (first_page, second_page):
        assert re.search(
            rb'<span class="summary-label">Total cases</span>\s*<strong>12</strong>',
            response.data,
        )


def test_student_dashboard_pagination_cannot_show_other_students_cases(client, app):
    timestamp = datetime(2025, 3, 1, 12, 0)
    with app.app_context():
        student_id = User.query.filter_by(username="student").one().id
        other_student = User(
            username="other.student",
            first_name="Other",
            surname="Student",
            email="other.student@example.com",
            role="student",
            student_id="OTHER-001",
        )
        other_student.set_password("OtherStudentPass123!")
        db.session.add(other_student)
        db.session.flush()
        own_cases = [
            SupportCase(
                student_id=student_id,
                category="Academic",
                description=f"Own pagination case {index}.",
                last_updated=timestamp,
            )
            for index in range(11)
        ]
        other_cases = [
            SupportCase(
                student_id=other_student.id,
                category="Academic",
                description=f"Other pagination case {index}.",
                last_updated=timestamp,
            )
            for index in range(12)
        ]
        db.session.add_all([*own_cases, *other_cases])
        db.session.commit()
        expected_second_page_id = min(case.id for case in own_cases)
        other_case_ids = {case.id for case in other_cases}

    login(client, "student")
    response = client.get("/dashboard?page=2")
    displayed_ids = {
        int(case_id) for case_id in re.findall(rb"<td>#(\d+)</td>", response.data)
    }
    assert displayed_ids == {expected_second_page_id}
    assert displayed_ids.isdisjoint(other_case_ids)
    assert b"11 cases found. Showing 11 to 11 on this page." in response.data
    assert re.search(
        rb'<span class="summary-label">Total cases</span>\s*<strong>11</strong>',
        response.data,
    )


def test_staff_dashboard_pagination_preserves_department_and_assignment_scope(
    client, app
):
    timestamp = datetime(2025, 4, 1, 12, 0)
    with app.app_context():
        staff = User.query.filter_by(username="staff").one()
        other_staff = User(
            username="other.staff",
            first_name="Other",
            surname="Staff",
            email="other.staff@example.com",
            role="staff",
        )
        other_staff.set_password("OtherStaffPass123!")
        department = SupportDepartment(
            name="Pagination Wellbeing Support",
            description="Pagination access test department.",
        )
        db.session.add_all([other_staff, department])
        db.session.flush()
        db.session.add(
            DepartmentCategory(
                department_id=department.id,
                category="Wellbeing",
            )
        )
        staff.department_id = department.id

        allowed_cases = [
            SupportCase(
                student_id=User.query.filter_by(username="student").one().id,
                category="Wellbeing",
                description=f"Unassigned wellbeing case {index}.",
                last_updated=timestamp,
            )
            for index in range(10)
        ]
        allowed_cases.append(
            SupportCase(
                student_id=User.query.filter_by(username="student").one().id,
                category="Academic",
                description="Assigned case remains accessible outside the department.",
                assigned_to_id=staff.id,
                last_updated=timestamp,
            )
        )
        unauthorized_cases = [
            SupportCase(
                student_id=User.query.filter_by(username="student").one().id,
                category="Academic",
                description=f"Out-of-department case {index}.",
                last_updated=timestamp,
            )
            for index in range(11)
        ]
        unauthorized_cases.extend(
            SupportCase(
                student_id=User.query.filter_by(username="student").one().id,
                category="Wellbeing",
                description=f"Assigned-to-other case {index}.",
                assigned_to_id=other_staff.id,
                last_updated=timestamp,
            )
            for index in range(11)
        )
        unauthorized_cases.extend(
            SupportCase(
                student_id=User.query.filter_by(username="student").one().id,
                category="Wellbeing",
                description=f"Withdrawn case {index}.",
                status="Withdrawn",
                last_updated=timestamp,
            )
            for index in range(3)
        )
        db.session.add_all([*allowed_cases, *unauthorized_cases])
        db.session.commit()
        expected_ids = sorted(
            (case.id for case in allowed_cases), reverse=True
        )
        unauthorized_ids = {case.id for case in unauthorized_cases}

    login(client, "staff")
    first_page = client.get("/dashboard")
    second_page = client.get("/dashboard?page=2")
    first_ids = [
        int(case_id) for case_id in re.findall(rb"<td>#(\d+)</td>", first_page.data)
    ]
    second_ids = [
        int(case_id) for case_id in re.findall(rb"<td>#(\d+)</td>", second_page.data)
    ]
    assert first_ids == expected_ids[:10]
    assert second_ids == expected_ids[10:]
    assert not unauthorized_ids.intersection(first_ids + second_ids)
    for response in (first_page, second_page):
        assert re.search(
            rb'<span class="summary-label">Total cases</span>\s*<strong>11</strong>',
            response.data,
        )


def test_admin_overview_shows_live_metrics_and_recent_cases(client, app):
    with app.app_context():
        student = User.query.filter_by(username="student").one()
        db.session.add(
            SupportCase(
                student_id=student.id,
                category="Academic",
                description="I need advice about my upcoming assessment.",
                status="New",
            )
        )
        db.session.commit()

    response = login(client, "admin")
    assert response.status_code == 302
    assert response.location.endswith("/admin/")

    response = client.get("/admin/")

    assert response.status_code == 200
    assert b"Admin overview" in response.data
    assert re.search(
        rb'<span class="summary-label">Total cases</span>\s*<strong>1</strong>',
        response.data,
    )
    assert re.search(
        rb'<span class="summary-label">New requests</span>\s*<strong>1</strong>',
        response.data,
    )
    assert b"Recently updated cases" in response.data
    assert b"Test Student" in response.data
    assert b"Audit log" in response.data
    assert b"Administrator workflow" in response.data
    assert b"Direct case handling" in response.data
    assert b"Approve staff and administrator access" in response.data
    assert b"Resolve staff escalations" in response.data
    assert b"Protect accountability" in response.data
    assert b'href="/admin/users?status=pending"' in response.data

    client.post("/logout")
    login(client, "student")
    assert client.get("/admin/").status_code == 403


def test_admin_system_status_is_read_only_and_hides_secrets(client, app):
    app.config.update(
        MAIL_SERVER="smtp.example.test",
        MAIL_DEFAULT_SENDER="unicare@example.test",
        MAIL_USERNAME="smtp-user",
        MAIL_PASSWORD="smtp-test-password",
    )
    login(client, "admin")
    response = client.get("/admin/system-status")
    assert response.status_code == 200
    assert b"System and security status" in response.data
    assert b"Operational database" in response.data
    assert b"Audit-chain integrity" in response.data
    assert b"Email delivery" in response.data
    assert b"Configured" in response.data
    assert b"Encryption key" in response.data
    assert b"test-secret" not in response.data
    assert b"test-encryption-key" not in response.data
    assert b"smtp.example.test" not in response.data
    assert b"smtp-user" not in response.data
    assert b"smtp-test-password" not in response.data

    client.post("/logout")
    login(client, "staff")
    assert client.get("/admin/system-status").status_code == 403


def test_shared_mailer_uses_starttls_authentication_and_expected_message(
    app, monkeypatch
):
    app.config.update(
        MAIL_SERVER="smtp.example.test",
        MAIL_PORT=587,
        MAIL_DEFAULT_SENDER="unicare@example.test",
        MAIL_USERNAME="smtp-user",
        MAIL_PASSWORD="smtp-password",
        MAIL_USE_TLS=True,
    )
    sent = []

    class FakeSMTP:
        def __init__(self, server, port, timeout):
            assert (server, port, timeout) == ("smtp.example.test", 587, 10)

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def starttls(self, context):
            sent.append(("tls", context))

        def login(self, username, password):
            sent.append(("login", username, password))

        def send_message(self, message):
            sent.append(("message", message))

    monkeypatch.setattr("app.mailer.smtplib.SMTP", FakeSMTP)
    with app.app_context():
        from app.mailer import send_email

        send_email("student@example.test", "Test subject", "Test body")

    assert sent[0][0] == "tls"
    assert sent[1] == ("login", "smtp-user", "smtp-password")
    message = sent[2][1]
    assert message["To"] == "student@example.test"
    assert message["Subject"] == "Test subject"
    assert message.get_content().strip() == "Test body"


def test_case_event_emails_go_only_to_relevant_users_without_case_text(
    client, app, monkeypatch
):
    app.config.update(
        MAIL_SERVER="smtp.example.test",
        MAIL_DEFAULT_SENDER="unicare@example.test",
        MAIL_USE_TLS=True,
    )
    deliveries = []
    monkeypatch.setattr(
        "app.notifications.send_email",
        lambda recipient, subject, body: deliveries.append(
            (recipient, subject, body)
        ),
    )

    login(client, "student")
    response = client.post(
        "/cases/new",
        data={
            "category": "Academic",
            "description": "Sensitive case details that must not appear in email.",
        },
    )
    assert response.status_code == 302
    with app.app_context():
        case_id = SupportCase.query.one().id
    assert {item[0] for item in deliveries} == {
        "student@example.com",
        "admin@example.com",
    }

    staff_client = app.test_client()
    login(staff_client, "staff")
    staff_client.post(f"/cases/{case_id}/claim")
    staff_client.post(
        f"/cases/{case_id}/update",
        data={"status": "In Progress", "priority": "Normal"},
    )
    client.post(
        f"/cases/{case_id}/messages",
        data={"message": "A private message body that must not be emailed."},
    )
    staff_client.post(
        f"/cases/{case_id}/escalate",
        data={"reason": "Private escalation details must remain confidential."},
    )

    admin_client = app.test_client()
    login(admin_client, "admin")
    admin_client.post(f"/cases/{case_id}/admin-review/resolve")

    assert len(deliveries) == 8
    assert {item[0] for item in deliveries[2:4]} == {
        "student@example.com",
        "staff@example.com",
    }
    assert deliveries[4][0] == "student@example.com"
    assert deliveries[5][0] == "staff@example.com"
    assert deliveries[6][0] == "admin@example.com"
    assert deliveries[7][0] == "staff@example.com"
    for _, subject, body in deliveries:
        assert "Sensitive case details" not in subject + body
        assert "private message body" not in subject + body
        assert "Private escalation details" not in subject + body


def test_case_is_saved_when_notification_delivery_fails_and_warning_is_shown(
    client, app, monkeypatch
):
    app.config.update(
        MAIL_SERVER="smtp.example.test",
        MAIL_DEFAULT_SENDER="unicare@example.test",
        MAIL_USE_TLS=True,
    )

    def fail_sending(*_args):
        raise RuntimeError("SMTP delivery failed.")

    monkeypatch.setattr("app.notifications.send_email", fail_sending)
    login(client, "student")
    response = client.post(
        "/cases/new",
        data={
            "category": "Academic",
            "description": "This request must persist despite notification failure.",
        },
        follow_redirects=True,
    )
    assert response.status_code == 200
    assert b"notification emails could not be sent" in response.data
    with app.app_context():
        assert SupportCase.query.count() == 1


def test_admin_reports_filter_live_cases_and_export_without_narratives(client, app):
    with app.app_context():
        student = User.query.filter_by(username="student").one()
        staff = User.query.filter_by(username="staff").one()
        staff.full_name = "=1+1"
        resolved_case = SupportCase(
            student_id=student.id,
            category="Academic",
            description="Private complaint narrative must not be exported.",
            status="Closed",
            submission_date=datetime(2025, 2, 1, 10),
            last_updated=datetime(2025, 2, 2, 10),
        )
        active_case = SupportCase(
            student_id=student.id,
            category="Academic",
            description="Another private complaint narrative.",
            status="In Progress",
            assigned_to_id=staff.id,
            submission_date=datetime(2025, 2, 2, 10),
        )
        db.session.add_all([resolved_case, active_case])
        db.session.flush()
        db.session.add(
            CaseHistory(
                case_id=resolved_case.id,
                updated_by_id=staff.id,
                previous_status="In Progress",
                new_status="Closed",
                update_description="Resolved for report test",
                updated_at=datetime(2025, 2, 2, 10),
            )
        )
        db.session.commit()
        resolved_case_id = resolved_case.id

    login(client, "admin")
    response = client.get(
        "/admin/reports?category=Academic&status=Closed"
        "&from_date=2025-02-01&to_date=2025-02-02"
    )
    assert response.status_code == 200
    assert f"#{resolved_case_id}".encode() in response.data
    assert b"24.0" in response.data
    assert b"Average resolution (hours)" in response.data

    response = client.get("/admin/reports?category=Academic")
    assert response.status_code == 200
    assert b"Active staff workload" in response.data
    assert b"=1+1" in response.data

    response = client.get("/admin/reports.csv?category=Academic")
    assert response.status_code == 200
    assert response.mimetype == "text/csv"
    assert b"'=1+1" in response.data
    assert b"Private complaint narrative" not in response.data
    with app.app_context():
        assert AuditLog.query.filter_by(action="CASE_REPORT_EXPORTED").count() == 1

    assert client.get("/admin/reports?category=Unknown").status_code == 400
    client.post("/logout")
    login(client, "student")
    assert client.get("/admin/reports").status_code == 403


def test_case_stage_and_timing_are_consistent_for_student_staff_and_admin(
    client, app
):
    with app.app_context():
        student = User.query.filter_by(username="student").one()
        staff = User.query.filter_by(username="staff").one()
        submitted_at = datetime(2025, 4, 1, 8, 0)
        assigned_at = datetime(2025, 4, 1, 10, 0)
        responded_at = datetime(2025, 4, 1, 12, 0)
        case = SupportCase(
            student_id=student.id,
            category="Academic",
            description="Synthetic case for cross-portal timing verification.",
            status="In Progress",
            assigned_to_id=staff.id,
            submission_date=submitted_at,
        )
        unassigned_case = SupportCase(
            student_id=student.id,
            category="Financial",
            description="Synthetic unassigned case for stage verification.",
            status="New",
            submission_date=submitted_at,
        )
        db.session.add_all([case, unassigned_case])
        db.session.flush()
        db.session.add_all(
            [
                CaseAssignment(
                    case_id=case.id,
                    staff_id=staff.id,
                    assigned_by_id=User.query.filter_by(username="admin").one().id,
                    action="assigned",
                    assigned_at=assigned_at,
                ),
                CaseHistory(
                    case_id=case.id,
                    updated_by_id=staff.id,
                    previous_status="New",
                    new_status="In Progress",
                    update_description="Case assigned and work started",
                    updated_at=assigned_at,
                ),
                CaseMessage(
                    case_id=case.id,
                    author_id=staff.id,
                    message="Synthetic first staff response for timing verification.",
                    created_at=responded_at,
                ),
            ]
        )
        db.session.commit()
        case_id = case.id
        unassigned_case_id = unassigned_case.id

    student_client = app.test_client()
    staff_client = app.test_client()
    admin_client = app.test_client()
    login(student_client, "student")
    login(staff_client, "staff")
    login(admin_client, "admin")

    for portal_client in (student_client, staff_client, admin_client):
        detail = portal_client.get(f"/cases/{case_id}")
        assert detail.status_code == 200
        assert b"In Progress" in detail.data
        assert b"Responded" in detail.data
        assert b"01 Apr 2025, 10:00" in detail.data
        assert b"01 Apr 2025, 12:00" in detail.data
        assert b"2.0 hours" in detail.data
        assert b"4.0 hours" in detail.data
        assert b"Not resolved" in detail.data

    student_dashboard = student_client.get("/dashboard")
    assert b"Not Assigned" in student_dashboard.data
    assert b"Responded" in student_dashboard.data
    staff_dashboard = staff_client.get("/dashboard")
    assert b"Responded" in staff_dashboard.data
    admin_dashboard = admin_client.get("/dashboard")
    assert b"Responded" in admin_dashboard.data
    assert f"#{unassigned_case_id}".encode() in admin_dashboard.data

    report = admin_client.get("/admin/reports?status=In%20Progress")
    assert report.status_code == 200
    assert b"Average assignment delay (hours)" in report.data
    assert b"Average first response (hours)" in report.data
    assert b"2.0 h" in report.data
    assert b"4.0 h" in report.data

    student_client.post(
        f"/cases/{case_id}/messages",
        data={"message": "Synthetic student follow-up after Staff response."},
    )
    for portal_client in (student_client, staff_client, admin_client):
        dashboard = portal_client.get("/dashboard")
        assert b"In Progress" in dashboard.data
    student_followup_detail = student_client.get(f"/cases/{case_id}").data
    assert b"<dt>Case stage</dt><dd>In Progress</dd>" in student_followup_detail
    assert b"<dt>Case stage</dt><dd>Responded</dd>" not in student_followup_detail

    with app.app_context():
        case = db.session.get(SupportCase, case_id)
        case.status = "Closed"
        db.session.add(
            CaseHistory(
                case_id=case_id,
                updated_by_id=User.query.filter_by(username="staff").one().id,
                previous_status="In Progress",
                new_status="Closed",
                update_description="Synthetic resolution timestamp",
                updated_at=datetime(2025, 4, 1, 16, 0),
            )
        )
        db.session.commit()
    resolved_detail = student_client.get(f"/cases/{case_id}")
    assert b"Resolved" in resolved_detail.data
    assert b"01 Apr 2025, 16:00" in resolved_detail.data
    assert b"8.0 hours" in resolved_detail.data


def test_admin_reports_paginate_html_but_keep_totals_and_csv_complete(client, app):
    with app.app_context():
        student_id = User.query.filter_by(username="student").one().id
        db.session.add_all(
            [
                SupportCase(
                    student_id=student_id,
                    category="Academic",
                    description=f"Report pagination case {index}",
                    submission_date=datetime(2025, 3, index + 1, 10),
                )
                for index in range(11)
            ]
        )
        db.session.commit()

    login(client, "admin")
    first_page = client.get("/admin/reports")
    second_page = client.get("/admin/reports?page=2")
    first_ids = re.findall(rb"<td>#(\d+)</td>", first_page.data)
    second_ids = re.findall(rb"<td>#(\d+)</td>", second_page.data)
    assert len(first_ids) == 10
    assert len(second_ids) == 1
    assert b"<strong>11</strong>" in first_page.data
    assert b"Page 2 of 2" in second_page.data

    csv_response = client.get("/admin/reports.csv")
    assert csv_response.status_code == 200
    assert len(csv_response.data.splitlines()) == 12
    assert b"Report pagination case 0" not in csv_response.data


def test_admin_audit_page_resolves_actors_across_databases(client):
    login(client, "student")
    client.post(
        "/cases/new",
        data={
            "category": "Academic",
            "description": "I need advice about my upcoming assessment.",
        },
    )
    client.post("/logout")
    login(client, "admin")

    response = client.get("/admin/audit")

    assert response.status_code == 200
    assert b"Test Student" in response.data
    assert b"Test Admin" in response.data
    assert b"Audit chain verified." in response.data


def test_admin_audit_pagination_reaches_older_records_and_verifies_full_chain(
    client, app
):
    with app.app_context():
        from app.audit import record_audit, verify_audit_chain

        with app.test_request_context(
            "/", environ_base={"REMOTE_ADDR": "127.0.0.1"}
        ):
            for index in range(60):
                record_audit(1, "PAGINATION_TEST", "User", 1, f"AUDIT_PAGE_{index:02}")
            db.session.commit()
        assert verify_audit_chain()

    login(client, "admin")
    first_page = client.get("/admin/audit")
    older_page = client.get("/admin/audit?page=3")
    assert first_page.status_code == 200
    assert b"Page 1 of" in first_page.data
    assert b"AUDIT_PAGE_59" in first_page.data
    assert older_page.status_code == 200
    assert b"AUDIT_PAGE_00" in older_page.data
    assert b"Audit chain verified." in older_page.data


def test_student_can_edit_new_unassigned_case_and_see_safe_history(client, app):
    login(client, "student")
    client.post(
        "/cases/new",
        data={
            "category": "Academic",
            "description": "I need advice about my upcoming assessment.",
        },
    )
    with app.app_context():
        case = SupportCase.query.one()
        case_id = case.id
        db.session.add(
            CaseNote(
                case_id=case.id,
                author_id=User.query.filter_by(username="staff").one().id,
                note="Internal note must not be shown to student.",
            )
        )
        db.session.commit()

    response = client.post(
        f"/cases/{case_id}/edit",
        data={
            "category": "Wellbeing",
            "description": "I would like to discuss a wellbeing concern privately.",
        },
    )
    assert response.status_code == 302
    response = client.get(f"/cases/{case_id}")
    assert b"Request details updated" in response.data
    assert b"Internal note must not be shown to student." not in response.data
    with app.app_context():
        case = db.session.get(SupportCase, case_id)
        assert case.category == "Wellbeing"
        assert (
            case.description == "I would like to discuss a wellbeing concern privately."
        )
        assert (
            CaseHistory.query.filter_by(
                case_id=case_id, update_description="Request details updated"
            ).count()
            == 1
        )


def test_student_cannot_edit_case_after_assignment_even_when_returned_to_queue_and_can_follow_up(
    app,
):
    student_client = app.test_client()
    login(student_client, "student")
    student_client.post(
        "/cases/new",
        data={
            "category": "Academic",
            "description": "Original synthetic request before staff assignment.",
        },
    )
    with app.app_context():
        case = SupportCase.query.one()
        case_id = case.id
        first_staff_id = User.query.filter_by(username="staff").one().id
        second_staff = User(
            username="second-staff-edit-regression",
            full_name="Second Synthetic Staff",
            email="second-staff-edit-regression@example.test",
            role="staff",
        )
        second_staff.set_password("SecondSyntheticStaffPass123!")
        db.session.add(second_staff)
        db.session.commit()
        second_staff_id = second_staff.id

    assert b"Edit request" in student_client.get(f"/cases/{case_id}").data

    admin_client = app.test_client()
    login(admin_client, "admin")
    first_assignment = admin_client.post(
        f"/cases/{case_id}/update",
        data={"status": "New", "assigned_to_id": str(first_staff_id)},
    )
    assert first_assignment.status_code == 302
    assert b"Edit request" not in student_client.get(f"/cases/{case_id}").data
    assert student_client.get(f"/cases/{case_id}/edit").status_code == 302

    reassignment = admin_client.post(
        f"/cases/{case_id}/update",
        data={"status": "New", "assigned_to_id": str(second_staff_id)},
    )
    assert reassignment.status_code == 302
    unassignment = admin_client.post(
        f"/cases/{case_id}/update",
        data={"status": "New", "assigned_to_id": ""},
    )
    assert unassignment.status_code == 302

    with app.app_context():
        case = db.session.get(SupportCase, case_id)
        assert case.status == "New"
        assert case.assigned_to_id is None
        assert CaseAssignment.query.filter_by(
            case_id=case_id, action="assigned"
        ).count() == 2
        assert CaseAssignment.query.filter_by(
            case_id=case_id, action="unassigned"
        ).count() == 2

    detail = student_client.get(f"/cases/{case_id}")
    assert detail.status_code == 200
    assert b"Edit request" not in detail.data
    assert b"Original request details can no longer be edited after assignment." in detail.data

    rejected_edit = student_client.post(
        f"/cases/{case_id}/edit",
        data={
            "category": "Wellbeing",
            "description": "Attempted change after prior assignment must not persist.",
        },
    )
    assert rejected_edit.status_code == 302
    with app.app_context():
        case = db.session.get(SupportCase, case_id)
        assert case.category == "Academic"
        assert case.description == "Original synthetic request before staff assignment."
        assert AuditLog.query.filter_by(
            action="CASE_EDITED", target_type="SupportCase", target_id=case_id
        ).count() == 0

    follow_up = "I have one more detail to add after the assignment change."
    assert student_client.post(
        f"/cases/{case_id}/messages", data={"message": follow_up}
    ).status_code == 302
    assert follow_up.encode() in student_client.get(f"/cases/{case_id}").data


def test_student_can_withdraw_new_case_without_deleting_history(client, app):
    login(client, "student")
    client.post(
        "/cases/new",
        data={
            "category": "Financial",
            "description": "I need advice about a financial concern.",
        },
    )
    with app.app_context():
        case_id = SupportCase.query.one().id

    response = client.post(f"/cases/{case_id}/withdraw")
    assert response.status_code == 302
    with app.app_context():
        case = db.session.get(SupportCase, case_id)
        assert case.status == "Withdrawn"
        assert (
            AuditLog.query.filter_by(
                target_type="SupportCase",
                target_id=case_id,
                action="CASE_WITHDRAWN",
            ).count()
            == 1
        )
    response = client.get("/dashboard?status=Withdrawn")
    assert response.status_code == 200
    assert b"Withdrawn" in response.data
    client.post("/logout")
    login(client, "staff")
    assert b"#1" not in client.get("/dashboard").data
    assert client.get(f"/cases/{case_id}").status_code == 403
    assert client.post(f"/cases/{case_id}/claim").status_code == 403


def test_admin_archive_preserves_withdrawn_status_and_audits_without_transition(
    client, app
):
    with app.app_context():
        student_id = User.query.filter_by(username="student").one().id
        withdrawn_case = SupportCase(
            student_id=student_id,
            category="Academic",
            description="Synthetic withdrawn case for archive regression coverage.",
            status="Withdrawn",
        )
        closed_case = SupportCase(
            student_id=student_id,
            category="Financial",
            description="Synthetic closed case for archive regression coverage.",
            status="Closed",
        )
        db.session.add_all([withdrawn_case, closed_case])
        db.session.commit()
        withdrawn_id = withdrawn_case.id
        closed_id = closed_case.id

    login(client, "admin")
    withdrawn_response = client.post(f"/cases/{withdrawn_id}/archive")
    closed_response = client.post(f"/cases/{closed_id}/archive")

    assert withdrawn_response.status_code == 302
    assert closed_response.status_code == 302
    with app.app_context():
        assert db.session.get(SupportCase, withdrawn_id).status == "Withdrawn"
        assert db.session.get(SupportCase, closed_id).status == "Closed"
        assert AuditLog.query.filter_by(
            action="CASE_ARCHIVE_SKIPPED_WITHDRAWN",
            target_type="SupportCase",
            target_id=withdrawn_id,
        ).count() == 1
        assert AuditLog.query.filter_by(
            action="CASE_ARCHIVED",
            target_type="SupportCase",
            target_id=closed_id,
        ).count() == 1
        assert CaseHistory.query.filter_by(case_id=withdrawn_id).count() == 0
        closed_history = CaseHistory.query.filter_by(case_id=closed_id).one()
        assert closed_history.previous_status == "Closed"
        assert closed_history.new_status == "Closed"


def test_case_messages_consent_priority_and_case_view_audit(client, app):
    login(client, "student")
    response = client.post(
        "/cases/new",
        data={
            "category": "Academic",
            "description": "I need advice about my upcoming assessment.",
            "consent_to_share": "yes",
        },
    )
    assert response.status_code == 302
    with app.app_context():
        case = SupportCase.query.one()
        case_id = case.id
        assert case.consent_to_share

    response = client.get(f"/cases/{case_id}")
    assert response.status_code == 200
    assert client.post(
        f"/cases/{case_id}/messages",
        data={"message": "Could you let me know what support is available?"},
    ).status_code == 302

    client.post("/logout")
    login(client, "staff")
    assert client.post(
        f"/cases/{case_id}/messages",
        data={"message": "This case is not assigned yet."},
    ).status_code == 403
    client.post(f"/cases/{case_id}/claim")
    response = client.post(
        f"/cases/{case_id}/messages",
        data={"message": "We can discuss the available support options."},
    )
    assert response.status_code == 302
    client.post(
        f"/cases/{case_id}/update",
        data={"status": "In Progress", "priority": "High"},
    )

    with app.app_context():
        case = db.session.get(SupportCase, case_id)
        assert case.priority == "High"
        assert [message.message for message in case.messages] == [
            "Could you let me know what support is available?",
            "We can discuss the available support options.",
        ]
        encrypted_messages = db.session.execute(
            db.text("SELECT message FROM case_messages WHERE case_id = :case_id"),
            {"case_id": case_id},
        ).scalars().all()
        assert all(
            "available support options" not in message
            for message in encrypted_messages
        )
        assert AuditLog.query.filter_by(
            target_type="SupportCase",
            target_id=case_id,
            action="CASE_VIEWED",
        ).count() >= 1

    assert b"#1" in client.get("/dashboard?priority=High").data
    client.post("/logout")
    login(client, "student")
    assert b"We can discuss the available support options." in client.get(
        f"/cases/{case_id}"
    ).data
    client.post(
        f"/cases/{case_id}/consent",
        data={},
    )
    with app.app_context():
        assert not db.session.get(SupportCase, case_id).consent_to_share
        from app.audit import verify_audit_chain

        assert verify_audit_chain()


def test_audit_log_is_append_only(app):
    with app.app_context():
        from app.audit import record_audit

        record_audit(1, "TEST", "User", 1, "test")
        db.session.commit()
        record = AuditLog.query.filter_by(action="TEST").one()
        with pytest.raises(DBAPIError, match="audit_log is append-only"):
            with db.engines["audit"].begin() as connection:
                connection.execute(
                    db.text(
                        "UPDATE audit_log SET details = 'changed' WHERE id = :id"
                    ),
                    {"id": record.id},
                )
        with pytest.raises(DBAPIError, match="audit_log is append-only"):
            with db.engines["audit"].begin() as connection:
                connection.execute(
                    db.text("DELETE FROM audit_log WHERE id = :id"),
                    {"id": record.id},
                )


def test_student_cannot_edit_another_students_case(client, app):
    login(client, "student")
    with app.app_context():
        other_student = User(
            username="other",
            full_name="Other Student",
            email="other@example.com",
            role="student",
        )
        other_student.set_password("OtherPass123!")
        db.session.add(other_student)
        db.session.flush()
        case = SupportCase(
            student_id=other_student.id,
            category="Academic",
            description="This is another student's private case request.",
        )
        db.session.add(case)
        db.session.commit()
        case_id = case.id
    assert client.get(f"/cases/{case_id}/edit").status_code == 403


def test_student_cannot_use_staff_or_admin_routes(client):
    login(client, "student")
    assert client.get("/admin/users").status_code == 403
    assert (
        client.post(
            "/cases/1/update",
            data={
                "status": "Closed",
                "internal_notes": "not permitted",
            },
        ).status_code
        == 403
    )


def test_student_case_submission_rejects_invalid_category(client, app):
    login(client, "student")
    response = client.post(
        "/cases/new",
        data={
            "category": "Unknown",
            "description": "This request has a valid length but invalid category.",
        },
    )
    assert response.status_code == 200
    with app.app_context():
        assert SupportCase.query.count() == 0


def test_student_cannot_view_another_students_case(client, app):
    login(client, "student")
    with app.app_context():
        other = User(
            username="other",
            full_name="Other Student",
            email="other@example.com",
            role="student",
        )
        other.set_password("OtherPass123!")
        db.session.add(other)
        db.session.flush()
        case = SupportCase(
            student_id=other.id,
            category="Wellbeing",
            description="Private other student support request.",
        )
        db.session.add(case)
        db.session.commit()
        case_id = case.id
    response = client.get(f"/cases/{case_id}")
    assert response.status_code == 403


def test_staff_can_claim_and_update_unassigned_case(client, app):
    login(client, "student")
    client.post(
        "/cases/new",
        data={
            "category": "Financial",
            "description": "I would like confidential advice about a financial concern.",
        },
    )
    client.post("/logout")
    login(client, "staff")
    with app.app_context():
        case = SupportCase.query.first()
        case_id = case.id
    response = client.post(f"/cases/{case_id}/claim", follow_redirects=True)
    assert response.status_code == 200
    response = client.post(
        f"/cases/{case_id}/update",
        data={
            "status": "In Progress",
            "internal_notes": "Confidential staff note",
        },
        follow_redirects=True,
    )
    assert response.status_code == 200
    with app.app_context():
        case = db.session.get(SupportCase, case_id)
        assert case.status == "In Progress"
        assert case.assigned_to_id == User.query.filter_by(username="staff").one().id
        note = CaseNote.query.filter_by(case_id=case_id).one()
        assert note.note == "Confidential staff note"
        stored_note = db.session.execute(
            db.text("SELECT note FROM case_notes WHERE case_id = :case_id"),
            {"case_id": case_id},
        ).scalar_one()
        assert stored_note != "Confidential staff note"
        assert (
            CaseAssignment.query.filter_by(case_id=case_id, action="assigned").count()
            == 1
        )
        assert (
            CaseHistory.query.filter_by(
                case_id=case_id, new_status="In Progress"
            ).count()
            == 1
        )


def test_staff_can_escalate_case_and_admin_can_resolve_review(client, app):
    login(client, "student")
    client.post(
        "/cases/new",
        data={
            "category": "Wellbeing",
            "description": "I need support coordinating with another university service.",
        },
    )
    with app.app_context():
        case_id = SupportCase.query.one().id

    client.post("/logout")
    login(client, "staff")
    client.post(f"/cases/{case_id}/claim")
    reason = (
        "This case needs cross-service coordination beyond the support team's remit."
    )
    response = client.post(
        f"/cases/{case_id}/escalate",
        data={"reason": reason},
        follow_redirects=True,
    )
    assert response.status_code == 200
    assert b"Administrator review requested." in response.data
    with app.app_context():
        case = db.session.get(SupportCase, case_id)
        assert case.admin_review_requested
        assert case.admin_review_reason == reason
        stored_reason = db.session.execute(
            db.text(
                "SELECT admin_review_reason FROM support_case WHERE id = :case_id"
            ),
            {"case_id": case_id},
        ).scalar_one()
        assert stored_reason != reason

    client.post("/logout")
    login(client, "student")
    response = client.get(f"/cases/{case_id}")
    assert response.status_code == 200
    assert b"cross-service coordination beyond the support team" not in response.data
    assert b"Administrator review requested" not in response.data

    client.post("/logout")
    login(client, "admin")
    response = client.get("/admin/")
    assert b"Cases requesting admin review" in response.data
    response = client.get(f"/cases/{case_id}")
    assert b"cross-service coordination beyond the support team" in response.data
    response = client.post(
        f"/cases/{case_id}/admin-review/resolve",
        follow_redirects=True,
    )
    assert response.status_code == 200
    assert b"Administrator review marked as complete." in response.data
    with app.app_context():
        case = db.session.get(SupportCase, case_id)
        assert not case.admin_review_requested
        assert case.admin_review_reason == reason
        assert AuditLog.query.filter_by(
            action="CASE_ESCALATED_TO_ADMIN",
            target_id=case_id,
        ).count() == 1
        assert AuditLog.query.filter_by(
            action="CASE_ADMIN_REVIEW_COMPLETED",
            target_id=case_id,
        ).count() == 1


def test_staff_can_return_owned_case_to_team_queue(client, app):
    login(client, "student")
    client.post(
        "/cases/new",
        data={
            "category": "Academic",
            "description": "I need advice about my upcoming assessment.",
        },
    )
    with app.app_context():
        case_id = SupportCase.query.one().id

    client.post("/logout")
    login(client, "staff")
    client.post(f"/cases/{case_id}/claim")
    response = client.post(
        f"/cases/{case_id}/return-to-queue",
        follow_redirects=True,
    )
    assert response.status_code == 200
    assert b"Case returned to the support team queue." in response.data
    with app.app_context():
        case = db.session.get(SupportCase, case_id)
        assert case.assigned_to_id is None
        assert CaseAssignment.query.filter_by(
            case_id=case_id,
            action="unassigned",
        ).count() == 1


def test_staff_cannot_claim_case_assigned_to_another_staff(client, app):
    login(client, "student")
    client.post(
        "/cases/new",
        data={
            "category": "Academic",
            "description": "I need support with my upcoming assessment and study plan.",
        },
    )
    with app.app_context():
        other_staff = User(
            username="otherstaff",
            full_name="Other Staff",
            email="otherstaff@example.com",
            role="staff",
        )
        other_staff.set_password("OtherStaffPass123!")
        db.session.add(other_staff)
        db.session.flush()
        case = SupportCase.query.first()
        case.assigned_to_id = other_staff.id
        case_id = case.id
        db.session.commit()

    client.post("/logout")
    login(client, "staff")
    response = client.post(f"/cases/{case_id}/claim")
    assert response.status_code == 403


def test_staff_cannot_view_case_assigned_to_another_staff(client, app):
    login(client, "student")
    client.post(
        "/cases/new",
        data={
            "category": "Academic",
            "description": "I need support with my upcoming assessment and study plan.",
        },
    )
    with app.app_context():
        other_staff = User(
            username="otherstaff",
            full_name="Other Staff",
            email="otherstaff@example.com",
            role="staff",
        )
        other_staff.set_password("OtherStaffPass123!")
        db.session.add(other_staff)
        db.session.flush()
        case = SupportCase.query.one()
        case.assigned_to_id = other_staff.id
        case_id = case.id
        db.session.commit()

    client.post("/logout")
    login(client, "staff")
    assert client.get(f"/cases/{case_id}").status_code == 403


def test_staff_cannot_forge_case_assignment(client, app):
    login(client, "student")
    client.post(
        "/cases/new",
        data={
            "category": "Academic",
            "description": "I need support with my upcoming assessment and study plan.",
        },
    )
    with app.app_context():
        staff_user = User.query.filter_by(username="staff").one()
        case = SupportCase.query.first()
        case.assigned_to_id = staff_user.id
        case_id = case.id
        db.session.commit()
        other_staff = User(
            username="otherstaff",
            full_name="Other Staff",
            email="otherstaff@example.com",
            role="staff",
        )
        other_staff.set_password("OtherStaffPass123!")
        db.session.add(other_staff)
        db.session.commit()
        other_staff_id = other_staff.id

    client.post("/logout")
    login(client, "staff")
    response = client.post(
        f"/cases/{case_id}/update",
        data={
            "status": "In Progress",
            "internal_notes": "Case update",
            "assigned_to_id": str(other_staff_id),
        },
        follow_redirects=True,
    )
    assert response.status_code == 200
    with app.app_context():
        case = db.session.get(SupportCase, case_id)
        assert case.assigned_to_id == User.query.filter_by(username="staff").one().id


def test_administrator_assignment_changes_are_recorded(client, app):
    login(client, "student")
    client.post(
        "/cases/new",
        data={
            "category": "Academic",
            "description": "I need support with an upcoming assessment deadline.",
        },
    )
    with app.app_context():
        case_id = SupportCase.query.one().id
        staff_id = User.query.filter_by(username="staff").one().id

    client.post("/logout")
    login(client, "admin")
    response = client.post(
        f"/cases/{case_id}/update",
        data={
            "status": "New",
            "assigned_to_id": str(staff_id),
        },
        follow_redirects=True,
    )
    assert response.status_code == 200
    response = client.post(
        f"/cases/{case_id}/update",
        data={
            "status": "In Progress",
            "assigned_to_id": "",
        },
        follow_redirects=True,
    )
    assert response.status_code == 200
    assert b"Assignment history" in response.data

    with app.app_context():
        case = db.session.get(SupportCase, case_id)
        assert case.assigned_to_id is None
        assert (
            CaseAssignment.query.filter_by(
                case_id=case_id, staff_id=staff_id, action="assigned"
            ).count()
            == 1
        )
        assert (
            CaseAssignment.query.filter_by(
                case_id=case_id, staff_id=staff_id, action="unassigned"
            ).count()
            == 1
        )


def test_administrator_can_create_and_disable_user(client, app):
    login(client, "admin")
    response = client.post(
        "/admin/users/new",
        data={
            "username": "newstudent",
            "first_name": "New",
            "surname": "Student",
            "email": "newstudent@example.com",
            "password": "LongPassword123!",
            "confirm_password": "LongPassword123!",
            "role": "student",
            "student_id": "U999",
            "course": "Nursing",
            "study_level": "Undergraduate",
            "phone_number": "0113 555 0199",
        },
        follow_redirects=True,
    )
    assert response.status_code == 200
    with app.app_context():
        user = User.query.filter_by(username="newstudent").one()
        user_id = user.id
        assert user.full_name == "New Student"
        assert user.study_level == "Undergraduate"
        assert user.phone_number == "0113 555 0199"
    response = client.post(f"/admin/users/{user_id}/toggle", follow_redirects=True)
    assert response.status_code == 200
    with app.app_context():
        assert not db.session.get(User, user_id).is_active


@pytest.mark.parametrize(
    ("field", "value", "expected_message"),
    [
        ("email", "not-an-email", "Enter a valid email address."),
        ("username", "invalid username", "Username must be 3 to 32 characters"),
        ("username", "a" * 33, "Username must be 3 to 32 characters"),
        ("password", "short", "Password must be between 12 and 128 characters."),
        ("password", "p" * 129, "Password must be between 12 and 128 characters."),
        ("student_id", "", "Students must have a student ID"),
        ("student_id", "S" * 21, "Student ID must be 20 characters or fewer."),
        ("course", "", "Students must have a course"),
        ("course", "c" * 151, "Course must be 150 characters or fewer."),
        ("study_level", "Doctorate", "Choose a valid study level."),
        ("student_id", "U123", "That student ID is already in use."),
        ("email", "student@example.com", "That email address is already in use."),
        ("username", "student", "That username is already in use."),
    ],
)
def test_admin_user_creation_rejects_invalid_or_duplicate_values(
    client, app, field, value, expected_message
):
    login(client, "admin")
    data = {
        "username": "newstudent",
        "first_name": "New",
        "surname": "Student",
        "email": "newstudent@example.com",
        "password": "LongPassword123!",
        "confirm_password": "LongPassword123!",
        "role": "student",
        "student_id": "U999",
        "course": "Nursing",
        "study_level": "Undergraduate",
    }
    data[field] = value

    response = client.post(
        "/admin/users/new",
        data=data,
        follow_redirects=True,
    )

    assert response.status_code == 200
    assert expected_message.encode() in response.data
    with app.app_context():
        assert User.query.count() == 3


@pytest.mark.parametrize("role", ["staff", "administrator"])
def test_admin_user_creation_keeps_valid_nonstudent_roles(client, app, role):
    login(client, "admin")
    response = client.post(
        "/admin/users/new",
        data={
            "username": f"new{role}",
            "first_name": "New",
            "surname": "User",
            "email": f"new{role}@example.com",
            "password": "LongPassword123!",
            "confirm_password": "LongPassword123!",
            "role": role,
            "student_id": f"{role.upper()}-001",
            "course": "Student Support",
            "study_level": "Other",
        },
        follow_redirects=True,
    )

    assert response.status_code == 200
    assert b"User created successfully." in response.data
    with app.app_context():
        user = User.query.filter_by(username=f"new{role}").one()
        assert user.role == role
        assert user.is_active
        assert user.is_approved
        assert user.student_id == f"{role.upper()}-001"
        assert user.course == "Student Support"
        assert user.study_level == "Other"


def test_admin_user_creation_handles_unique_constraint_race(client, app, monkeypatch):
    login(client, "admin")
    original_commit = db.session.commit

    def commit_with_duplicate_submission():
        db.session.add(
            User(
                username="newstudent",
                first_name="Concurrent",
                surname="User",
                email="concurrent@example.com",
                password_hash="not-used",
                role="student",
            )
        )
        original_commit()

    monkeypatch.setattr(db.session, "commit", commit_with_duplicate_submission)
    response = client.post(
        "/admin/users/new",
        data={
            "username": "newstudent",
            "first_name": "New",
            "surname": "Student",
            "email": "newstudent@example.com",
            "password": "LongPassword123!",
            "confirm_password": "LongPassword123!",
            "role": "student",
            "student_id": "U999",
            "course": "Nursing",
        },
        follow_redirects=True,
    )

    assert response.status_code == 200
    assert (
        b"The account could not be created because the database rejected "
        b"the submitted account details."
    ) in response.data
    with app.app_context():
        assert User.query.count() == 3


def test_admin_user_creation_rejects_password_confirmation_mismatch(client, app):
    login(client, "admin")
    response = client.post(
        "/admin/users/new",
        data={
            "username": "mismatchstaff",
            "first_name": "Mismatch",
            "surname": "Staff",
            "email": "mismatchstaff@example.com",
            "password": "LongPassword123!",
            "confirm_password": "DifferentPassword123!",
            "role": "staff",
        },
        follow_redirects=True,
    )
    assert response.status_code == 200
    assert b"Password and confirmation do not match." in response.data
    with app.app_context():
        assert User.query.filter_by(username="mismatchstaff").first() is None


def test_deactivating_staff_returns_active_cases_but_keeps_closed_cases(client, app):
    with app.app_context():
        student = User.query.filter_by(username="student").one()
        staff = User.query.filter_by(username="staff").one()
        active_case = SupportCase(
            student_id=student.id,
            category="Academic",
            description="Active case assigned to staff.",
            status="In Progress",
            assigned_to_id=staff.id,
        )
        closed_case = SupportCase(
            student_id=student.id,
            category="Financial",
            description="Closed case assigned to staff.",
            status="Closed",
            assigned_to_id=staff.id,
        )
        db.session.add_all([active_case, closed_case])
        db.session.commit()
        active_case_id = active_case.id
        closed_case_id = closed_case.id
        staff_id = staff.id

    login(client, "admin")
    response = client.post(f"/admin/users/{staff_id}/toggle")
    assert response.status_code == 302
    with app.app_context():
        active_case = db.session.get(SupportCase, active_case_id)
        closed_case = db.session.get(SupportCase, closed_case_id)
        assert active_case.assigned_to_id is None
        assert closed_case.assigned_to_id == staff_id
        assert CaseAssignment.query.filter_by(
            case_id=active_case_id,
            staff_id=staff_id,
            action="unassigned",
        ).count() == 1
        assert AuditLog.query.filter_by(
            action="CASE_RETURNED_TO_QUEUE",
            target_id=active_case_id,
        ).count() == 1


def test_administrator_can_search_and_filter_users(client):
    login(client, "admin")
    response = client.get("/admin/users?q=Test&role=student&status=active")
    assert response.status_code == 200
    assert b"Test Student" in response.data
    assert b"Test Staff" not in response.data


def test_admin_user_list_paginates_with_filters_and_stable_ordering(client, app):
    with app.app_context():
        matching_users = [
            User(
                username=f"pagination-user-{index:02}",
                first_name="Pagination",
                surname="User",
                email=f"pagination-user-{index:02}@example.com",
                role="student",
                is_active=True,
                is_approved=True,
            )
            for index in range(23)
        ]
        for user in matching_users:
            user.set_password("PaginationUserPass123!")
        disabled_student = User(
            username="pagination-disabled",
            first_name="Pagination",
            surname="Disabled",
            email="pagination-disabled@example.com",
            role="student",
            is_active=False,
            is_approved=True,
        )
        pending_staff = User(
            username="pagination-pending",
            first_name="Pagination",
            surname="Pending",
            email="pagination-pending@example.com",
            role="staff",
            is_active=False,
            is_approved=False,
        )
        active_administrator = User(
            username="pagination-admin",
            first_name="Pagination",
            surname="Administrator",
            email="pagination-admin@example.com",
            role="administrator",
            is_active=True,
            is_approved=True,
        )
        for user in (disabled_student, pending_staff, active_administrator):
            user.set_password("PaginationUserPass123!")
        db.session.add_all(
            [*matching_users, disabled_student, pending_staff, active_administrator]
        )
        db.session.commit()
        expected_usernames = [
            user.username for user in sorted(matching_users, key=lambda user: user.id)
        ]

    login(client, "admin")
    filters = "q=Pagination&role=student&status=active"
    first_page = client.get(f"/admin/users?{filters}")
    second_page = client.get(f"/admin/users?{filters}&page=2")
    third_page = client.get(f"/admin/users?{filters}&page=3")

    def page_usernames(response):
        return [
            username.decode()
            for username in re.findall(
                rb"<tr>\s*<td>[^<]*</td>\s*<td>([^<]+)</td>", response.data
            )
        ]

    assert [len(page_usernames(response)) for response in (
        first_page,
        second_page,
        third_page,
    )] == [10, 10, 3]
    assert (
        page_usernames(first_page)
        + page_usernames(second_page)
        + page_usernames(third_page)
        == expected_usernames
    )
    for response in (first_page, second_page, third_page):
        assert b"23 users found." in response.data

    next_link = re.search(rb'rel="next" href="([^"]+)"', first_page.data)
    assert next_link is not None
    next_url = next_link.group(1).decode().replace("&amp;", "&")
    assert parse_qs(urlparse(next_url).query) == {
        "page": ["2"],
        "q": ["Pagination"],
        "role": ["student"],
        "status": ["active"],
    }

    for invalid_page in ("invalid", "0", "-2"):
        response = client.get(f"/admin/users?{filters}&page={invalid_page}")
        assert page_usernames(response) == page_usernames(first_page)

    out_of_range = client.get(
        f"/admin/users?{filters}&page=999999999999999999999"
    )
    assert out_of_range.status_code == 302
    assert parse_qs(urlparse(out_of_range.headers["Location"]).query) == {
        "page": ["3"],
        "q": ["Pagination"],
        "role": ["student"],
        "status": ["active"],
    }


@pytest.mark.parametrize("username", ["student", "staff"])
def test_non_administrators_cannot_access_user_management_pages(client, username):
    login(client, username)
    assert client.get("/admin/users").status_code == 403
    assert client.get("/admin/users?page=2").status_code == 403


def test_administrator_can_view_and_edit_user_profile_without_changing_role(
    client, app
):
    with app.app_context():
        student_id = User.query.filter_by(username="student").one().id
    login(client, "admin")

    response = client.get(f"/admin/users/{student_id}/profile")
    assert response.status_code == 200
    assert b"Related cases" in response.data
    assert b"Recent account activity" in response.data

    response = client.post(
        f"/admin/users/{student_id}/profile",
        data={
            "username": "student.updated",
            "first_name": "Updated",
            "surname": "Student",
            "email": "updated.student@example.com",
            "phone_number": "123456",
            "student_id": "u123",
            "course": "Computing",
            "study_level": "Undergraduate",
        },
        follow_redirects=True,
    )
    assert response.status_code == 200
    assert b"User profile updated." in response.data
    with app.app_context():
        student = db.session.get(User, student_id)
        assert student.username == "student.updated"
        assert student.email == "updated.student@example.com"
        assert student.student_id == "U123"
        assert student.role == "student"
        assert AuditLog.query.filter_by(
            action="USER_PROFILE_UPDATED", target_id=student_id
        ).count() == 1

    response = client.post(
        f"/admin/users/{student_id}/profile",
        data={
            "username": "student.updated",
            "first_name": "Updated",
            "surname": "Student",
            "email": "staff@example.com",
            "student_id": "U123",
            "course": "Computing",
        },
    )
    assert response.status_code == 200
    assert b"already in use" in response.data
    client.post("/logout")
    login(client, "staff")
    assert client.get(f"/admin/users/{student_id}/profile").status_code == 403


def test_student_can_update_own_profile_but_not_student_id_or_another_account(
    client, app
):
    login(client, "student")
    with app.app_context():
        original_hash = User.query.filter_by(username="student").one().password_hash
    account_page = client.get("/account")
    assert account_page.status_code == 200
    assert b"My profile" in account_page.data
    assert b"Student ID" in account_page.data
    assert b'name="student_id"' not in account_page.data
    assert b"password_hash" not in account_page.data

    response = client.post(
        "/account/profile?user_id=2",
        data={
            "username": "updated.student",
            "first_name": "Updated",
            "surname": "Learner",
            "email": "UPDATED.STUDENT@example.com",
            "phone_number": "07123456789",
            "student_id": "FORGED-999",
            "course": "Cyber Security",
            "study_level": "Postgraduate",
        },
        follow_redirects=True,
    )
    assert response.status_code == 200
    assert b"Your profile was updated." in response.data
    assert b"updated.student" in response.data
    assert b"updated.student@example.com" in response.data
    with app.app_context():
        student = User.query.filter_by(username="updated.student").one()
        assert student.first_name == "Updated"
        assert student.surname == "Learner"
        assert student.email == "updated.student@example.com"
        assert student.phone_number == "07123456789"
        assert student.student_id == "U123"
        assert student.course == "Cyber Security"
        assert student.study_level == "Postgraduate"
        assert student.password_hash == original_hash
        other_user = User.query.filter_by(username="staff").one()
        assert other_user.first_name == "Test"
        assert other_user.email == "staff@example.com"
        audit_entry = AuditLog.query.filter_by(
            action="USER_SELF_PROFILE_UPDATED", target_id=student.id
        ).one()
        assert "email" in audit_entry.details
        assert "UPDATED.STUDENT@example.com" not in audit_entry.details
        assert "StudentPass123!" not in audit_entry.details

    client.post("/logout")
    response = client.post(
        "/login",
        data={"username": "updated.student", "password": "StudentPass123!"},
    )
    assert response.status_code == 302
    assert client.get("/account").status_code == 200

    for values in (
        {"username": "staff", "email": "valid.new@example.com"},
        {"username": "updated.student", "email": "staff@example.com"},
        {"username": "updated.student", "email": "not-an-email"},
    ):
        response = client.post(
            "/account/profile",
            data={
                "first_name": "Should",
                "surname": "Not Save",
                "phone_number": "",
                "course": "Cyber Security",
                "study_level": "Postgraduate",
                **values,
            },
            follow_redirects=True,
        )
        assert response.status_code == 200
        assert any(
            message in response.data
            for message in (b"already in use", b"valid email")
        )
        with app.app_context():
            student = User.query.filter_by(username="updated.student").one()
            assert student.first_name == "Updated"
            assert student.email == "updated.student@example.com"


def test_staff_can_update_own_contact_profile_and_admin_sees_it(client, app):
    with app.app_context():
        staff = User.query.filter_by(username="staff").one()
        department = SupportDepartment(name="Synthetic Staff Profile Department")
        db.session.add(department)
        db.session.flush()
        db.session.add(
            DepartmentCategory(department_id=department.id, category="Academic")
        )
        staff.department_id = department.id
        department_id = department.id
        staff_id = staff.id
        student_id = User.query.filter_by(username="student").one().id
        db.session.commit()

    login(client, "staff")
    account_page = client.get("/account")
    assert b"Synthetic Staff Profile Department" in account_page.data
    assert b"Academic" in account_page.data
    response = client.post(
        f"/account/profile?user_id={student_id}",
        data={
            "username": "updated.staff",
            "first_name": "Updated",
            "surname": "Colleague",
            "email": "updated.staff@example.com",
            "phone_number": "07000999111",
            "student_id": "SHOULD-NOT-SET",
            "course": "Should not be accepted",
            "study_level": "Other",
            "department_id": "99999",
            "support_categories": ["Financial"],
        },
        follow_redirects=True,
    )
    assert response.status_code == 200
    assert b"Your profile was updated." in response.data
    assert b"Synthetic Staff Profile Department" in response.data
    with app.app_context():
        staff = db.session.get(User, staff_id)
        student = db.session.get(User, student_id)
        assert staff.username == "updated.staff"
        assert staff.first_name == "Updated"
        assert staff.surname == "Colleague"
        assert staff.email == "updated.staff@example.com"
        assert staff.phone_number == "07000999111"
        assert staff.department_id == department_id
        assert [item.category for item in staff.department.categories] == ["Academic"]
        assert staff.course is None
        assert staff.student_id is None
        assert student.first_name == "Test"
        assert student.email == "student@example.com"

    client.post("/logout")
    assert client.post(
        "/login",
        data={"username": "updated.staff", "password": "StaffPass123!"},
    ).status_code == 302
    client.post("/logout")
    login(client, "admin")
    admin_profile = client.get(f"/admin/users/{staff_id}/profile")
    assert admin_profile.status_code == 200
    assert b"updated.staff@example.com" in admin_profile.data
    assert b"Synthetic Staff Profile Department" in admin_profile.data
    assert b"Academic" in admin_profile.data
    assert b"Not stored as a separate profile field" in admin_profile.data

    client.post("/logout")
    login(client, "admin")
    assert client.post(
        "/account/profile",
        data={
            "username": "admin",
            "first_name": "Admin",
            "surname": "User",
            "email": "admin@example.com",
        },
    ).status_code == 403


def test_admin_can_send_user_a_one_time_password_reset_link(
    client, app, monkeypatch
):
    sent = []
    monkeypatch.setattr(
        "app.auth._send_password_reset_email",
        lambda email, reset_url: sent.append((email, reset_url)),
    )
    with app.app_context():
        student_id = User.query.filter_by(username="student").one().id
    login(client, "admin")

    response = client.post(
        f"/admin/users/{student_id}/reset-password",
        follow_redirects=True,
    )
    assert response.status_code == 200
    assert b"password reset link was sent" in response.data
    assert len(sent) == 1
    assert sent[0][0] == "student@example.com"
    token = urlparse(sent[0][1]).path.rsplit("/", 1)[-1]
    with app.app_context():
        assert PasswordResetToken.query.filter_by(user_id=student_id).count() == 1
        assert AuditLog.query.filter_by(
            action="ADMIN_PASSWORD_RESET_EMAIL_SENT",
            target_id=student_id,
        ).count() == 1

    response = client.post(
        f"/reset-password/{token}",
        data={
            "password": "ReplacementStudentPass123!",
            "confirm_password": "ReplacementStudentPass123!",
        },
        follow_redirects=True,
    )
    assert response.status_code == 200
    with app.app_context():
        student = db.session.get(User, student_id)
        assert student.check_password("ReplacementStudentPass123!")
        assert PasswordResetToken.query.filter_by(user_id=student_id).count() == 0
    assert client.get(f"/reset-password/{token}").status_code == 400


def test_admin_reset_email_failure_keeps_account_unchanged(client, app, monkeypatch):
    def fail_sending(_email, _reset_url):
        raise RuntimeError("SMTP is not configured.")

    monkeypatch.setattr("app.auth._send_password_reset_email", fail_sending)
    with app.app_context():
        student_id = User.query.filter_by(username="student").one().id
        original_hash = User.query.filter_by(username="student").one().password_hash
    login(client, "admin")

    response = client.post(
        f"/admin/users/{student_id}/reset-password",
        follow_redirects=True,
    )
    assert response.status_code == 200
    assert b"reset email could not be sent" in response.data
    with app.app_context():
        student = db.session.get(User, student_id)
        assert student.password_hash == original_hash
        assert PasswordResetToken.query.filter_by(user_id=student_id).count() == 0
        assert AuditLog.query.filter_by(
            action="ADMIN_PASSWORD_RESET_EMAIL_FAILED",
            target_id=student_id,
        ).count() == 1


def test_administrator_can_reject_pending_staff_application(client, app):
    client.post(
        "/register",
        data={
            "role": "staff",
            "first_name": "Pending",
            "surname": "Applicant",
            "email": "pending.staff@example.com",
            "username": "pending.staff",
            "password": "PendingStaffPass123!",
            "confirm_password": "PendingStaffPass123!",
        },
    )
    with app.app_context():
        applicant_id = User.query.filter_by(username="pending.staff").one().id

    login(client, "admin")
    response = client.get("/admin/users?status=pending")
    assert response.status_code == 200
    assert b"Pending Applicant" in response.data
    response = client.post(
        f"/admin/users/{applicant_id}/reject",
        follow_redirects=True,
    )
    assert response.status_code == 200
    assert b"Staff application rejected and removed." in response.data
    with app.app_context():
        assert db.session.get(User, applicant_id) is None
        assert AuditLog.query.filter_by(
            action="STAFF_APPLICATION_REJECTED",
            target_id=applicant_id,
        ).count() == 1


def test_administrator_can_change_user_role(client, app):
    login(client, "admin")
    response = client.post(
        "/admin/users/1/role", data={"role": "staff"}, follow_redirects=True
    )
    assert response.status_code == 200
    with app.app_context():
        user = db.session.get(User, 1)
        assert user.role == "staff"
        assert user.is_approved


def test_direct_post_cannot_reclassify_pending_administrator_as_staff(client, app):
    with app.app_context():
        applicant = User(
            username="pending.admin",
            first_name="Pending",
            surname="Administrator",
            email="pending.admin@example.com",
            role="administrator",
            is_active=False,
            is_approved=False,
        )
        applicant.set_password("PendingAdminPass123!")
        db.session.add(applicant)
        db.session.commit()
        applicant_id = applicant.id

    login(client, "admin")
    response = client.post(
        f"/admin/users/{applicant_id}/role",
        data={"role": "staff"},
        follow_redirects=True,
    )

    assert response.status_code == 200
    assert (
        b"Approve this pending staff or administrator application before changing its role."
        in response.data
    )
    with app.app_context():
        applicant = db.session.get(User, applicant_id)
        assert applicant.role == "administrator"
        assert not applicant.is_active
        assert not applicant.is_approved
        assert AuditLog.query.filter_by(
            action="USER_ROLE_CHANGED",
            target_id=applicant_id,
        ).count() == 0


def test_direct_post_cannot_change_pending_staff_applicant_role(client, app):
    with app.app_context():
        applicant = User(
            username="pending.staff",
            first_name="Pending",
            surname="Staff",
            email="pending.staff@example.com",
            role="staff",
            is_active=False,
            is_approved=False,
        )
        applicant.set_password("PendingStaffPass123!")
        db.session.add(applicant)
        db.session.commit()
        applicant_id = applicant.id

    login(client, "admin")
    response = client.post(
        f"/admin/users/{applicant_id}/role",
        data={"role": "administrator"},
        follow_redirects=True,
    )

    assert response.status_code == 200
    assert (
        b"Approve this pending staff or administrator application before changing its role."
        in response.data
    )
    with app.app_context():
        applicant = db.session.get(User, applicant_id)
        assert applicant.role == "staff"
        assert not applicant.is_active
        assert not applicant.is_approved
        assert AuditLog.query.filter_by(
            action="USER_ROLE_CHANGED",
            target_id=applicant_id,
        ).count() == 0


@pytest.mark.parametrize("username", ["student", "staff", "admin"])
def test_logout_other_devices_preserves_current_session_and_revokes_only_self(
    app, username
):
    passwords = {
        "student": "StudentPass123!",
        "staff": "StaffPass123!",
        "admin": "AdminPass123!",
    }
    other_username = "staff" if username != "staff" else "student"
    active_client = app.test_client()
    other_device_client = app.test_client()
    unrelated_user_client = app.test_client()
    login(active_client, username)
    login(other_device_client, username)
    login(unrelated_user_client, other_username)

    account_page = active_client.get("/account")
    assert account_page.status_code == 200
    assert b"Account Security" in account_page.data
    assert b"Log out of all other devices" in account_page.data

    with app.app_context():
        user = User.query.filter_by(username=username).one()
        user_id = user.id
        other_user = User.query.filter_by(username=other_username).one()
        other_user_id = other_user.id
        initial_version = user.session_version
        unrelated_version = other_user.session_version

    incorrect = active_client.post(
        "/account/sessions/revoke",
        data={"current_password": "IncorrectSyntheticPassword123!"},
        follow_redirects=True,
    )
    assert incorrect.status_code == 200
    assert b"Current password is incorrect. Other devices remain signed in." in incorrect.data
    assert active_client.get("/account").status_code == 200
    assert other_device_client.get("/account").status_code == 200
    with app.app_context():
        assert db.session.get(User, user_id).session_version == initial_version
        assert AuditLog.query.filter_by(
            actor_id=user_id, action="OTHER_SESSIONS_REVOKED"
        ).count() == 0

    revoked = active_client.post(
        "/account/sessions/revoke",
        data={
            "current_password": passwords[username],
            "user_id": other_user_id,
        },
        follow_redirects=True,
    )
    assert revoked.status_code == 200
    assert b"You have been signed out of all other devices." in revoked.data
    assert active_client.get("/account").status_code == 200
    stale_response = other_device_client.get("/account")
    assert stale_response.status_code == 302
    assert "/login" in stale_response.location
    assert unrelated_user_client.get("/account").status_code == 200

    with app.app_context():
        user = db.session.get(User, user_id)
        other_user = db.session.get(User, other_user_id)
        assert user.session_version == initial_version + 1
        assert other_user.session_version == unrelated_version
        entry = AuditLog.query.filter_by(
            actor_id=user_id, action="OTHER_SESSIONS_REVOKED"
        ).one()
        assert entry.target_type == "User"
        assert entry.target_id == user_id
        assert entry.details is None
        assert passwords[username] not in (entry.details or "")


def test_role_change_revokes_existing_user_session(client, app):
    user_client = app.test_client()
    login(user_client, "student")
    assert user_client.get("/dashboard").status_code == 200

    login(client, "admin")
    with app.app_context():
        student_id = User.query.filter_by(username="student").one().id
    response = client.post(
        f"/admin/users/{student_id}/role",
        data={"role": "staff"},
    )
    assert response.status_code == 302
    assert user_client.get("/dashboard").status_code == 302


def test_administrator_cannot_change_own_role(client, app):
    login(client, "admin")
    response = client.post(
        "/admin/users/3/role", data={"role": "student"}, follow_redirects=True
    )
    assert response.status_code == 200
    with app.app_context():
        admin = User.query.filter_by(username="admin").one()
        assert admin.role == "administrator"


def test_staff_can_submit_case_for_student_and_admin_can_view_it(app, monkeypatch):
    notifications = []
    monkeypatch.setattr(
        "app.cases.send_case_notification",
        lambda event, case_id, recipients: notifications.append(
            (event, case_id, {recipient.username for recipient in recipients})
        )
        or True,
    )
    staff_client = app.test_client()
    admin_client = app.test_client()
    student_client = app.test_client()
    login(staff_client, "staff")

    form_response = staff_client.get("/cases/new-for-student")
    assert form_response.status_code == 200
    assert b"Student ID or email address" in form_response.data
    assert b"The student remains the case owner" in form_response.data

    response = staff_client.post(
        "/cases/new-for-student",
        data={
            "student_identifier": "u123",
            "category": "Academic",
            "description": "Synthetic staff-submitted support request for testing.",
        },
    )
    assert response.status_code == 302
    case_id = int(urlparse(response.headers["Location"]).path.rsplit("/", 1)[-1])
    assert notifications == [("new_case", case_id, {"student", "admin"})]

    with app.app_context():
        student = User.query.filter_by(username="student").one()
        staff = User.query.filter_by(username="staff").one()
        case = db.session.get(SupportCase, case_id)
        assert case.student_id == student.id
        assert case.assigned_to_id is None
        assert CaseHistory.query.filter_by(
            case_id=case_id,
            updated_by_id=staff.id,
            update_description="Request submitted by support staff on behalf of student",
        ).count() == 1
        assert AuditLog.query.filter_by(
            actor_id=staff.id,
            action="CASE_CREATED",
            target_type="SupportCase",
            target_id=case_id,
        ).count() == 1

    login(admin_client, "admin")
    admin_dashboard = admin_client.get("/admin/")
    assert admin_dashboard.status_code == 200
    assert f"#{case_id}".encode() in admin_dashboard.data
    case_queue = admin_client.get("/dashboard")
    assert case_queue.status_code == 200
    assert f"#{case_id}".encode() in case_queue.data

    login(student_client, "student")
    student_dashboard = student_client.get("/dashboard")
    assert student_dashboard.status_code == 200
    assert f"#{case_id}".encode() in student_dashboard.data
    assert student_client.get(f"/cases/{case_id}").status_code == 200


def test_staff_cannot_submit_case_for_nonstudent_or_out_of_department_category(
    client, app
):
    with app.app_context():
        staff = User.query.filter_by(username="staff").one()
        department = SupportDepartment(name="Academic Support", is_active=True)
        department.categories.append(DepartmentCategory(category="Academic"))
        db.session.add(department)
        db.session.flush()
        staff.department_id = department.id
        db.session.commit()

    login(client, "staff")
    base = {
        "category": "Academic",
        "description": "Synthetic staff-submitted support request for testing.",
    }
    response = client.post(
        "/cases/new-for-student",
        data={**base, "student_identifier": "staff@example.com"},
    )
    assert response.status_code == 200
    assert b"Check the active student" in response.data
    with app.app_context():
        assert SupportCase.query.count() == 0

    response = client.post(
        "/cases/new-for-student",
        data={
            **base,
            "student_identifier": "U123",
            "category": "Financial",
        },
    )
    assert response.status_code == 200
    with app.app_context():
        assert SupportCase.query.count() == 0

    student_client = app.test_client()
    login(student_client, "student")
    assert student_client.get("/cases/new-for-student").status_code == 403


def test_admin_archived_cases_view_is_role_restricted_and_lists_only_archived(
    app,
):
    with app.app_context():
        student_id = User.query.filter_by(username="student").one().id
        archived_cases = [
            SupportCase(
                student_id=student_id,
                category="Academic",
                description=f"Synthetic archived case description {index}.",
                status="Closed",
            )
            for index in range(12)
        ]
        still_closed = SupportCase(
            student_id=student_id,
            category="Financial",
            description="Synthetic unarchived closed case description.",
            status="Closed",
        )
        db.session.add_all([*archived_cases, still_closed])
        db.session.commit()
        archived_ids = {case.id for case in archived_cases}
        still_closed_id = still_closed.id

    admin_client = app.test_client()
    login(admin_client, "admin")
    for archived_id in archived_ids:
        archive_response = admin_client.post(f"/cases/{archived_id}/archive")
        assert archive_response.status_code == 302
    first_page = admin_client.get("/admin/archived-cases")
    second_page = admin_client.get("/admin/archived-cases?page=2")
    assert first_page.status_code == second_page.status_code == 200
    assert b"Archived cases" in first_page.data
    assert b"12 archived cases." in first_page.data
    first_ids = {
        int(case_id)
        for case_id in re.findall(rb"href=\"/cases/(\d+)\"", first_page.data)
    }
    second_ids = {
        int(case_id)
        for case_id in re.findall(rb"href=\"/cases/(\d+)\"", second_page.data)
    }
    assert len(first_ids) == 10
    assert len(second_ids) == 2
    assert first_ids | second_ids == archived_ids
    assert first_ids.isdisjoint(second_ids)
    assert f"#{still_closed_id}".encode() not in first_page.data + second_page.data

    student_client = app.test_client()
    login(student_client, "student")
    assert student_client.get("/admin/archived-cases").status_code == 403


def test_admin_case_dashboard_filters_assignment_and_shows_assignee(app):
    with app.app_context():
        student_id = User.query.filter_by(username="student").one().id
        staff_id = User.query.filter_by(username="staff").one().id
        assigned = SupportCase(
            student_id=student_id,
            category="Academic",
            description="Synthetic assigned case for Admin queue filtering.",
            status="In Progress",
            assigned_to_id=staff_id,
        )
        unassigned = SupportCase(
            student_id=student_id,
            category="Financial",
            description="Synthetic unassigned case for Admin queue filtering.",
            status="New",
        )
        db.session.add_all([assigned, unassigned])
        db.session.commit()
        assigned_id = assigned.id
        unassigned_id = unassigned.id

    admin_client = app.test_client()
    login(admin_client, "admin")
    response = admin_client.get("/dashboard?assignment=assigned")
    assert response.status_code == 200
    assert f"#{assigned_id}".encode() in response.data
    assert f"#{unassigned_id}".encode() not in response.data
    assert b"Test Staff" in response.data

    response = admin_client.get("/dashboard?assignment=unassigned")
    assert response.status_code == 200
    assert f"#{unassigned_id}".encode() in response.data
    assert f"#{assigned_id}".encode() not in response.data
    assert b"Unassigned" in response.data

    student_client = app.test_client()
    login(student_client, "student")
    assert student_client.get("/dashboard?assignment=assigned").status_code == 400


def test_staff_worklists_follow_status_and_latest_message_author(app):
    with app.app_context():
        student = User.query.filter_by(username="student").one()
        staff = User.query.filter_by(username="staff").one()
        pending = SupportCase(
            student_id=student.id,
            category="Academic",
            description="Synthetic pending assigned support case for worklist testing.",
            status="New",
            assigned_to_id=staff.id,
        )
        unassigned_pending = SupportCase(
            student_id=student.id,
            category="Academic",
            description="Synthetic unassigned queue case must not enter assigned worklists.",
            status="New",
        )
        in_progress = SupportCase(
            student_id=student.id,
            category="Financial",
            description="Synthetic case awaiting a staff response in the worklist.",
            status="In Progress",
            assigned_to_id=staff.id,
        )
        in_progress_without_message = SupportCase(
            student_id=student.id,
            category="Other",
            description="Synthetic assigned case with no staff response yet.",
            status="In Progress",
            assigned_to_id=staff.id,
        )
        responded = SupportCase(
            student_id=student.id,
            category="Wellbeing",
            description="Synthetic case with a latest staff response in the worklist.",
            status="In Progress",
            assigned_to_id=staff.id,
        )
        awaiting_student = SupportCase(
            student_id=student.id,
            category="Disability",
            description="Synthetic case awaiting a student reply in the worklist.",
            status="Awaiting Student",
            assigned_to_id=staff.id,
        )
        awaiting_admin = SupportCase(
            student_id=student.id,
            category="Accommodation",
            description="Synthetic case awaiting administrator review in the worklist.",
            status="In Progress",
            assigned_to_id=staff.id,
            admin_review_requested=True,
        )
        closed = SupportCase(
            student_id=student.id,
            category="Other",
            description="Synthetic closed case in the staff worklist.",
            status="Closed",
            assigned_to_id=staff.id,
        )
        db.session.add_all(
            [
                pending,
                unassigned_pending,
                in_progress,
                in_progress_without_message,
                responded,
                awaiting_student,
                awaiting_admin,
                closed,
            ]
        )
        db.session.flush()
        db.session.add_all(
            [
                CaseMessage(
                    case_id=in_progress.id,
                    author_id=student.id,
                    message="Synthetic student reply; staff response is pending.",
                ),
                CaseMessage(
                    case_id=responded.id,
                    author_id=staff.id,
                    message="Synthetic latest staff response.",
                ),
            ]
        )
        db.session.commit()
        expected = {
            "pending_assigned": pending.id,
            "in_progress": in_progress.id,
            "responded": responded.id,
            "awaiting_student": awaiting_student.id,
            "awaiting_admin": awaiting_admin.id,
            "closed": closed.id,
        }
        unassigned_pending_id = unassigned_pending.id
        in_progress_without_message_id = in_progress_without_message.id

    staff_client = app.test_client()
    login(staff_client, "staff")
    for worklist, case_id in expected.items():
        response = staff_client.get(f"/dashboard?worklist={worklist}")
        assert response.status_code == 200
        assert f"#{case_id}".encode() in response.data
        assert b"Responded cases" in response.data
    assert f"#{responded.id}".encode() not in staff_client.get(
        "/dashboard?worklist=in_progress"
    ).data
    assert f"#{unassigned_pending_id}".encode() not in staff_client.get(
        "/dashboard?worklist=pending_assigned"
    ).data
    assert f"#{in_progress_without_message_id}".encode() in staff_client.get(
        "/dashboard?worklist=in_progress"
    ).data
    assert f"#{awaiting_admin.id}".encode() not in staff_client.get(
        "/dashboard?worklist=in_progress"
    ).data
    assert f"#{in_progress.id}".encode() not in staff_client.get(
        "/dashboard?worklist=responded"
    ).data

    student_client = app.test_client()
    login(student_client, "student")
    assert student_client.get("/dashboard?worklist=responded").status_code == 400


def test_staff_outcome_admin_review_request_work_and_reassessment_reassignment(app):
    with app.app_context():
        student = User.query.filter_by(username="student").one()
        staff = User.query.filter_by(username="staff").one()
        second_staff = User(
            username="second-staff",
            full_name="Second Test Staff",
            email="second-staff@example.com",
            role="staff",
        )
        second_staff.set_password("SecondStaffPass123!")
        case = SupportCase(
            student_id=student.id,
            category="Academic",
            description="Synthetic assigned case for outcome workflow verification.",
            status="New",
            assigned_to_id=staff.id,
        )
        reassessment_case = SupportCase(
            student_id=student.id,
            category="Financial",
            description="Synthetic case for reassessment and Admin reassignment testing.",
            status="In Progress",
            assigned_to_id=staff.id,
        )
        db.session.add_all([second_staff, case, reassessment_case])
        db.session.commit()
        case_id = case.id
        reassessment_case_id = reassessment_case.id
        second_staff_id = second_staff.id

    staff_client = app.test_client()
    login(staff_client, "staff")
    submitted = staff_client.post(
        f"/cases/{case_id}/staff-outcome",
        data={
            "requested_action": "Further Assignment Required",
            "details": "A specialist service should take the next step on this case.",
        },
    )
    assert submitted.status_code == 302
    with app.app_context():
        case = db.session.get(SupportCase, case_id)
        outcome = StaffCaseOutcome.query.filter_by(case_id=case_id).one()
        assert case.status == "In Progress"
        assert case.admin_review_requested is True
        assert outcome.requested_action == "Further Assignment Required"
        assert outcome.state == "pending_admin"
        outcome_id = outcome.id

    admin_client = app.test_client()
    login(admin_client, "admin")
    detail = admin_client.get(f"/cases/{case_id}")
    assert detail.status_code == 200
    assert b"Further Assignment Required" in detail.data
    assert b"Test Staff" in detail.data
    request_work = admin_client.post(
        f"/cases/{case_id}/outcomes/{outcome_id}/request-work",
        data={"admin_response": "Please obtain the missing supporting information and update the case."},
    )
    assert request_work.status_code == 302
    with app.app_context():
        case = db.session.get(SupportCase, case_id)
        outcome = db.session.get(StaffCaseOutcome, outcome_id)
        assert case.status == "In Progress"
        assert case.admin_review_requested is False
        assert outcome.state == "awaiting_staff"
        assert outcome.admin_response.startswith("Please obtain")

    staff_detail = staff_client.get(f"/cases/{case_id}")
    assert b"Please obtain the missing supporting information" in staff_detail.data
    student_client = app.test_client()
    login(student_client, "student")
    student_detail = student_client.get(f"/cases/{case_id}")
    assert b"Please obtain the missing supporting information" not in student_detail.data
    assert b"Further Assignment Required" not in student_detail.data

    staff_client.post(
        f"/cases/{case_id}/staff-outcome",
        data={
            "requested_action": "In Progress",
            "details": "The work is continuing while the requested information is reviewed.",
        },
    )
    with app.app_context():
        assert db.session.get(SupportCase, case_id).status == "In Progress"
        assert StaffCaseOutcome.query.filter_by(case_id=case_id).count() == 2

    staff_client.post(
        f"/cases/{case_id}/staff-outcome",
        data={
            "requested_action": "Resolved",
            "details": "The requested support has been provided and the case is resolved.",
        },
    )
    with app.app_context():
        assert db.session.get(SupportCase, case_id).status == "Closed"
        assert StaffCaseOutcome.query.filter_by(case_id=case_id).count() == 3

    staff_client.post(
        f"/cases/{reassessment_case_id}/staff-outcome",
        data={
            "requested_action": "Reassessment Required",
            "details": "Please reassess this case with the appropriate specialist team.",
        },
    )
    with app.app_context():
        reassessment = StaffCaseOutcome.query.filter_by(
            case_id=reassessment_case_id
        ).one()
        reassessment_outcome_id = reassessment.id
        assert reassessment.state == "pending_admin"
        second_staff_id_text = str(second_staff_id)
    reassigned = admin_client.post(
        f"/cases/{reassessment_case_id}/update",
        data={
            "status": "In Progress",
            "priority": "Normal",
            "assigned_to_id": second_staff_id_text,
            "internal_notes": "",
        },
    )
    assert reassigned.status_code == 302
    with app.app_context():
        case = db.session.get(SupportCase, reassessment_case_id)
        outcome = db.session.get(StaffCaseOutcome, reassessment_outcome_id)
        assert case.assigned_to_id == second_staff_id
        assert case.admin_review_requested is False
        assert outcome.state == "completed"
        assert outcome.reviewed_by_id == User.query.filter_by(username="admin").one().id
        assert CaseAssignment.query.filter_by(
            case_id=reassessment_case_id, action="assigned", staff_id=second_staff_id
        ).count() == 1


def test_student_rating_requires_staff_response_is_private_and_does_not_change_status(app):
    with app.app_context():
        student = User.query.filter_by(username="student").one()
        staff = User.query.filter_by(username="staff").one()
        case = SupportCase(
            student_id=student.id,
            category="Wellbeing",
            description="Synthetic case for satisfaction rating verification.",
            status="In Progress",
            assigned_to_id=staff.id,
        )
        db.session.add(case)
        db.session.flush()
        db.session.add(
            CaseNote(
                case_id=case.id,
                author_id=staff.id,
                note="Synthetic internal note not visible to Student.",
            )
        )
        db.session.commit()
        case_id = case.id

    student_client = app.test_client()
    login(student_client, "student")
    assert student_client.post(
        f"/cases/{case_id}/rating", data={"rating": "5", "feedback": "Early rating."}
    ).status_code == 403

    staff_client = app.test_client()
    login(staff_client, "staff")
    message = "Synthetic staff response with next steps for the Student."
    assert staff_client.post(
        f"/cases/{case_id}/messages", data={"message": message}
    ).status_code == 302
    student_detail = student_client.get(f"/cases/{case_id}")
    assert student_detail.status_code == 200
    assert message.encode() in student_detail.data
    assert b"Test Staff" in student_detail.data
    assert b"rating" in student_detail.data.lower()
    assert b"Synthetic internal note not visible to Student." not in student_detail.data

    feedback = "The response was clear and helped me understand the next steps."
    rated = student_client.post(
        f"/cases/{case_id}/rating",
        data={"rating": "5", "feedback": feedback},
    )
    assert rated.status_code == 302
    duplicate = student_client.post(
        f"/cases/{case_id}/rating",
        data={"rating": "4", "feedback": "Second rating attempt."},
    )
    assert duplicate.status_code == 302
    with app.app_context():
        case = db.session.get(SupportCase, case_id)
        rating = CaseSatisfactionRating.query.filter_by(case_id=case_id).one()
        assert case.status == "In Progress"
        assert rating.rating == 5
        assert rating.student_id == case.student_id
        assert rating.staff_id == case.assigned_to_id
        assert rating.feedback == feedback
        assert CaseSatisfactionRating.query.filter_by(case_id=case_id).count() == 1
        raw_feedback = db.session.connection().exec_driver_sql(
            "SELECT feedback FROM case_satisfaction_ratings WHERE case_id = ?",
            (case_id,),
        ).scalar_one()
        assert feedback not in raw_feedback

    admin_client = app.test_client()
    login(admin_client, "admin")
    admin_ratings = admin_client.get("/admin/ratings")
    assert admin_ratings.status_code == 200
    assert b"5 / 5" in admin_ratings.data
    assert feedback.encode() in admin_ratings.data
    assert feedback.encode() in admin_client.get(f"/cases/{case_id}").data
    staff_dashboard = staff_client.get("/dashboard?worklist=responded")
    assert f"#{case_id}".encode() in staff_dashboard.data
    staff_detail = staff_client.get(f"/cases/{case_id}")
    assert feedback.encode() in staff_detail.data
    assert b"5 / 5" in staff_detail.data
    student_after_rating = student_client.get(f"/cases/{case_id}")
    assert feedback.encode() in student_after_rating.data
    assert b"Submit rating" not in student_after_rating.data
    assert student_client.get("/admin/ratings").status_code == 403


def test_admin_satisfaction_ratings_are_paginated_and_role_restricted(app):
    with app.app_context():
        student = User.query.filter_by(username="student").one()
        staff = User.query.filter_by(username="staff").one()
        for index in range(12):
            case = SupportCase(
                student_id=student.id,
                category="Academic",
                description=f"Synthetic rating pagination case {index} for tests.",
                status="Closed",
                assigned_to_id=staff.id,
            )
            db.session.add(case)
            db.session.flush()
            db.session.add(
                CaseSatisfactionRating(
                    case_id=case.id,
                    student_id=student.id,
                    staff_id=staff.id,
                    rating=(index % 5) + 1,
                    feedback=f"Synthetic rating feedback {index}.",
                )
            )
        db.session.commit()

    admin_client = app.test_client()
    login(admin_client, "admin")
    first_page = admin_client.get("/admin/ratings")
    second_page = admin_client.get("/admin/ratings?page=2")
    assert first_page.status_code == 200
    assert second_page.status_code == 200
    assert b"Page 1 of 2" in first_page.data
    assert b"Page 2 of 2" in second_page.data
    assert first_page.data.count(b"<tr>") == 11
    assert second_page.data.count(b"<tr>") == 3

    staff_client = app.test_client()
    login(staff_client, "staff")
    assert staff_client.get("/admin/ratings").status_code == 403
