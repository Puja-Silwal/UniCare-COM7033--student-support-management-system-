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
        db.drop_all()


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


def test_staff_can_update_unassigned_case(client, app):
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
    response = client.post(f"/cases/{case_id}/update", data={
        "status": "In Progress",
        "internal_notes": "Confidential staff note",
    }, follow_redirects=True)
    assert response.status_code == 200
    with app.app_context():
        case = db.session.get(SupportCase, case_id)
        assert case.status == "In Progress"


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
