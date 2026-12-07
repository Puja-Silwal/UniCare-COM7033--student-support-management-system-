import hashlib
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

import pytest

from app import db
from app.models import (
    AuditLog,
    CaseAssignment,
    CaseHistory,
    CaseNote,
    DepartmentCategory,
    PasswordResetToken,
    StaffCaseOutcome,
    SupportCase,
    SupportDepartment,
    User,
)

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
    page.get_by_label("Username or email").fill(username)
    password_field = page.get_by_label("Password", exact=True)
    password_field.fill(password)
    page.locator('button[aria-controls="password"]').click()
    assert password_field.get_attribute("type") == "text"
    page.locator('button[aria-controls="password"]').click()
    assert password_field.get_attribute("type") == "password"
    page.get_by_role("button", name="Sign in").click()
    if role == "administrator":
        page.wait_for_url("**/admin/")
    else:
        page.wait_for_url("**/dashboard")


def _click_post_and_wait(page, button, path, timeout=10000):
    with page.expect_response(
        lambda response: response.request.method == "POST"
        and urlsplit(response.url).path == path,
        timeout=timeout,
    ) as response_info:
        button.click(no_wait_after=True, timeout=timeout)
    return response_info.value


def _capture_evidence(browser, page, filename):
    if (
        os.environ.get("UNICARE_CAPTURE_ADMIN_EVIDENCE") != "1"
        or browser.browser_type.name != "chromium"
    ):
        return
    screenshot_path = (
        Path(__file__).resolve().parents[2] / "docs" / "evidence" / filename
    )
    if not screenshot_path.exists():
        page.screenshot(path=str(screenshot_path), full_page=True)


def test_logout_other_devices_keeps_current_browser_and_rejects_stale_cookie(
    browser, live_server, live_app
):
    active_context = browser.new_context()
    other_context = browser.new_context()
    active_page = active_context.new_page()
    other_page = other_context.new_page()
    credentials = ("e2e-student", "E2eStudentPass123!")

    _sign_in(active_page, live_server, "student", *credentials)
    _sign_in(other_page, live_server, "student", *credentials)

    active_page.goto(f"{live_server}/account")
    assert active_page.get_by_role("heading", name="Account settings").is_visible()
    revoke_form = active_page.locator('form[action="/account/sessions/revoke"]')
    assert revoke_form.is_visible()
    _capture_evidence(browser, active_page, "33-account-security-sessions.png")
    password_field = revoke_form.locator('input[name="current_password"]')

    password_field.fill("IncorrectSyntheticPassword123!")
    rejected_response = _click_post_and_wait(
        active_page,
        revoke_form.get_by_role("button", name="Log out of all other devices"),
        "/account/sessions/revoke",
    )
    assert rejected_response.status == 302
    active_page.get_by_text(
        "Current password is incorrect. Other devices remain signed in.", exact=True
    ).wait_for()
    other_page.goto(f"{live_server}/account")
    assert other_page.get_by_role("heading", name="Account settings").is_visible()

    password_field.fill(credentials[1])
    success_response = _click_post_and_wait(
        active_page,
        revoke_form.get_by_role("button", name="Log out of all other devices"),
        "/account/sessions/revoke",
    )
    assert success_response.status == 302
    active_page.get_by_text(
        "You have been signed out of all other devices.", exact=True
    ).wait_for()
    assert active_page.get_by_role("heading", name="Account settings").is_visible()

    other_response = other_page.goto(f"{live_server}/account")
    assert other_response is not None and other_response.status == 200
    assert urlsplit(other_page.url).path == "/login"
    assert other_page.get_by_label("Username or email").is_visible()

    with live_app.app_context():
        user = User.query.filter_by(username=credentials[0]).one()
        assert user.session_version == 1
        event = AuditLog.query.filter_by(
            actor_id=user.id, action="OTHER_SESSIONS_REVOKED"
        ).one()
        assert event.target_id == user.id
        assert event.details is None

    other_context.close()
    active_context.close()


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
    student_page.goto(f"{live_server}/cases/new")
    student_page.get_by_role("link", name=re.compile("Financial")).click()
    description = (
        "I need help understanding the financial support options available to me."
    )
    description_field = student_page.get_by_label("How can we support you?")
    student_page.locator("#description-count").wait_for()
    assert (
        "0 of 5,000 characters"
        in student_page.locator("#description-count").inner_text()
    )
    description_field.fill(description)
    assert f"{len(description)} of 5,000 characters - minimum met" in (
        student_page.locator("#description-count").inner_text()
    )
    create_response = _click_post_and_wait(
        student_page,
        student_page.get_by_role("button", name="Submit request"),
        "/cases/new",
    )
    assert create_response.status == 302
    student_page.wait_for_url(re.compile(r"/cases/\d+$"))
    case_id = urlsplit(student_page.url).path.rsplit("/", 1)[-1]
    assert case_id.isdecimal()
    assert "Financial" in student_page.locator("body").inner_text()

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
    admin_page.goto(f"{live_server}/cases/{case_id}")
    admin_page.locator("#assigned_to_id").select_option(label="E2E Staff")
    assignment_response = _click_post_and_wait(
        admin_page,
        admin_page.get_by_role("button", name="Save changes"),
        f"/cases/{case_id}/update",
    )
    assert assignment_response.status == 302
    admin_page.locator("dl.case-details").get_by_text(
        "E2E Staff", exact=True
    ).wait_for()
    assert admin_page.locator("dl.case-details").get_by_text(
        "Assigned", exact=True
    ).is_visible()

    staff_context = browser.new_context()
    staff_page = staff_context.new_page()
    _sign_in(
        staff_page,
        live_server,
        "staff",
        "e2e-staff",
        "E2eStaffPass123!",
    )
    staff_page.get_by_role("link", name="View", exact=True).click()
    assert f"#{case_id}" in staff_page.locator("body").inner_text()
    staff_page.locator("#status").select_option(label="In Progress")
    staff_page.locator("#internal_notes").fill("Synthetic staff-only E2E note.")
    update_response = _click_post_and_wait(
        staff_page,
        staff_page.get_by_role("button", name="Save changes"),
        f"/cases/{case_id}/update",
    )
    assert update_response.status == 302
    case_status = staff_page.locator("dl.case-details dt").filter(
        has_text="Status"
    ).locator("xpath=following-sibling::dd[1]")
    case_status.wait_for()
    assert case_status.inner_text() == "In Progress"
    staff_page.get_by_text("Synthetic staff-only E2E note.", exact=True).wait_for()
    assert "In Progress" in staff_page.locator("body").inner_text()
    assert "Synthetic staff-only E2E note." in staff_page.locator("body").inner_text()

    staff_reply = "Synthetic staff response: I am reviewing your support request."
    staff_page.locator("#message").fill(staff_reply)
    message_response = _click_post_and_wait(
        staff_page,
        staff_page.get_by_role("button", name="Send message"),
        f"/cases/{case_id}/messages",
    )
    assert message_response.status == 302
    staff_page.locator("dl.case-details").get_by_text(
        "Responded", exact=True
    ).wait_for()
    assert staff_page.locator("dl.case-details").get_by_text(
        "In Progress", exact=True
    ).is_visible()
    staff_message = staff_page.locator(".staff-record").filter(has_text=staff_reply)
    staff_message.wait_for()
    assert "E2E Staff" in staff_message.inner_text()
    assert re.search(
        r"\d{2} [A-Za-z]{3} \d{4}, \d{2}:\d{2}", staff_message.inner_text()
    )

    student_page.reload()
    student_page.locator("dl.case-details").get_by_text(
        "In Progress", exact=True
    ).wait_for()
    student_page.get_by_text(staff_reply, exact=True).wait_for()
    assert "Status changed to In Progress" in student_page.locator(
        ".history-panel"
    ).inner_text()
    assert (
        "Synthetic staff-only E2E note."
        not in student_page.locator("body").inner_text()
    )

    admin_page.goto(f"{live_server}/dashboard?assignment=assigned")
    admin_case_row = admin_page.locator("tbody tr").filter(
        has_text=f"#{case_id}"
    )
    admin_case_row.wait_for()
    assert "In Progress" in admin_case_row.inner_text()
    assert "E2E Staff" in admin_case_row.inner_text()
    admin_page.goto(f"{live_server}/cases/{case_id}")
    admin_page.locator("dl.case-details").get_by_text(
        "In Progress", exact=True
    ).wait_for()
    assert "E2E Staff" in admin_page.locator("dl.case-details").first.inner_text()
    status_history = admin_page.locator(".history-panel .case-timeline li").filter(
        has_text="Status changed to In Progress"
    )
    status_history.wait_for()
    assert "E2E Staff" in status_history.inner_text()
    assert status_history.locator("time[datetime]").count() == 1
    assert "Assignment history" in admin_page.locator("body").inner_text()
    assert "assigned by E2E Administrator" in admin_page.locator(
        "body"
    ).inner_text()
    admin_page.goto(f"{live_server}/admin/audit")
    audit_text = admin_page.locator("body").inner_text()
    assert "CASE_CREATED" in audit_text
    assert "CASE_UPDATED" in audit_text
    assert "CASE_MESSAGE_SENT" in audit_text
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
    page.locator("#confirm_password").fill(password)
    page.locator('button[aria-controls="password"]').click()
    assert page.locator("#password").get_attribute("type") == "text"
    page.locator('button[aria-controls="password"]').click()
    assert page.locator("#password").get_attribute("type") == "password"
    page.get_by_role("button", name="Create account").click()
    page.wait_for_url("**/login")
    assert "Your student account is ready." in page.locator("body").inner_text()

    _sign_in(page, live_server, None, "e2e-new", password)
    assert "My support requests" in page.locator("body").inner_text()
    response = page.goto(f"{live_server}/admin/users")
    assert response is not None and response.status == 403
    page.goto(f"{live_server}/dashboard")

    logout_response = _click_post_and_wait(
        page, page.get_by_role("button", name="Logout"), "/logout"
    )
    assert logout_response.status == 302
    page.wait_for_url(f"{live_server}/login")
    page.goto(f"{live_server}/register?role=staff")
    page.locator("#role").select_option("staff")
    assert not page.locator("#student_id").evaluate("(field) => field.required")
    assert not page.locator("#course").evaluate("(field) => field.required")
    page.locator("#first_name").fill("Pending")
    page.locator("#surname").fill("Staff")
    page.locator("#email").fill("pending-staff@example.com")
    page.locator("#username").fill("e2e-pending-staff")
    page.locator("#password").fill("PendingStaffPass123!")
    page.locator("#confirm_password").fill("PendingStaffPass123!")
    page.get_by_role("button", name="Create account").click()
    page.wait_for_url(f"{live_server}/login?role=staff")
    assert "application has been received" in page.locator("body").inner_text()
    page.locator("#username").fill("e2e-pending-staff")
    page.locator("#password").fill("PendingStaffPass123!")
    pending_login_response = _click_post_and_wait(
        page, page.get_by_role("button", name="Sign in"), "/login"
    )
    assert pending_login_response.status == 200
    page.get_by_text(
        "Your account is awaiting administrator approval."
    ).wait_for()
    assert "Your account is awaiting administrator approval." in (
        page.locator("body").inner_text()
    )
    context.close()


def test_admin_profile_edit_submits_and_persists_in_browser(
    browser, live_server, live_app
):
    with live_app.app_context():
        staff_id = User.query.filter_by(username="e2e-staff").one().id

    context = browser.new_context()
    page = context.new_page()
    _sign_in(
        page,
        live_server,
        "administrator",
        "e2e-admin",
        "E2eAdminPass123!",
    )
    profile_path = f"/admin/users/{staff_id}/profile"
    page.goto(f"{live_server}{profile_path}")
    page.locator("#username").fill("e2e-staff-updated")
    page.locator("#first_name").fill("Morgan")
    page.locator("#surname").fill("Support")
    page.locator("#email").fill("morgan.support@example.com")
    page.locator("#phone_number").fill("01135550123")

    save_response = _click_post_and_wait(
        page,
        page.get_by_role("button", name="Save profile"),
        profile_path,
    )
    assert save_response.status == 302
    page.wait_for_url(f"{live_server}{profile_path}")
    page.get_by_text("User profile updated.", exact=True).wait_for()
    assert page.locator("#username").input_value() == "e2e-staff-updated"

    page.reload()
    assert page.locator("#username").input_value() == "e2e-staff-updated"
    assert page.locator("#first_name").input_value() == "Morgan"
    assert page.locator("#surname").input_value() == "Support"
    assert page.locator("#email").input_value() == "morgan.support@example.com"
    assert page.locator("#phone_number").input_value() == "01135550123"

    with live_app.app_context():
        saved_staff = db.session.get(User, staff_id)
        assert saved_staff.username == "e2e-staff-updated"
        assert saved_staff.email == "morgan.support@example.com"
        assert saved_staff.role == "staff"
        assert saved_staff.is_active and saved_staff.is_approved
    _capture_evidence(browser, page, "28-admin-profile-edited.png")

    context.close()


def test_student_and_staff_self_profile_updates_persist_in_browser(
    browser, live_server, live_app
):
    with live_app.app_context():
        staff = User.query.filter_by(username="e2e-staff").one()
        staff_id = staff.id
        department = SupportDepartment(name="E2E Profile Support Department")
        db.session.add(department)
        db.session.flush()
        db.session.add(
            DepartmentCategory(department_id=department.id, category="Academic")
        )
        staff.department_id = department.id
        department_id = department.id
        db.session.commit()

    context = browser.new_context()
    page = context.new_page()
    _sign_in(
        page,
        live_server,
        "student",
        "e2e-student",
        "E2eStudentPass123!",
    )
    page.get_by_role("link", name="Account", exact=True).click()
    page.wait_for_url("**/account")
    assert page.locator('input[name="student_id"]').count() == 0
    page.get_by_label("Username").fill("e2e-student-updated")
    page.get_by_label("First name").fill("Alex")
    page.get_by_label("Surname").fill("Taylor")
    page.get_by_label("Email address").fill("alex.taylor@example.com")
    page.get_by_label("Phone number (optional)").fill("07000000001")
    page.get_by_label("Course / programme").fill("Secure Systems")
    page.get_by_label("Study level").select_option(label="Undergraduate")
    with page.expect_navigation(url=re.compile(r"/account$"), wait_until="domcontentloaded"):
        student_save = _click_post_and_wait(
            page,
            page.get_by_role("button", name="Save profile"),
            "/account/profile",
        )
    assert student_save.status == 302
    student_feedback = page.locator("body").inner_text()
    assert "Your profile was updated." in student_feedback, student_feedback
    page.reload()
    assert page.get_by_label("Username").input_value() == "e2e-student-updated"
    assert page.get_by_label("Email address").input_value() == "alex.taylor@example.com"
    assert page.get_by_text("Student ID:").is_visible()
    _capture_evidence(browser, page, "31-student-self-profile.png")

    page.get_by_role("button", name="Logout").click()
    page.wait_for_url("**/login")
    _sign_in(
        page,
        live_server,
        "student",
        "e2e-student-updated",
        "E2eStudentPass123!",
    )
    page.get_by_role("link", name="Account", exact=True).click()
    page.wait_for_url("**/account")
    assert page.get_by_label("First name").input_value() == "Alex"

    page.get_by_role("button", name="Logout").click()
    page.wait_for_url("**/login")
    _sign_in(
        page,
        live_server,
        "staff",
        "e2e-staff",
        "E2eStaffPass123!",
    )
    page.get_by_role("link", name="Account", exact=True).click()
    page.wait_for_url("**/account")
    assert page.get_by_text("E2E Profile Support Department").is_visible()
    assert page.get_by_text("Staff ID:").is_visible()
    page.get_by_label("Username").fill("e2e-staff-updated")
    page.get_by_label("First name").fill("Sam")
    page.get_by_label("Surname").fill("Rivera")
    page.get_by_label("Email address").fill("sam.rivera@example.com")
    page.get_by_label("Phone number (optional)").fill("07000000002")
    with page.expect_navigation(url=re.compile(r"/account$"), wait_until="domcontentloaded"):
        staff_save = _click_post_and_wait(
            page,
            page.get_by_role("button", name="Save profile"),
            "/account/profile",
        )
    assert staff_save.status == 302
    staff_feedback = page.locator("body").inner_text()
    assert "Your profile was updated." in staff_feedback, staff_feedback
    page.reload()
    assert page.get_by_label("First name").input_value() == "Sam"
    assert page.get_by_label("Email address").input_value() == "sam.rivera@example.com"
    assert page.get_by_text("E2E Profile Support Department").is_visible()
    _capture_evidence(browser, page, "32-staff-self-profile.png")

    page.get_by_role("button", name="Logout").click()
    page.wait_for_url("**/login")
    _sign_in(
        page,
        live_server,
        "staff",
        "e2e-staff-updated",
        "E2eStaffPass123!",
    )
    with live_app.app_context():
        saved_staff = db.session.get(User, staff_id)
        assert saved_staff.department_id == department_id
        assert [entry.category for entry in saved_staff.department.categories] == [
            "Academic"
        ]

    admin_context = browser.new_context()
    admin_page = admin_context.new_page()
    _sign_in(
        admin_page,
        live_server,
        "administrator",
        "e2e-admin",
        "E2eAdminPass123!",
    )
    admin_page.goto(f"{live_server}/admin/users/{staff_id}/profile")
    assert admin_page.locator("#username").input_value() == "e2e-staff-updated"
    assert admin_page.locator("#email").input_value() == "sam.rivera@example.com"
    assert admin_page.get_by_text("E2E Profile Support Department").is_visible()
    assert admin_page.get_by_text("Academic", exact=True).is_visible()
    assert "E2eStaffPass123!" not in admin_page.locator("body").inner_text()
    with live_app.app_context():
        student_id = User.query.filter_by(username="e2e-student-updated").one().id
    admin_page.goto(f"{live_server}/admin/users/{student_id}/profile")
    assert admin_page.locator("#username").input_value() == "e2e-student-updated"
    assert admin_page.locator("#email").input_value() == "alex.taylor@example.com"
    assert admin_page.get_by_label("First name").input_value() == "Alex"

    admin_context.close()
    context.close()


def test_admin_user_creation_role_and_access_controls_in_browser(
    browser, live_server, live_app
):
    username = "e2e-lifecycle-user"
    password = "E2eLifecyclePass123!"
    context = browser.new_context(viewport={"width": 1280, "height": 800})
    admin_page = context.new_page()
    _sign_in(
        admin_page,
        live_server,
        "administrator",
        "e2e-admin",
        "E2eAdminPass123!",
    )

    admin_page.goto(f"{live_server}/admin/users/new")
    admin_page.locator("#first_name").fill("Taylor")
    admin_page.locator("#surname").fill("Lifecycle")
    admin_page.locator("#username").fill(username)
    admin_page.locator("#email").fill("e2e-lifecycle-user@example.com")
    admin_page.locator("#password").fill(password)
    admin_page.locator("#confirm_password").fill(password)
    admin_page.locator("#role").select_option("student")
    admin_page.locator("#student_id").fill("E2E-LIFE-001")
    admin_page.locator("#course").fill("Synthetic Test Course")
    create_response = _click_post_and_wait(
        admin_page,
        admin_page.get_by_role("button", name="Create user"),
        "/admin/users/new",
    )
    assert create_response.status == 302
    admin_page.wait_for_url(f"{live_server}/admin/users")
    admin_page.get_by_text("User created successfully.", exact=True).wait_for()

    with live_app.app_context():
        created_user = User.query.filter_by(username=username).one()
        user_id = created_user.id
        assert created_user.role == "student"
        assert created_user.is_active and created_user.is_approved
        assert created_user.check_password(password)

    admin_page.goto(f"{live_server}/admin/users?q={username}")
    user_row = admin_page.get_by_role("row").filter(has_text=username)
    user_row.locator('select[name="role"]').select_option("staff")
    role_response = _click_post_and_wait(
        admin_page,
        user_row.get_by_role("button", name="Save role"),
        f"/admin/users/{user_id}/role",
    )
    assert role_response.status == 302
    admin_page.get_by_text("User role updated.", exact=True).wait_for()
    with live_app.app_context():
        created_user = db.session.get(User, user_id)
        assert created_user.role == "staff"
        assert created_user.is_active and created_user.is_approved
        assert AuditLog.query.filter_by(
            action="USER_ROLE_CHANGED", target_id=user_id
        ).count() == 1

    admin_page.goto(
        f"{live_server}/admin/users?q={username}&role=staff&status=active"
    )
    user_row = admin_page.get_by_role("row").filter(has_text=username)
    assert "Active" in user_row.inner_text()

    staff_context = browser.new_context()
    staff_page = staff_context.new_page()
    _sign_in(staff_page, live_server, "staff", username, password)
    assert staff_page.get_by_role(
        "heading", name="Support cases", exact=True
    ).is_visible()
    admin_denial = staff_page.goto(f"{live_server}/admin/users")
    assert admin_denial is not None and admin_denial.status == 403

    admin_page.goto(f"{live_server}/admin/users?q={username}&status=active")
    user_row = admin_page.get_by_role("row").filter(has_text=username)
    disable_response = _click_post_and_wait(
        admin_page,
        user_row.get_by_role("button", name="Disable"),
        f"/admin/users/{user_id}/toggle",
    )
    assert disable_response.status == 302
    admin_page.get_by_text("User status updated.", exact=True).wait_for()
    with live_app.app_context():
        assert not db.session.get(User, user_id).is_active
        assert AuditLog.query.filter_by(
            action="USER_STATUS_CHANGED", target_id=user_id
        ).count() == 1

    disabled_denial = staff_page.goto(f"{live_server}/dashboard")
    assert disabled_denial is not None and disabled_denial.status == 200
    assert staff_page.url.startswith(f"{live_server}/login")
    assert staff_page.get_by_label("Username or email").is_visible()

    admin_page.goto(f"{live_server}/admin/users?q={username}&status=disabled")
    user_row = admin_page.get_by_role("row").filter(has_text=username)
    assert "Disabled" in user_row.inner_text()
    enable_response = _click_post_and_wait(
        admin_page,
        user_row.get_by_role("button", name="Enable"),
        f"/admin/users/{user_id}/toggle",
    )
    assert enable_response.status == 302
    admin_page.get_by_text("User status updated.", exact=True).wait_for()
    admin_page.goto(f"{live_server}/admin/users?q={username}&role=staff&status=active")
    user_row = admin_page.get_by_role("row").filter(has_text=username)
    assert "Active" in user_row.inner_text()
    admin_page.reload()
    user_row = admin_page.get_by_role("row").filter(has_text=username)
    assert "Active" in user_row.inner_text()
    with live_app.app_context():
        created_user = db.session.get(User, user_id)
        assert created_user.is_active and created_user.is_approved
        assert AuditLog.query.filter_by(
            action="USER_STATUS_CHANGED", target_id=user_id
        ).count() == 2
    _capture_evidence(browser, admin_page, "21-admin-account-lifecycle.png")

    _sign_in(staff_page, live_server, "staff", username, password)
    assert staff_page.get_by_role(
        "heading", name="Support cases", exact=True
    ).is_visible()
    staff_context.close()
    context.close()


def test_admin_workload_direct_case_management_and_archive_in_browser(
    browser, live_server, live_app
):
    with live_app.app_context():
        student_id = User.query.filter_by(username="e2e-student").one().id
        staff_id = User.query.filter_by(username="e2e-staff").one().id
        cases = [
            SupportCase(
                student_id=student_id,
                category="Academic",
                description="Synthetic New case for Admin workload verification.",
                status="New",
            ),
            SupportCase(
                student_id=student_id,
                category="Financial",
                description="Synthetic in-progress case for Admin workload verification.",
                status="In Progress",
                assigned_to_id=staff_id,
            ),
            SupportCase(
                student_id=student_id,
                category="Wellbeing",
                description="Synthetic awaiting-student case for Admin workload verification.",
                status="Awaiting Student",
                assigned_to_id=staff_id,
            ),
            SupportCase(
                student_id=student_id,
                category="Accommodation",
                description="Synthetic closed case for Admin archive verification.",
                status="Closed",
                assigned_to_id=staff_id,
            ),
            SupportCase(
                student_id=student_id,
                category="Other",
                description="Synthetic withdrawn case for Admin workload verification.",
                status="Withdrawn",
            ),
        ]
        db.session.add_all(cases)
        db.session.commit()
        new_case_id = cases[0].id
        closed_case_id = cases[3].id

    context = browser.new_context(viewport={"width": 1280, "height": 800})
    page = context.new_page()
    _sign_in(
        page,
        live_server,
        "administrator",
        "e2e-admin",
        "E2eAdminPass123!",
    )
    page.goto(f"{live_server}/admin/")

    def metric(label):
        return (
            page.locator(".summary-card")
            .filter(has_text=label)
            .locator("strong")
            .inner_text()
        )

    assert metric("Total cases") == "5"
    assert metric("New requests") == "1"
    assert metric("Active cases") == "2"
    assert metric("Unassigned open cases") == "1"
    assert metric("Admin reviews requested") == "0"
    _capture_evidence(browser, page, "22-admin-workload-overview.png")

    page.goto(f"{live_server}/cases/{new_case_id}")
    page.locator("#status").select_option("Awaiting Student")
    page.locator("#priority").select_option("High")
    page.locator("#assigned_to_id").select_option(label="E2E Staff")
    page.locator("#internal_notes").fill(
        "Synthetic Admin triage note for persistence verification."
    )
    with page.expect_navigation(
        url=f"{live_server}/cases/{new_case_id}", wait_until="load"
    ) as case_navigation:
        update_response = _click_post_and_wait(
            page,
            page.get_by_role("button", name="Save changes"),
            f"/cases/{new_case_id}/update",
        )
    assert update_response.status == 302
    assert case_navigation.value.status == 200
    page.reload(wait_until="load")
    details = page.locator("dl.case-details").first.inner_text()
    assert "Awaiting Student" in details
    assert "High" in details
    assert "E2E Staff" in details
    assert (
        "Synthetic Admin triage note for persistence verification."
        in page.locator("body").inner_text()
    )
    with live_app.app_context():
        updated_case = db.session.get(SupportCase, new_case_id)
        assert updated_case.status == "Awaiting Student"
        assert updated_case.priority == "High"
        assert updated_case.assigned_to_id == staff_id
        note = CaseNote.query.filter_by(case_id=new_case_id).one()
        assert note.note == "Synthetic Admin triage note for persistence verification."
        status_event = CaseHistory.query.filter_by(
            case_id=new_case_id, new_status="Awaiting Student"
        ).one()
        assert status_event.updated_by.role == "administrator"
        assert status_event.updated_at is not None
        assert CaseAssignment.query.filter_by(
            case_id=new_case_id, staff_id=staff_id, action="assigned"
        ).one()
    _capture_evidence(browser, page, "23-admin-case-management.png")

    page.goto(f"{live_server}/admin/")
    assert metric("Total cases") == "5"
    assert metric("New requests") == "0"
    assert metric("Active cases") == "3"
    assert metric("Unassigned open cases") == "0"

    page.on("dialog", lambda dialog: dialog.accept())
    page.goto(f"{live_server}/cases/{closed_case_id}")
    archive_response = _click_post_and_wait(
        page,
        page.get_by_role("button", name="Archive case"),
        f"/cases/{closed_case_id}/archive",
    )
    assert archive_response.status == 302
    page.wait_for_url("**/dashboard")
    page.get_by_text("Case archived by closing it.", exact=True).wait_for()
    with live_app.app_context():
        archived_case = db.session.get(SupportCase, closed_case_id)
        assert archived_case.status == "Closed"
        assert CaseHistory.query.filter_by(
            case_id=closed_case_id,
            update_description="Case archived",
            new_status="Closed",
        ).count() == 1
        assert AuditLog.query.filter_by(
            action="CASE_ARCHIVED", target_id=closed_case_id
        ).count() == 1
    page.goto(f"{live_server}/admin/archived-cases")
    archived_row = page.get_by_role("row").filter(has_text=f"#{closed_case_id}")
    assert "Closed" in archived_row.inner_text()
    _capture_evidence(browser, page, "24-admin-archived-case-action.png")
    context.close()


def test_staff_escalation_reaches_admin_and_resolves_in_browser(
    browser, live_server, live_app
):
    with live_app.app_context():
        student_id = User.query.filter_by(username="e2e-student").one().id
        staff_id = User.query.filter_by(username="e2e-staff").one().id
        admin_id = User.query.filter_by(username="e2e-admin").one().id
        case = SupportCase(
            student_id=student_id,
            category="Wellbeing",
            description="Synthetic case for Admin escalation workflow verification.",
            status="In Progress",
            assigned_to_id=staff_id,
        )
        db.session.add(case)
        db.session.commit()
        case_id = case.id

    staff_context = browser.new_context(viewport={"width": 1280, "height": 800})
    staff_page = staff_context.new_page()
    _sign_in(
        staff_page,
        live_server,
        "staff",
        "e2e-staff",
        "E2eStaffPass123!",
    )
    staff_page.goto(f"{live_server}/cases/{case_id}")
    escalation_reason = (
        "Synthetic cross-service coordination request for Admin review."
    )
    staff_page.locator("#requested_action").select_option(
        label="Reassessment Required"
    )
    staff_page.locator("#outcome-details").fill(escalation_reason)
    outcome_response = _click_post_and_wait(
        staff_page,
        staff_page.get_by_role("button", name="Record outcome"),
        f"/cases/{case_id}/staff-outcome",
    )
    assert outcome_response.status == 302
    staff_page.get_by_text("The case outcome has been recorded.", exact=True).wait_for()
    with live_app.app_context():
        escalated_case = db.session.get(SupportCase, case_id)
        assert escalated_case.admin_review_requested
        assert escalated_case.admin_review_reason == escalation_reason
        pending_outcome = StaffCaseOutcome.query.filter_by(
            case_id=case_id, state="pending_admin"
        ).one()
        assert pending_outcome.requested_action == "Reassessment Required"
        assert pending_outcome.details == escalation_reason
        assert AuditLog.query.filter_by(
            action="CASE_STAFF_OUTCOME_SUBMITTED", target_id=case_id
        ).count() == 1

    admin_context = browser.new_context(viewport={"width": 1280, "height": 800})
    admin_page = admin_context.new_page()
    _sign_in(
        admin_page,
        live_server,
        "administrator",
        "e2e-admin",
        "E2eAdminPass123!",
    )
    admin_page.goto(f"{live_server}/admin/")
    assert (
        admin_page.locator(".summary-card")
        .filter(has_text="Admin reviews requested")
        .locator("strong")
        .inner_text()
        == "1"
    )
    review_row = admin_page.get_by_role("row").filter(has_text=f"#{case_id}")
    review_row.get_by_role("link", name="Review").click()
    admin_page.get_by_role(
        "heading", name="Staff outcomes and administrator actions", exact=True
    ).wait_for()
    assert escalation_reason in admin_page.locator("body").inner_text()
    _capture_evidence(browser, admin_page, "25-admin-escalation-review.png")

    admin_response = (
        "Please review the specialist recommendation and continue the assessment."
    )
    admin_page.locator('textarea[name="admin_response"]').fill(admin_response)
    request_work_path = urlsplit(
        admin_page.locator('form[action*="request-work"]').get_attribute("action")
    ).path
    resolution_response = _click_post_and_wait(
        admin_page,
        admin_page.get_by_role("button", name="Request further work"),
        request_work_path,
    )
    assert resolution_response.status == 302
    admin_page.get_by_text(
        "Further work was requested from the assigned staff member.", exact=True
    ).wait_for()
    admin_page.reload()
    admin_page.get_by_text(admin_response, exact=True).wait_for()
    with live_app.app_context():
        resolved_case = db.session.get(SupportCase, case_id)
        assert not resolved_case.admin_review_requested
        assert resolved_case.admin_review_reason == escalation_reason
        reviewed_outcome = StaffCaseOutcome.query.filter_by(
            case_id=case_id
        ).one()
        assert reviewed_outcome.state == "awaiting_staff"
        assert reviewed_outcome.admin_response == admin_response
        resolution_event = CaseHistory.query.filter_by(
            case_id=case_id,
            update_description="Administrator requested further staff work",
        ).one()
        assert resolution_event.updated_by_id == admin_id
        assert resolution_event.updated_at is not None
        assert AuditLog.query.filter_by(
            action="CASE_FURTHER_STAFF_WORK_REQUESTED", target_id=case_id
        ).count() == 1
    _capture_evidence(browser, admin_page, "27-admin-escalation-resolved.png")

    staff_page.reload()
    assert admin_response in staff_page.locator("body").inner_text()
    assert "Awaiting Staff" in staff_page.locator("body").inner_text()

    admin_page.goto(f"{live_server}/admin/")
    assert (
        admin_page.locator(".summary-card")
        .filter(has_text="Admin reviews requested")
        .locator("strong")
        .inner_text()
        == "0"
    )
    admin_page.goto(f"{live_server}/admin/audit")
    assert admin_page.get_by_text("Audit chain verified.", exact=True).is_visible()
    assert admin_page.get_by_text("CASE_STAFF_OUTCOME_SUBMITTED", exact=True).is_visible()
    assert admin_page.get_by_text(
        "CASE_FURTHER_STAFF_WORK_REQUESTED", exact=True
    ).is_visible()

    admin_context.close()
    staff_context.close()


def _register_staff_applicant(page, base_url, username, first_name, password):
    page.goto(f"{base_url}/register?role=staff")
    page.locator("#role").select_option("staff")
    page.locator("#first_name").fill(first_name)
    page.locator("#surname").fill("Applicant")
    page.locator("#email").fill(f"{username}@example.com")
    page.locator("#username").fill(username)
    page.locator("#password").fill(password)
    page.locator("#confirm_password").fill(password)
    page.get_by_role("button", name="Create account").click()
    page.wait_for_url(f"{base_url}/login?role=staff")
    assert "application has been received" in page.locator("body").inner_text().lower()


def test_staff_application_decisions_and_department_management(
    browser, live_server, live_app
):
    context = browser.new_context()
    page = context.new_page()
    approved_username = "e2e-approved-staff"
    approved_password = "E2eApprovedStaffPass123!"
    rejected_username = "e2e-rejected-staff"
    rejected_password = "E2eRejectedStaffPass123!"

    _register_staff_applicant(
        page, live_server, approved_username, "Approved", approved_password
    )
    _register_staff_applicant(
        page, live_server, rejected_username, "Rejected", rejected_password
    )

    _sign_in(
        page,
        live_server,
        "administrator",
        "e2e-admin",
        "E2eAdminPass123!",
    )
    page.on("dialog", lambda dialog: dialog.accept())
    page.goto(f"{live_server}/admin/users?status=pending&role=staff")

    approved_row = page.get_by_role("row").filter(has_text=approved_username)
    approve_button = approved_row.get_by_role("button", name="Approve staff")
    approve_path = urlsplit(
        approve_button.locator("xpath=..").get_attribute("action")
    ).path
    approval_response = _click_post_and_wait(page, approve_button, approve_path)
    assert approval_response.status == 302
    page.wait_for_url(f"{live_server}/admin/users")
    page.get_by_text("Staff application approved and activated.", exact=True).wait_for()

    page.goto(f"{live_server}/admin/users?status=active&role=staff")
    active_staff_row = page.get_by_role("row").filter(has_text=approved_username)
    assert "Active" in active_staff_row.inner_text()
    assert active_staff_row.get_by_role("button", name="Disable").count() == 1
    assert active_staff_row.get_by_role("button", name="Approve staff").count() == 0
    page.reload()
    active_staff_row = page.get_by_role("row").filter(has_text=approved_username)
    assert "Active" in active_staff_row.inner_text()
    assert active_staff_row.get_by_role("button", name="Disable").count() == 1
    _capture_evidence(browser, page, "20-admin-approved-staff.png")

    page.goto(f"{live_server}/admin/users?status=pending&role=staff")
    rejected_row = page.get_by_role("row").filter(has_text=rejected_username)
    reject_button = rejected_row.get_by_role("button", name="Reject application")
    reject_path = urlsplit(
        reject_button.locator("xpath=..").get_attribute("action")
    ).path
    rejection_response = _click_post_and_wait(page, reject_button, reject_path)
    assert rejection_response.status == 302
    page.wait_for_url(f"{live_server}/admin/users")
    page.get_by_text("Staff application rejected and removed.", exact=True).wait_for()
    _capture_evidence(browser, page, "29-admin-application-rejected.png")

    page.goto(f"{live_server}/admin/departments")
    page.locator("#name").fill("Synthetic Support Department")
    page.locator("#description").fill("Synthetic browser-test department.")
    create_response = _click_post_and_wait(
        page,
        page.get_by_role("button", name="Create department"),
        "/admin/departments",
    )
    assert create_response.status == 302
    page.wait_for_url(re.compile(r"/admin/departments/\d+$"))
    assert page.get_by_role(
        "heading", name="Synthetic Support Department", exact=True
    ).is_visible()

    page.locator('input[name="categories"][value="Academic"]').check()
    staff_assignment = (
        page.locator("label.checkbox-row")
        .filter(has_text=approved_username)
        .locator('input[name="staff_ids"]')
    )
    staff_assignment.check()
    edit_path = urlsplit(page.url).path
    save_response = _click_post_and_wait(
        page,
        page.get_by_role("button", name="Save department"),
        edit_path,
    )
    assert save_response.status == 302
    page.get_by_text("Department settings saved.", exact=True).wait_for()
    _capture_evidence(browser, page, "30-admin-department-assignment.png")

    with live_app.app_context():
        approved_user = User.query.filter_by(username=approved_username).one()
        assert approved_user.role == "staff"
        assert approved_user.is_active and approved_user.is_approved
        department = SupportDepartment.query.filter_by(
            name="Synthetic Support Department"
        ).one()
        assert approved_user.department_id == department.id
        assert DepartmentCategory.query.filter_by(
            department_id=department.id,
            category="Academic",
        ).one()
        assert User.query.filter_by(username=rejected_username).first() is None

    page.goto(f"{live_server}/admin/audit")
    page.get_by_text("STAFF_ACCOUNT_APPROVED", exact=True).wait_for()
    page.get_by_text("STAFF_APPLICATION_REJECTED", exact=True).wait_for()

    logout_response = _click_post_and_wait(
        page, page.get_by_role("button", name="Logout"), "/logout"
    )
    assert logout_response.status == 302
    page.wait_for_url("**/login")
    _sign_in(page, live_server, "staff", approved_username, approved_password)
    assert page.get_by_role("heading", name="Support cases", exact=True).is_visible()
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
    page.locator("#confirm_password").fill(password)
    page.get_by_role("button", name="Submit administrator application").click()
    page.wait_for_url(f"{live_server}/login?role=administrator")
    assert "application has been received" in page.locator("body").inner_text().lower()

    page.locator("#username").fill(username)
    page.locator("#password").fill(password)
    pending_login_response = _click_post_and_wait(
        page, page.get_by_role("button", name="Sign in"), "/login"
    )
    assert pending_login_response.status == 200
    page.get_by_text(
        "Your account is awaiting administrator approval."
    ).wait_for()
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
    approval_response = _click_post_and_wait(
        page,
        page.get_by_role("button", name="Approve administrator"),
        urlsplit(
            page.get_by_role("button", name="Approve administrator")
            .locator("xpath=..")
            .get_attribute("action")
        ).path,
    )
    assert approval_response.status == 302
    page.get_by_text(
        "Administrator application approved and activated.", exact=True
    ).wait_for()
    assert "Administrator application approved and activated." in (
        page.locator("body").inner_text()
    )

    _click_post_and_wait(
        page, page.get_by_role("button", name="Logout"), "/logout"
    )
    page.wait_for_url(f"{live_server}/login")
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


def test_staff_outcome_student_rating_and_admin_reassessment_journey(
    browser, live_server, live_app
):
    with live_app.app_context():
        second_staff = User(
            username="e2e-second-staff",
            full_name="E2E Second Staff",
            email="e2e-second-staff@example.test",
            role="staff",
        )
        second_staff.set_password("E2eSecondStaffPass123!")
        db.session.add(second_staff)
        db.session.commit()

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
    student_page.get_by_role("link", name=re.compile("Academic")).click()
    student_page.get_by_label("How can we support you?").fill(
        "Synthetic request for staff outcome, student response and rating verification."
    )
    create_response = _click_post_and_wait(
        student_page,
        student_page.get_by_role("button", name="Submit request"),
        "/cases/new",
    )
    assert create_response.status == 302
    student_page.wait_for_url(re.compile(r"/cases/\d+$"))
    case_id = int(urlsplit(student_page.url).path.rsplit("/", 1)[-1])

    admin_context = browser.new_context()
    admin_page = admin_context.new_page()
    _sign_in(
        admin_page,
        live_server,
        "administrator",
        "e2e-admin",
        "E2eAdminPass123!",
    )
    admin_page.goto(f"{live_server}/cases/{case_id}")
    admin_page.locator("#assigned_to_id").select_option(label="E2E Staff")
    assignment_response = _click_post_and_wait(
        admin_page,
        admin_page.get_by_role("button", name="Save changes"),
        f"/cases/{case_id}/update",
    )
    assert assignment_response.status == 302

    staff_context = browser.new_context()
    staff_page = staff_context.new_page()
    _sign_in(
        staff_page,
        live_server,
        "staff",
        "e2e-staff",
        "E2eStaffPass123!",
    )
    staff_page.goto(f"{live_server}/cases/{case_id}")
    staff_page.locator("#status").select_option(label="In Progress")
    staff_page.locator("#internal_notes").fill("Synthetic internal-only case note.")
    update_response = _click_post_and_wait(
        staff_page,
        staff_page.get_by_role("button", name="Save changes"),
        f"/cases/{case_id}/update",
    )
    assert update_response.status == 302
    staff_page.locator("#message").fill(
        "Synthetic Staff response with the next steps for this request."
    )
    message_response = _click_post_and_wait(
        staff_page,
        staff_page.get_by_role("button", name="Send message"),
        f"/cases/{case_id}/messages",
    )
    assert message_response.status == 302
    staff_page.locator("#requested_action").select_option(
        label="Further Assignment Required"
    )
    staff_page.locator("#outcome-details").fill(
        "A specialist service should take the next step on this case."
    )
    outcome_response = _click_post_and_wait(
        staff_page,
        staff_page.get_by_role("button", name="Record outcome"),
        f"/cases/{case_id}/staff-outcome",
    )
    assert outcome_response.status == 302
    with live_app.app_context():
        submitted_case = db.session.get(SupportCase, case_id)
        assert submitted_case.admin_review_requested is True
        assert submitted_case.staff_outcomes[-1].requested_action == (
            "Further Assignment Required"
        )

    admin_page.goto(f"{live_server}/admin/")
    review_section = admin_page.locator(
        "section[aria-labelledby='admin-reviews-heading']"
    )
    review_row = review_section.locator("tbody tr").filter(
        has_text=f"#{case_id} E2E Student"
    )
    review_row.wait_for()
    assert "Further Assignment Required" in review_row.inner_text()
    assert "E2E Staff" in review_row.inner_text()
    admin_page.goto(f"{live_server}/cases/{case_id}")
    assert "A specialist service should take the next step" in (
        admin_page.locator("body").inner_text()
    )
    response_field = admin_page.locator('textarea[name="admin_response"]')
    response_field.fill(
        "Please obtain the missing supporting information and update this case."
    )
    request_work_path = urlsplit(
        admin_page.locator('form[action*="request-work"]').get_attribute("action")
    ).path
    request_work_response = _click_post_and_wait(
        admin_page,
        admin_page.get_by_role("button", name="Request further work"),
        request_work_path,
    )
    assert request_work_response.status == 302
    admin_page.get_by_text(
        "Please obtain the missing supporting information", exact=False
    ).wait_for()

    staff_page.goto(f"{live_server}/cases/{case_id}")
    staff_page.get_by_text(
        "Please obtain the missing supporting information", exact=False
    ).wait_for()
    staff_page.locator("#requested_action").select_option(
        label="Awaiting Student Response"
    )
    staff_page.locator("#outcome-details").fill(
        "I have asked the Student for one additional supporting detail."
    )
    awaiting_response = _click_post_and_wait(
        staff_page,
        staff_page.get_by_role("button", name="Record outcome"),
        f"/cases/{case_id}/staff-outcome",
    )
    assert awaiting_response.status == 302

    student_page.goto(f"{live_server}/cases/{case_id}")
    assert student_page.locator("dl.case-details").get_by_text(
        "Awaiting Student Response", exact=True
    ).is_visible()
    assert "Awaiting Student" in student_page.locator("dl.case-details").first.inner_text()
    message_record = student_page.locator(".staff-record").filter(
        has_text="Synthetic Staff response with the next steps"
    )
    message_record.wait_for()
    assert "E2E Staff" in message_record.inner_text()
    assert re.search(
        r"\d{2} [A-Za-z]{3} \d{4}, \d{2}:\d{2}", message_record.inner_text()
    )
    assert "Synthetic internal-only case note." not in student_page.locator(
        "body"
    ).inner_text()
    _capture_evidence(browser, student_page, "34-student-rating-form.png")
    student_page.locator('input[name="rating"][value="5"]').check()
    student_page.locator("#rating-feedback").fill(
        "Synthetic feedback: the response was clear and helpful."
    )
    rating_response = _click_post_and_wait(
        student_page,
        student_page.get_by_role("button", name="Submit rating"),
        f"/cases/{case_id}/rating",
    )
    assert rating_response.status == 302
    student_page.get_by_text("5 / 5 stars", exact=False).wait_for()
    assert student_page.locator("dl.case-details").get_by_text(
        "Awaiting Student Response", exact=True
    ).is_visible()
    assert "Awaiting Student" in student_page.locator("dl.case-details").first.inner_text()

    staff_page.reload()
    assert "5 / 5 stars" in staff_page.locator("body").inner_text()
    assert "Synthetic feedback: the response was clear and helpful." in (
        staff_page.locator("body").inner_text()
    )
    _capture_evidence(browser, staff_page, "35-staff-rating-visibility.png")
    staff_queue = staff_page.goto(f"{live_server}/dashboard?worklist=awaiting_student")
    assert staff_queue is not None and staff_queue.status == 200
    assert f"#{case_id}" in staff_page.locator("body").inner_text()

    admin_page.goto(f"{live_server}/cases/{case_id}")
    assert "Awaiting Student" in admin_page.locator("dl.case-details").first.inner_text()
    assert "5 / 5 stars" in admin_page.locator("body").inner_text()
    assert "Synthetic feedback: the response was clear and helpful." in (
        admin_page.locator("body").inner_text()
    )
    admin_page.goto(f"{live_server}/admin/ratings")
    rating_row = admin_page.locator("tbody tr").filter(has_text=f"#{case_id}")
    rating_row.wait_for()
    assert "E2E Student" in rating_row.inner_text()
    assert "E2E Staff" in rating_row.inner_text()
    _capture_evidence(browser, admin_page, "36-admin-rating-overview.png")
    _capture_evidence(browser, admin_page, "31-staff-outcome-and-rating.png")

    student_page.get_by_label("Send a message").fill(
        "Synthetic student follow-up information for the assigned Staff member."
    )
    student_followup = _click_post_and_wait(
        student_page,
        student_page.get_by_role("button", name="Send message"),
        f"/cases/{case_id}/messages",
    )
    assert student_followup.status == 302
    with live_app.app_context():
        persisted_case = db.session.get(SupportCase, case_id)
        assert persisted_case.status == "In Progress"
        assert persisted_case.satisfaction_rating.rating == 5
    staff_page.goto(f"{live_server}/dashboard?worklist=in_progress")
    assert f"#{case_id}" in staff_page.locator("body").inner_text()

    student_page.goto(f"{live_server}/cases/new")
    student_page.get_by_role("link", name=re.compile("Financial")).click()
    student_page.get_by_label("How can we support you?").fill(
        "Synthetic second request to verify reassessment and Admin reassignment."
    )
    second_case_response = _click_post_and_wait(
        student_page,
        student_page.get_by_role("button", name="Submit request"),
        "/cases/new",
    )
    assert second_case_response.status == 302
    student_page.wait_for_url(re.compile(r"/cases/\d+$"))
    second_case_id = int(urlsplit(student_page.url).path.rsplit("/", 1)[-1])
    admin_page.goto(f"{live_server}/cases/{second_case_id}")
    admin_page.locator("#assigned_to_id").select_option(label="E2E Staff")
    _click_post_and_wait(
        admin_page,
        admin_page.get_by_role("button", name="Save changes"),
        f"/cases/{second_case_id}/update",
    )
    staff_page.goto(f"{live_server}/cases/{second_case_id}")
    staff_page.locator("#requested_action").select_option(
        label="Reassessment Required"
    )
    staff_page.locator("#outcome-details").fill(
        "Please reassess this request with a specialist support service."
    )
    reassessment_response = _click_post_and_wait(
        staff_page,
        staff_page.get_by_role("button", name="Record outcome"),
        f"/cases/{second_case_id}/staff-outcome",
    )
    assert reassessment_response.status == 302
    admin_page.goto(f"{live_server}/cases/{second_case_id}")
    admin_page.locator("#assigned_to_id").select_option(label="E2E Second Staff")
    reassignment_response = _click_post_and_wait(
        admin_page,
        admin_page.get_by_role("button", name="Save changes"),
        f"/cases/{second_case_id}/update",
    )
    assert reassignment_response.status == 302
    with live_app.app_context():
        reassigned_case = db.session.get(SupportCase, second_case_id)
        assert reassigned_case.assigned_to.username == "e2e-second-staff"
        assert reassigned_case.admin_review_requested is False
        assert reassigned_case.staff_outcomes[-1].state == "completed"

    second_staff_context = browser.new_context()
    second_staff_page = second_staff_context.new_page()
    _sign_in(
        second_staff_page,
        live_server,
        "staff",
        "e2e-second-staff",
        "E2eSecondStaffPass123!",
    )
    second_staff_page.goto(f"{live_server}/cases/{second_case_id}")
    assert "Reassessment Required" in second_staff_page.locator("body").inner_text()
    assert "E2E Staff" in second_staff_page.locator("body").inner_text()

    second_staff_context.close()
    student_context.close()
    staff_context.close()
    admin_context.close()
