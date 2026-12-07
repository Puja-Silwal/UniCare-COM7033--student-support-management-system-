from threading import Thread

import pytest
from playwright.sync_api import sync_playwright
from werkzeug.serving import make_server

from app import create_app, db
from app.models import User


@pytest.fixture
def live_app(tmp_path):
    app = create_app(
        {
            "TESTING": False,
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{(tmp_path / 'e2e.db').as_posix()}",
            "SQLALCHEMY_BINDS": {
                "audit": f"sqlite:///{(tmp_path / 'e2e-audit.db').as_posix()}"
            },
            "RATELIMIT_STORAGE_URI": "memory://",
            "WTF_CSRF_ENABLED": True,
            "SESSION_COOKIE_SECURE": False,
            "SECRET_KEY": "e2e-session-secret",
            "ENCRYPTION_KEY": "e2e-encryption-secret",
        }
    )
    with app.app_context():
        db.create_all()
        student = User(
            username="e2e-student",
            full_name="E2E Student",
            email="e2e-student@example.test",
            role="student",
            student_id="E2E-001",
            course="Computing",
        )
        student.set_password("E2eStudentPass123!")
        staff = User(
            username="e2e-staff",
            full_name="E2E Staff",
            email="e2e-staff@example.test",
            role="staff",
        )
        staff.set_password("E2eStaffPass123!")
        administrator = User(
            username="e2e-admin",
            full_name="E2E Administrator",
            email="e2e-admin@example.test",
            role="administrator",
        )
        administrator.set_password("E2eAdminPass123!")
        db.session.add_all([student, staff, administrator])
        db.session.commit()

    yield app
    with app.app_context():
        db.session.remove()
        for engine in db.engines.values():
            engine.dispose()


@pytest.fixture
def live_server(live_app):
    server = make_server("127.0.0.1", 0, live_app, threaded=True)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        thread.join(timeout=5)


@pytest.fixture(
    params=("chromium", "firefox", "webkit"),
    ids=("chromium", "firefox", "webkit"),
)
def browser(request):
    with sync_playwright() as playwright:
        browser_type = getattr(playwright, request.param)
        instance = browser_type.launch(headless=True)
        yield instance
        instance.close()
