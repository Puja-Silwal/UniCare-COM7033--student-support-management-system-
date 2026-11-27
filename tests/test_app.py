import pytest

from app import create_app, db
from app.models import SupportCase, User


@pytest.fixture
def app():
    app = create_app({
        "TESTING": True,
        "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
        "WTF_CSRF_ENABLED": False,
        "SECRET_KEY": "test-secret",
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


def test_student_can_register_and_sign_in(client, app):
    response = client.post("/register", data={
        "full_name": "New Student",
        "student_id": "U456",
        "course": "Nursing",
        "email": "new.student@example.com",
        "username": "new.student",
        "password": "NewStudentPass123!",
    })
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/login")

    with app.app_context():
        user = User.query.filter_by(username="new.student").one()
        assert user.role == "student"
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


def test_administrator_can_create_and_disable_user(client, app):
    login(client, "admin")
    response = client.post("/admin/users/new", data={
        "username": "newstudent",
        "full_name": "New Student",
        "email": "newstudent@example.com",
        "password": "LongPassword123!",
        "role": "student",
        "student_id": "U999",
        "course": "Nursing",
    }, follow_redirects=True)
    assert response.status_code == 200
    with app.app_context():
        user = User.query.filter_by(username="newstudent").one()
        user_id = user.id
    response = client.post(f"/admin/users/{user_id}/toggle", follow_redirects=True)
    assert response.status_code == 200
    with app.app_context():
        assert not db.session.get(User, user_id).is_active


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
