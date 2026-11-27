import sqlite3
from datetime import datetime, timezone

import pytest
from sqlalchemy.exc import IntegrityError

from app import create_app, db
from app.crypto import EncryptedText
from app.models import (
    AuditLog,
    CaseAssignment,
    CaseHistory,
    CaseNote,
    SupportCase,
    User,
)


@pytest.fixture
def app():
    app = create_app({
        "TESTING": True,
        "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
        "WTF_CSRF_ENABLED": False,
        "SECRET_KEY": "test-secret",
        "ENCRYPTION_KEY": "test-encryption-key",
    })
    with app.app_context():
        db.create_all()
        student = User(username="student", full_name="Test Student",
                       email="student@example.com", role="student",
                       student_id="U123", course="Computing")
        student.set_password("StudentPass123!")
        staff = User(username="staff", full_name="Test Staff",
                     email="staff@example.com", role="staff")
        staff.set_password("StaffPass123!")
        admin = User(username="admin", full_name="Test Admin",
                     email="admin@example.com", role="administrator")
        admin.set_password("AdminPass123!")
        db.session.add_all([student, staff, admin])
        db.session.commit()
    yield app
    with app.app_context():
        db.session.remove()
        db.drop_all()
        db.engine.dispose()


@pytest.fixture
def client(app):
    return app.test_client()


def login(client, username):
    return client.post("/login", data={
        "username": username,
        "password": {
            "student": "StudentPass123!",
            "staff": "StaffPass123!",
            "admin": "AdminPass123!",
        }[username],
    })


def test_login_and_password_hash(app):
    with app.app_context():
        student = User.query.filter_by(username="student").one()
        assert student.check_password("StudentPass123!")
        assert not student.check_password("wrong-password")
        assert student.password_hash != "StudentPass123!"


def test_role_portal_selection_and_role_matched_login(client):
    response = client.get("/")
    assert response.status_code == 200
    assert b"Student" in response.data
    assert b"Staff" in response.data
    assert b"Admin" in response.data

    response = client.get("/login?role=staff")
    assert b"Staff sign in" in response.data
    assert b"Create an account" not in response.data

    response = client.post("/login", data={
        "role": "staff",
        "username": "student",
        "password": "StudentPass123!",
    })
    assert response.status_code == 200
    assert b"Invalid username, password or account type." in response.data
    assert client.get("/dashboard").status_code == 302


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
    response = client.post("/login", data={
        "username": "student",
        "password": "incorrect-password",
    })
    assert response.status_code == 200

    login(client, "student")
    response = client.post("/logout")
    assert response.status_code == 302
    response = client.get("/dashboard")
    assert response.status_code == 302
    assert response.location.startswith("/login?next=")


def test_csrf_rejects_post_without_token():
    csrf_app = create_app({
        "TESTING": True,
        "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
        "SECRET_KEY": "csrf-test-secret",
        "ENCRYPTION_KEY": "csrf-test-encryption-key",
        "WTF_CSRF_ENABLED": True,
    })
    try:
        response = csrf_app.test_client().post("/login", data={
            "username": "student",
            "password": "StudentPass123!",
        })
        assert response.status_code == 400
    finally:
        with csrf_app.app_context():
            db.session.remove()
            db.drop_all()
            db.engine.dispose()


def test_app_requires_secret_keys(monkeypatch):
    monkeypatch.delenv("SECRET_KEY", raising=False)
    monkeypatch.delenv("ENCRYPTION_KEY", raising=False)
    with pytest.raises(RuntimeError, match="Configure SECRET_KEY and ENCRYPTION_KEY"):
        create_app({"SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:"})


def test_student_can_register_and_sign_in(client, app):
    response = client.post("/register", data={
        "first_name": "New",
        "surname": "Student",
        "student_id": "U456",
        "course": "Nursing",
        "study_level": "Undergraduate",
        "phone_number": "0113 555 0100",
        "email": "new.student@example.com",
        "username": "new.student",
        "password": "NewStudentPass123!",
    })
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

    response = client.post("/login", data={
        "username": "new.student",
        "password": "NewStudentPass123!",
    })
    assert response.status_code == 302


def test_registration_rejects_invalid_input(client, app):
    response = client.post("/register", data={
        "full_name": "Invalid Student",
        "student_id": "U789",
        "course": "Nursing",
        "email": "not-an-email",
        "username": "x",
        "password": "short",
    })
    assert response.status_code == 200
    with app.app_context():
        assert User.query.filter_by(student_id="U789").first() is None


def test_registration_rejects_duplicate_student_id(client, app):
    response = client.post("/register", data={
        "full_name": "Another Student",
        "student_id": "U123",
        "course": "Nursing",
        "email": "another@example.com",
        "username": "another.student",
        "password": "AnotherStudentPass123!",
    })
    assert response.status_code == 200
    with app.app_context():
        assert User.query.filter_by(username="another.student").first() is None


def test_student_can_create_case(client, app):
    login(client, "student")
    response = client.post("/cases/new", data={
        "category": "Academic",
        "description": "I need support with my upcoming assessment and study plan.",
    }, follow_redirects=True)
    assert response.status_code == 200
    with app.app_context():
        assert SupportCase.query.count() == 1
        stored_description = db.session.execute(
            db.text("SELECT description FROM support_case")
        ).scalar_one()
        assert stored_description != "I need support with my upcoming assessment and study plan."
        assert SupportCase.query.one().description == "I need support with my upcoming assessment and study plan."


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

    with sqlite3.connect(legacy_path) as connection:
        connection.executescript(
            """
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
            """
        )
        connection.execute(
            'INSERT INTO "user" VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
            (1, "legacy.student", "Asha Student", "asha@example.com", "hash",
             "student", "U100", "Computing", 1, now),
        )
        connection.execute(
            'INSERT INTO "user" VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
            (2, "legacy.staff", "Sam Support", "sam@example.com", "hash",
             "staff", None, None, 1, now),
        )
        connection.execute(
            "INSERT INTO support_case VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (1, 1, "Academic", encrypted_description, "In Progress", 2,
             encrypted_note, now, now),
        )
        connection.executemany(
            "INSERT INTO audit_log VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (1, 1, "CASE_CREATED", "SupportCase", 1, None, now, None),
                (2, 2, "CASE_CLAIMED", "SupportCase", 1, None, now, None),
                (3, 2, "CASE_UPDATED", "SupportCase", 1,
                 "Status changed to In Progress", now, None),
            ],
        )

    database_uri = "sqlite:///" + str(legacy_path).replace("\\", "\\\\")
    migrated_app = create_app({
        "TESTING": True,
        "SQLALCHEMY_DATABASE_URI": database_uri,
        "SECRET_KEY": "migration-test-secret",
        "ENCRYPTION_KEY": app.config["ENCRYPTION_KEY"],
        "WTF_CSRF_ENABLED": False,
    })
    try:
        with migrated_app.app_context():
            student = User.query.filter_by(username="legacy.student").one()
            case = SupportCase.query.one()
            assert (student.first_name, student.surname) == ("Asha", "Student")
            assert student.full_name == "Asha Student"
            assert case.description == "Legacy case description retained after migration."
            assert CaseNote.query.one().note == "Legacy internal note retained after migration."
            assert CaseHistory.query.filter_by(case_id=case.id).count() == 3
            assert CaseAssignment.query.filter_by(
                case_id=case.id, action="assigned", staff_id=2
            ).count() == 1
            assert AuditLog.query.count() == 3
            columns = {row[1] for row in db.session.execute(
                db.text('PRAGMA table_info("user")')
            )}
            case_columns = {row[1] for row in db.session.execute(
                db.text("PRAGMA table_info(support_case)")
            )}
            assert "full_name" not in columns
            assert {"first_name", "surname", "phone_number", "study_level"} <= columns
            assert "internal_notes" not in case_columns

            from app.migrations import upgrade_schema

            assert upgrade_schema(db.engine) is None
            assert CaseHistory.query.count() == 3
            assert CaseNote.query.count() == 1

        assert list(tmp_path.glob("legacy.before-schema-v1.*.db"))
    finally:
        with migrated_app.app_context():
            db.session.remove()
            db.engine.dispose()


def test_case_dashboard_search_and_date_filters(client):
    login(client, "student")
    client.post("/cases/new", data={
        "category": "Academic",
        "description": "I need advice about my upcoming assessment.",
    })
    client.post("/cases/new", data={
        "category": "Financial",
        "description": "I need advice about a financial concern.",
    })

    response = client.get(
        "/dashboard?q=Academic&category=Academic&status=New"
        "&from_date=2020-01-01&to_date=2100-01-01"
    )
    assert response.status_code == 200
    assert b"#1" in response.data
    assert b"#2" not in response.data
    assert client.get("/dashboard?from_date=2030-01-01&to_date=2020-01-01").status_code == 400


def test_staff_can_search_authorised_cases(client):
    login(client, "student")
    client.post("/cases/new", data={
        "category": "Academic",
        "description": "I need advice about my upcoming assessment.",
    })
    client.post("/logout")
    login(client, "staff")
    response = client.get("/dashboard?q=Test%20Student&category=Academic&status=New")
    assert response.status_code == 200
    assert b"#1" in response.data
    assert b"Test Student" in response.data


def test_student_can_edit_new_unassigned_case_and_see_safe_history(client, app):
    login(client, "student")
    client.post("/cases/new", data={
        "category": "Academic",
        "description": "I need advice about my upcoming assessment.",
    })
    with app.app_context():
        case = SupportCase.query.one()
        case_id = case.id
        db.session.add(CaseNote(
            case_id=case.id,
            author_id=User.query.filter_by(username="staff").one().id,
            note="Internal note must not be shown to student.",
        ))
        db.session.commit()

    response = client.post(f"/cases/{case_id}/edit", data={
        "category": "Wellbeing",
        "description": "I would like to discuss a wellbeing concern privately.",
    })
    assert response.status_code == 302
    response = client.get(f"/cases/{case_id}")
    assert b"Request details updated" in response.data
    assert b"Internal note must not be shown to student." not in response.data
    with app.app_context():
        case = db.session.get(SupportCase, case_id)
        assert case.category == "Wellbeing"
        assert case.description == "I would like to discuss a wellbeing concern privately."
        assert CaseHistory.query.filter_by(
            case_id=case_id, update_description="Request details updated"
        ).count() == 1


def test_student_can_withdraw_new_case_without_deleting_history(client, app):
    login(client, "student")
    client.post("/cases/new", data={
        "category": "Financial",
        "description": "I need advice about a financial concern.",
    })
    with app.app_context():
        case_id = SupportCase.query.one().id

    response = client.post(f"/cases/{case_id}/withdraw")
    assert response.status_code == 302
    with app.app_context():
        case = db.session.get(SupportCase, case_id)
        assert case.status == "Withdrawn"
        assert AuditLog.query.filter_by(
            target_type="SupportCase",
            target_id=case_id,
            action="CASE_WITHDRAWN",
        ).count() == 1
    response = client.get("/dashboard?status=Withdrawn")
    assert response.status_code == 200
    assert b"Withdrawn" in response.data
    client.post("/logout")
    login(client, "staff")
    assert b"#1" not in client.get("/dashboard").data
    assert client.get(f"/cases/{case_id}").status_code == 403
    assert client.post(f"/cases/{case_id}/claim").status_code == 403


def test_student_cannot_edit_another_students_case(client, app):
    login(client, "student")
    with app.app_context():
        other_student = User(username="other", full_name="Other Student",
                             email="other@example.com", role="student")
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
    assert client.post("/cases/1/update", data={
        "status": "Closed",
        "internal_notes": "not permitted",
    }).status_code == 403


def test_student_case_submission_rejects_invalid_category(client, app):
    login(client, "student")
    response = client.post("/cases/new", data={
        "category": "Unknown",
        "description": "This request has a valid length but invalid category.",
    })
    assert response.status_code == 200
    with app.app_context():
        assert SupportCase.query.count() == 0


def test_student_cannot_view_another_students_case(client, app):
    login(client, "student")
    with app.app_context():
        other = User(username="other", full_name="Other Student",
                     email="other@example.com", role="student")
        other.set_password("OtherPass123!")
        db.session.add(other)
        db.session.flush()
        case = SupportCase(student_id=other.id, category="Wellbeing",
                           description="Private other student support request.")
        db.session.add(case)
        db.session.commit()
        case_id = case.id
    response = client.get(f"/cases/{case_id}")
    assert response.status_code == 403


def test_staff_can_claim_and_update_unassigned_case(client, app):
    login(client, "student")
    client.post("/cases/new", data={
        "category": "Financial",
        "description": "I would like confidential advice about a financial concern.",
    })
    client.post("/logout")
    login(client, "staff")
    with app.app_context():
        case = SupportCase.query.first()
        case_id = case.id
    response = client.post(f"/cases/{case_id}/claim", follow_redirects=True)
    assert response.status_code == 200
    response = client.post(f"/cases/{case_id}/update", data={
        "status": "In Progress",
        "internal_notes": "Confidential staff note",
    }, follow_redirects=True)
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
        assert CaseAssignment.query.filter_by(
            case_id=case_id, action="assigned"
        ).count() == 1
        assert CaseHistory.query.filter_by(
            case_id=case_id, new_status="In Progress"
        ).count() == 1


def test_staff_cannot_claim_case_assigned_to_another_staff(client, app):
    login(client, "student")
    client.post("/cases/new", data={
        "category": "Academic",
        "description": "I need support with my upcoming assessment and study plan.",
    })
    with app.app_context():
        other_staff = User(username="otherstaff", full_name="Other Staff",
                           email="otherstaff@example.com", role="staff")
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
    client.post("/cases/new", data={
        "category": "Academic",
        "description": "I need support with my upcoming assessment and study plan.",
    })
    with app.app_context():
        other_staff = User(username="otherstaff", full_name="Other Staff",
                           email="otherstaff@example.com", role="staff")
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
    client.post("/cases/new", data={
        "category": "Academic",
        "description": "I need support with my upcoming assessment and study plan.",
    })
    with app.app_context():
        staff_user = User.query.filter_by(username="staff").one()
        case = SupportCase.query.first()
        case.assigned_to_id = staff_user.id
        case_id = case.id
        db.session.commit()
        other_staff = User(username="otherstaff", full_name="Other Staff",
                           email="otherstaff@example.com", role="staff")
        other_staff.set_password("OtherStaffPass123!")
        db.session.add(other_staff)
        db.session.commit()
        other_staff_id = other_staff.id

    client.post("/logout")
    login(client, "staff")
    response = client.post(f"/cases/{case_id}/update", data={
        "status": "In Progress",
        "internal_notes": "Case update",
        "assigned_to_id": str(other_staff_id),
    }, follow_redirects=True)
    assert response.status_code == 200
    with app.app_context():
        case = db.session.get(SupportCase, case_id)
        assert case.assigned_to_id == User.query.filter_by(username="staff").one().id


def test_administrator_assignment_changes_are_recorded(client, app):
    login(client, "student")
    client.post("/cases/new", data={
        "category": "Academic",
        "description": "I need support with an upcoming assessment deadline.",
    })
    with app.app_context():
        case_id = SupportCase.query.one().id
        staff_id = User.query.filter_by(username="staff").one().id

    client.post("/logout")
    login(client, "admin")
    response = client.post(f"/cases/{case_id}/update", data={
        "status": "New",
        "assigned_to_id": str(staff_id),
    }, follow_redirects=True)
    assert response.status_code == 200
    response = client.post(f"/cases/{case_id}/update", data={
        "status": "In Progress",
        "assigned_to_id": "",
    }, follow_redirects=True)
    assert response.status_code == 200
    assert b"Assignment history" in response.data

    with app.app_context():
        case = db.session.get(SupportCase, case_id)
        assert case.assigned_to_id is None
        assert CaseAssignment.query.filter_by(
            case_id=case_id, staff_id=staff_id, action="assigned"
        ).count() == 1
        assert CaseAssignment.query.filter_by(
            case_id=case_id, staff_id=staff_id, action="unassigned"
        ).count() == 1


def test_administrator_can_create_and_disable_user(client, app):
    login(client, "admin")
    response = client.post("/admin/users/new", data={
        "username": "newstudent",
        "first_name": "New",
        "surname": "Student",
        "email": "newstudent@example.com",
        "password": "LongPassword123!",
        "role": "student",
        "student_id": "U999",
        "course": "Nursing",
        "study_level": "Undergraduate",
        "phone_number": "0113 555 0199",
    }, follow_redirects=True)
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


def test_administrator_can_search_and_filter_users(client):
    login(client, "admin")
    response = client.get("/admin/users?q=Test&role=student&status=active")
    assert response.status_code == 200
    assert b"Test Student" in response.data
    assert b"Test Staff" not in response.data


def test_administrator_can_change_user_role(client, app):
    login(client, "admin")
    response = client.post("/admin/users/1/role", data={"role": "staff"},
                          follow_redirects=True)
    assert response.status_code == 200
    with app.app_context():
        assert db.session.get(User, 1).role == "staff"


def test_administrator_cannot_change_own_role(client, app):
    login(client, "admin")
    response = client.post("/admin/users/3/role", data={"role": "student"},
                          follow_redirects=True)
    assert response.status_code == 200
    with app.app_context():
        admin = User.query.filter_by(username="admin").one()
        assert admin.role == "administrator"
