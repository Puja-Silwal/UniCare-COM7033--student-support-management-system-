import re
from urllib.parse import urlsplit

import pytest

pytestmark = pytest.mark.e2e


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
    context.close()
