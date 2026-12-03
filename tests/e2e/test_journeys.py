import hashlib
import re
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

import pytest

from app import db
from app.models import PasswordResetToken, User

pytestmark = pytest.mark.e2e


def test_password_reset_back_links(browser, live_server, live_app):
    token = "e2e-password-reset-navigation"
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    with live_app.app_context():
        student = User.query.filter_by(username="e2e-student").one()
        db.session.add(
            PasswordResetToken(
                user_id=student.id,
                token_hash=hashlib.sha256(token.encode("utf-8")).hexdigest(),
                created_at=now,
                expires_at=now + timedelta(minutes=30),
            )
        )
        db.session.commit()

    context = browser.new_context()
    page = context.new_page()
    page.goto(f"{live_server}/forgot-password")
    page.get_by_role("link", name="Back to sign in").click()
    page.wait_for_url(f"{live_server}/login")

    page.goto(f"{live_server}/reset-password/{token}")
    page.get_by_role("link", name="Back to sign in").click()
    page.wait_for_url(f"{live_server}/login")

    response = page.goto(f"{live_server}/reset-password/invalid-token")
    assert response is not None and response.status == 400
    page.get_by_role("link", name="Back to sign in").click()
    page.wait_for_url(f"{live_server}/login")
    context.close()


def _sign_in(page, base_url, role, username, password):
    role_query = f"?role={role}" if role else ""
    page.goto(f"{base_url}/login{role_query}")
    page.get_by_label("Username").fill(username)
    password_field = page.get_by_label("Password", exact=True)
    password_field.fill(password)
    page.get_by_role("button", name="Show password").click()
    assert password_field.get_attribute("type") == "text"
    page.get_by_role("button", name="Hide password").click()
    assert password_field.get_attribute("type") == "password"
    page.get_by_role("button", name="Sign in").click()
    if role == "administrator":
        page.wait_for_url("**/admin/")
    else:
        page.wait_for_url("**/dashboard")


def test_student_staff_admin_case_journey(browser, live_server):
    student_context = browser.new_context()
    student_page = student_context.new_page()
    _sign_in(
        student_page,
        live_server,
        "student",
        "e2e-student",
        "E2eStudentPass123!",
    )
    student_page.get_by_role("main").get_by_role("link", name="New request").click()
    student_page.get_by_role("link", name=re.compile("Financial")).click()
    description = (
        "I need help understanding the financial support options available to me."
    )
    description_field = student_page.get_by_label("How can we support you?")
    student_page.wait_for_function(
        "document.querySelector('#description-count').textContent.includes("
        "'0 of 5,000 characters')"
    )
    assert (
        "0 of 5,000 characters"
        in student_page.locator("#description-count").inner_text()
    )
    description_field.fill(description)
    assert f"{len(description)} of 5,000 characters - minimum met" in (
        student_page.locator("#description-count").inner_text()
    )
    student_page.get_by_role("button", name="Submit request").click()
    student_page.wait_for_url("**/cases/*")
    case_id = urlsplit(student_page.url).path.rsplit("/", 1)[-1]
    assert case_id.isdecimal()
    assert "Financial" in student_page.locator("body").inner_text()

    staff_context = browser.new_context()
    staff_page = staff_context.new_page()
    _sign_in(
        staff_page,
        live_server,
        "staff",
        "e2e-staff",
        "E2eStaffPass123!",
    )
    staff_page.get_by_role("link", name="View").click()
    staff_page.get_by_role("button", name="Assign this case to me").click()
    staff_page.locator("#status").select_option(label="In Progress")
    staff_page.locator("#internal_notes").fill("Synthetic staff-only E2E note.")
    staff_page.get_by_role("button", name="Save changes").click()
    assert "In Progress" in staff_page.locator("body").inner_text()
    assert "Synthetic staff-only E2E note." in staff_page.locator("body").inner_text()

    student_page.goto(f"{live_server}/cases/{case_id}")
    assert (
        "Synthetic staff-only E2E note."
        not in student_page.locator("body").inner_text()
    )

    admin_context = browser.new_context()
    admin_page = admin_context.new_page()
    _sign_in(
        admin_page,
        live_server,
        "administrator",
        "e2e-admin",
        "E2eAdminPass123!",
    )
    assert "Administrator workflow" in admin_page.locator("body").inner_text()
    assert "Manage accounts and roles" in admin_page.locator("body").inner_text()
    assert "Protect accountability" in admin_page.locator("body").inner_text()
    admin_page.goto(f"{live_server}/admin/audit")
    audit_text = admin_page.locator("body").inner_text()
    assert "CASE_CREATED" in audit_text
    assert "CASE_CLAIMED" in audit_text
    assert "CASE_UPDATED" in audit_text
    assert "E2E Staff" in audit_text

    admin_context.close()
    staff_context.close()
    student_context.close()


def test_student_registration_and_role_boundary(browser, live_server):
    context = browser.new_context()
    page = context.new_page()
    page.goto(live_server)
    assert (
        page.get_by_role("link", name="Skip to main content").get_attribute("href")
        == "#main-content"
    )
    assert page.locator("details.faq-item").count() == 4
    page.get_by_text("Who can see my request?", exact=True).click()
    assert (
        "internal staff notes" in page.locator(".faq-item[open]").inner_text().lower()
    )

    page.goto(f"{live_server}/register")
    page.locator("#first_name").fill("New")
    page.locator("#surname").fill("Student")
    page.locator("#student_id").fill("E2E-NEW-001")
    page.locator("#course").fill("Computer Science")
    page.locator("#email").fill("new-student@example.com")
    page.locator("#username").fill("e2e-new")
    password = "E2eNewStudentPass123!"
    page.locator("#password").fill(password)
    page.get_by_role("button", name="Show password").click()
    assert page.locator("#password").get_attribute("type") == "text"
    page.get_by_role("button", name="Hide password").click()
    assert page.locator("#password").get_attribute("type") == "password"
    page.get_by_role("button", name="Create account").click()
    page.wait_for_url("**/login")
    assert "Your student account is ready." in page.locator("body").inner_text()

    _sign_in(page, live_server, None, "e2e-new", password)
    assert "My support requests" in page.locator("body").inner_text()
    response = page.goto(f"{live_server}/admin/users")
    assert response is not None and response.status == 403
    page.goto(f"{live_server}/dashboard")

    page.get_by_role("button", name="Logout").click()
    page.goto(f"{live_server}/register?role=staff")
    page.locator("#role").select_option("staff")
    assert not page.locator("#student_id").evaluate("(field) => field.required")
    assert not page.locator("#course").evaluate("(field) => field.required")
    page.locator("#first_name").fill("Pending")
    page.locator("#surname").fill("Staff")
    page.locator("#email").fill("pending-staff@example.com")
    page.locator("#username").fill("e2e-pending-staff")
    page.locator("#password").fill("PendingStaffPass123!")
    page.get_by_role("button", name="Create account").click()
    page.wait_for_url(f"{live_server}/login?role=staff")
    assert "application has been received" in page.locator("body").inner_text()
    page.locator("#username").fill("e2e-pending-staff")
    page.locator("#password").fill("PendingStaffPass123!")
    page.get_by_role("button", name="Sign in").click()
    assert "Your account is awaiting administrator approval." in (
        page.locator("body").inner_text()
    )
    context.close()


def test_admin_application_requires_existing_admin_approval(browser, live_server):
    context = browser.new_context()
    page = context.new_page()
    username = "e2e-admin-applicant"
    password = "E2eAdminApplicantPass123!"

    page.goto(f"{live_server}/login?role=administrator")
    page.get_by_role("link", name="Apply for an administrator account").click()
    page.wait_for_url(f"{live_server}/register?role=administrator")
    assert page.locator("#role").input_value() == "administrator"
    assert page.locator("[data-student-details]").evaluate(
        "(group) => group.hidden"
    )

    page.locator("#first_name").fill("Pending")
    page.locator("#surname").fill("Administrator")
    page.locator("#email").fill(f"{username}@example.com")
    page.locator("#username").fill(username)
    page.locator("#password").fill(password)
    page.get_by_role("button", name="Submit administrator application").click()
    page.wait_for_url(f"{live_server}/login?role=administrator")
    assert "application has been received" in page.locator("body").inner_text().lower()

    page.locator("#username").fill(username)
    page.locator("#password").fill(password)
    page.get_by_role("button", name="Sign in").click()
    assert "Your account is awaiting administrator approval." in (
        page.locator("body").inner_text()
    )

    _sign_in(
        page,
        live_server,
        "administrator",
        "e2e-admin",
        "E2eAdminPass123!",
    )
    page.goto(f"{live_server}/admin/users?status=pending&role=administrator")
    assert username in page.locator("body").inner_text()
    page.get_by_role("button", name="Approve administrator").click()
    assert "Administrator application approved and activated." in (
        page.locator("body").inner_text()
    )

    page.get_by_role("button", name="Logout").click()
    _sign_in(page, live_server, "administrator", username, password)
    assert "Administrator workflow" in page.locator("body").inner_text()
    context.close()


def test_admin_overview_is_responsive_without_horizontal_overflow(browser, live_server):
    context = browser.new_context(viewport={"width": 390, "height": 844})
    page = context.new_page()

    _sign_in(
        page,
        live_server,
        "administrator",
        "e2e-admin",
        "E2eAdminPass123!",
    )
    page.goto(f"{live_server}/admin/")

    assert "Admin overview" in page.locator("body").inner_text()
    assert page.evaluate(
        "document.documentElement.scrollWidth <= window.innerWidth"
    )

    context.close()
