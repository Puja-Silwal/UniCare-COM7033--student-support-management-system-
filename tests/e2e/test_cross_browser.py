import csv
import io
import re
from time import monotonic, sleep, time
from urllib.parse import urlsplit

import pyotp
import pytest
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

from app import db
from app.models import AuditLog, MFARecoveryCode, SupportCase, User

from test_journeys import _capture_evidence, _click_post_and_wait, _sign_in

pytestmark = pytest.mark.e2e


def _fresh_totp_code(totp, previous_counter=None):
    deadline = monotonic() + 35
    while monotonic() < deadline:
        now = time()
        counter = int(now // totp.interval)
        remaining = totp.interval - (now % totp.interval)
        if (previous_counter is None or counter > previous_counter) and remaining >= 8:
            return counter, totp.generate_otp(counter)
        sleep(0.1)
    raise AssertionError("Could not obtain a fresh TOTP code with sufficient validity time.")


def test_portal_registration_responsive_navigation_and_console(browser, live_server):
    context = browser.new_context(viewport={"width": 1280, "height": 800})
    page = context.new_page()
    console_errors = []
    page.on(
        "console",
        lambda message: console_errors.append(message.text)
        if message.type == "error"
        else None,
    )
    page.on("pageerror", lambda error: console_errors.append(str(error)))

    page.goto(live_server)
    assert page.get_by_role("heading", name="Choose your portal").is_visible()
    page.locator(".student-portal").click()
    page.wait_for_url("**/login?role=student")
    assert page.get_by_label("Username or email").is_visible()
    page.get_by_role("link", name="Choose another account type").click()
    page.wait_for_url(live_server + "/")

    page.goto(f"{live_server}/register?role=student")
    student_details = page.locator("[data-student-details]")
    assert not student_details.evaluate("element => element.hidden")
    page.locator("#role").select_option("staff")
    assert student_details.evaluate("element => element.hidden")
    assert not page.locator("#student_id").evaluate("element => element.required")
    page.locator("#role").select_option("administrator")
    assert student_details.evaluate("element => element.hidden")
    assert not page.locator("#course").evaluate("element => element.required")

    page.set_viewport_size({"width": 390, "height": 844})
    page.goto(live_server)
    assert page.evaluate(
        "document.documentElement.scrollWidth <= window.innerWidth"
    )
    page.goto(f"{live_server}/register?role=student")
    assert page.evaluate(
        "document.documentElement.scrollWidth <= window.innerWidth"
    )
    assert console_errors == [], f"Browser console errors: {console_errors}"
    context.close()


def test_admin_report_pagination_and_complete_csv_download(
    browser, live_server, live_app
):
    with live_app.app_context():
        student_id = User.query.filter_by(username="e2e-student").one().id
        cases = [
            SupportCase(
                student_id=student_id,
                category="Academic",
                description=f"Synthetic cross-browser report narrative {index:02}.",
                status="New",
            )
            for index in range(12)
        ]
        db.session.add_all(cases)
        db.session.commit()
        expected_ids = {case.id for case in cases}

    context = browser.new_context(viewport={"width": 1280, "height": 800})
    page = context.new_page()
    _sign_in(
        page,
        live_server,
        "administrator",
        "e2e-admin",
        "E2eAdminPass123!",
    )
    page.get_by_role("link", name="Reports", exact=True).click()
    page.wait_for_url("**/admin/reports")
    assert page.get_by_text("12 records", exact=True).is_visible()
    assert page.get_by_text("Page 1 of 2", exact=True).is_visible()
    rows = page.locator(
        "section[aria-labelledby='report-cases-heading'] table tbody tr"
    )
    assert rows.count() == 10

    page.get_by_role("link", name="Next").click()
    assert page.get_by_text("Page 2 of 2", exact=True).is_visible()
    assert rows.count() == 2

    with page.expect_download() as download_info:
        page.get_by_role("link", name="Export CSV").click()
    download = download_info.value
    assert download.suggested_filename == "unicare-case-report.csv"
    with open(download.path(), encoding="utf-8", newline="") as csv_file:
        csv_text = csv_file.read()
    csv_rows = list(csv.reader(io.StringIO(csv_text)))
    assert len(csv_rows) == 13
    assert {int(row[0]) for row in csv_rows[1:]} == expected_ids
    assert "Synthetic cross-browser report narrative" not in csv_text

    page.set_viewport_size({"width": 390, "height": 844})
    page.goto(f"{live_server}/admin/reports")
    responsive_metrics = page.locator(
        "section[aria-labelledby='report-cases-heading'] .table-wrap"
    ).evaluate(
        """element => {
          const bounds = element.getBoundingClientRect();
          element.scrollLeft = Math.min(120, element.scrollWidth - element.clientWidth);
          return {
            viewport: window.innerWidth,
            left: Math.round(bounds.left),
            right: Math.round(bounds.right),
            clientWidth: element.clientWidth,
            scrollWidth: element.scrollWidth,
            scrollLeft: element.scrollLeft,
            documentScrollLeft: document.documentElement.scrollLeft,
            overflowX: getComputedStyle(element).overflowX
          };
        }"""
    )
    assert responsive_metrics["left"] >= 0
    assert responsive_metrics["right"] <= responsive_metrics["viewport"]
    assert responsive_metrics["overflowX"] in ("auto", "scroll")
    assert responsive_metrics["scrollWidth"] > responsive_metrics["clientWidth"]
    assert responsive_metrics["scrollLeft"] > 0
    assert responsive_metrics["documentScrollLeft"] == 0
    context.close()


def test_student_can_enrol_and_use_totp_mfa_in_browser(
    browser, live_server, live_app
):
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
    page.locator("#mfa_setup_password").fill("E2eStudentPass123!")
    setup_response = _click_post_and_wait(
        page,
        page.get_by_role("button", name="Set up authenticator MFA"),
        "/account/mfa/setup",
    )
    assert setup_response.status == 302
    page.wait_for_url("**/account")

    mfa_section = page.get_by_role("heading", name="Multi-factor authentication").locator(
        "xpath=.."
    )
    secret = mfa_section.locator("code").first.inner_text().strip()
    assert len(secret) == 32
    totp = pyotp.TOTP(secret)
    setup_counter, setup_code = _fresh_totp_code(totp)
    page.locator("#setup_mfa_code").fill(setup_code)
    setup_validity = page.locator("#setup_mfa_code").evaluate(
        """element => ({
          valid: element.checkValidity(),
          length: element.value.length,
          required: element.validity.valueMissing,
          patternMismatch: element.validity.patternMismatch
        })"""
    )
    assert setup_validity["valid"], f"MFA form validity state: {setup_validity}"
    form_state = page.locator("#setup_mfa_code").evaluate(
        """input => {
          const form = input.form;
          window.__mfaSubmitEvents = 0;
          window.__mfaInvalidControls = [];
          form.addEventListener('submit', () => window.__mfaSubmitEvents++);
          form.addEventListener('invalid', event => {
            window.__mfaInvalidControls.push(event.target.name || event.target.id);
          }, true);
          return {
            valid: form.checkValidity(),
            method: form.method.toUpperCase(),
            action: new URL(form.action).pathname
          };
        }"""
    )
    assert form_state == {
        "valid": True,
        "method": "POST",
        "action": "/account/mfa/confirm",
    }
    observed_requests = []
    page.on(
        "request",
        lambda request: observed_requests.append(
            (request.method, urlsplit(request.url).path)
        ),
    )
    try:
        confirm_response = _click_post_and_wait(
            page,
            page.get_by_role("button", name="Verify and enable MFA"),
            "/account/mfa/confirm",
            timeout=30000,
        )
    except PlaywrightTimeoutError as error:
        submit_state = page.evaluate(
            """() => ({
              submitEvents: window.__mfaSubmitEvents,
              invalidControls: window.__mfaInvalidControls
            })"""
        )
        raise AssertionError(
            "MFA confirmation did not complete; "
            f"form={form_state}, events={submit_state}, requests={observed_requests}"
        ) from error
    assert confirm_response.status == 200
    mfa_enabled_notice = page.get_by_text(
        "Authenticator-app MFA is enabled for your account.", exact=True
    )
    mfa_enabled_notice.wait_for(state="visible")
    assert mfa_enabled_notice.is_visible()
    assert page.get_by_text("Save these recovery codes now.").is_visible()

    with live_app.app_context():
        enrolled_user = User.query.filter_by(username="e2e-student").one()
        assert enrolled_user.mfa_enabled
        accepted_counter = enrolled_user.mfa_last_counter
        recovery_code_count = MFARecoveryCode.query.filter_by(
            user_id=enrolled_user.id
        ).count()
    assert accepted_counter >= setup_counter
    assert recovery_code_count == 10

    logout_response = _click_post_and_wait(
        page, page.get_by_role("button", name="Logout"), "/logout"
    )
    assert logout_response.status == 302
    page.wait_for_url("**/login")
    _, login_code = _fresh_totp_code(totp, previous_counter=accepted_counter)
    page.get_by_label("Username or email").fill("e2e-student")
    page.get_by_label("Password", exact=True).fill("E2eStudentPass123!")
    page.locator("#mfa_code").fill(login_code)
    login_response = _click_post_and_wait(
        page, page.get_by_role("button", name="Sign in"), "/login"
    )
    assert login_response.status == 302
    page.wait_for_url("**/dashboard")
    assert page.get_by_role("heading", name="My support requests").is_visible()
    context.close()


def test_admin_password_and_mfa_controls_in_browser(browser, live_server, live_app):
    original_password = "E2eAdminPass123!"
    changed_password = "E2eAdminChangedPass123!"
    context = browser.new_context(viewport={"width": 1280, "height": 800})
    page = context.new_page()
    _sign_in(
        page,
        live_server,
        "administrator",
        "e2e-admin",
        original_password,
    )
    page.get_by_role("link", name="Account", exact=True).click()
    page.wait_for_url("**/account")
    page.locator("#current_password").fill(original_password)
    page.locator("#new_password").fill(changed_password)
    page.locator("#confirm_password").fill(changed_password)
    password_response = _click_post_and_wait(
        page,
        page.get_by_role("button", name="Change password"),
        "/account/password",
    )
    assert password_response.status == 302
    page.wait_for_url("**/login")
    page.get_by_text("Password changed. Please sign in again.", exact=True).wait_for()
    with live_app.app_context():
        admin = User.query.filter_by(username="e2e-admin").one()
        admin_id = admin.id
        assert admin.check_password(changed_password)
        assert not admin.check_password(original_password)
        assert AuditLog.query.filter_by(
            action="PASSWORD_CHANGED", target_id=admin_id
        ).count() == 1

    _sign_in(
        page,
        live_server,
        "administrator",
        "e2e-admin",
        changed_password,
    )
    page.get_by_role("link", name="Account", exact=True).click()
    page.wait_for_url("**/account")
    page.locator("#mfa_setup_password").fill(changed_password)
    setup_response = _click_post_and_wait(
        page,
        page.get_by_role("button", name="Set up authenticator MFA"),
        "/account/mfa/setup",
    )
    assert setup_response.status == 302
    page.wait_for_url("**/account")
    mfa_section = page.get_by_role(
        "heading", name="Multi-factor authentication"
    ).locator("xpath=..")
    secret = mfa_section.locator("code").first.inner_text().strip()
    totp = pyotp.TOTP(secret)
    setup_counter, setup_code = _fresh_totp_code(totp)
    page.locator("#setup_mfa_code").fill(setup_code)
    confirm_response = _click_post_and_wait(
        page,
        page.get_by_role("button", name="Verify and enable MFA"),
        "/account/mfa/confirm",
        timeout=30000,
    )
    assert confirm_response.status == 200
    page.get_by_text(
        "Authenticator-app MFA is enabled for your account.", exact=True
    ).wait_for()
    assert page.get_by_text("Save these recovery codes now.").is_visible()

    with live_app.app_context():
        admin = db.session.get(User, admin_id)
        assert admin.mfa_enabled
        accepted_counter = admin.mfa_last_counter
        assert accepted_counter >= setup_counter
        assert MFARecoveryCode.query.filter_by(user_id=admin_id).count() == 10
        assert AuditLog.query.filter_by(
            action="MFA_ENABLED", target_id=admin_id
        ).count() == 1

    # The successful confirmation response intentionally displays the one-time
    # recovery codes. Reloading would resubmit the consumed OTP and correctly
    # trigger replay protection; use a fresh GET to verify persisted MFA state.
    page.goto(f"{live_server}/account")
    page.get_by_text(
        "Authenticator-app MFA is enabled for your account.", exact=True
    ).wait_for()
    assert page.get_by_text("Save these recovery codes now.").count() == 0
    assert page.locator("code").count() == 0
    _capture_evidence(browser, page, "26-admin-account-security.png")

    logout_response = _click_post_and_wait(
        page, page.get_by_role("button", name="Logout"), "/logout"
    )
    assert logout_response.status == 302
    page.wait_for_url("**/login")
    page.goto(f"{live_server}/login?role=administrator")
    _, login_code = _fresh_totp_code(totp, previous_counter=accepted_counter)
    page.get_by_label("Username or email").fill("e2e-admin")
    page.get_by_label("Password", exact=True).fill(changed_password)
    page.locator("#mfa_code").fill(login_code)
    login_response = _click_post_and_wait(
        page,
        page.get_by_role("button", name="Sign in"),
        "/login",
    )
    assert login_response.status == 302
    page.wait_for_url("**/admin/")
    assert page.get_by_role("heading", name="Admin overview").is_visible()
    page.goto(f"{live_server}/admin/audit")
    assert page.get_by_text("Audit chain verified.", exact=True).is_visible()
    assert page.get_by_text("PASSWORD_CHANGED", exact=True).is_visible()
    assert page.get_by_text("MFA_ENABLED", exact=True).is_visible()
    context.close()


def test_staff_created_case_is_visible_to_student_and_admin(browser, live_server):
    staff_context = browser.new_context(viewport={"width": 1280, "height": 800})
    staff_page = staff_context.new_page()
    _sign_in(staff_page, live_server, "staff", "e2e-staff", "E2eStaffPass123!")
    staff_page.get_by_role(
        "link", name="Create request for a student", exact=True
    ).click()
    staff_page.wait_for_url("**/cases/new-for-student")
    staff_page.get_by_label("Student ID or email address").fill("E2E-001")
    staff_page.get_by_label("Support category").select_option("Academic")
    staff_page.get_by_label("How can we support you?").fill(
        "Synthetic request entered by support staff for the assigned student."
    )
    submit_response = _click_post_and_wait(
        staff_page,
        staff_page.get_by_role("button", name="Submit request"),
        "/cases/new-for-student",
    )
    assert submit_response.status == 302
    staff_page.wait_for_url(re.compile(r"/cases/\d+$"))
    case_id = int(urlsplit(staff_page.url).path.rsplit("/", 1)[-1])
    assert staff_page.get_by_text("E2E Student", exact=True).is_visible()
    staff_context.close()

    admin_context = browser.new_context()
    admin_page = admin_context.new_page()
    _sign_in(
        admin_page,
        live_server,
        "administrator",
        "e2e-admin",
        "E2eAdminPass123!",
    )
    admin_page.goto(f"{live_server}/dashboard")
    assert admin_page.get_by_text(f"#{case_id}", exact=True).is_visible()
    assert admin_page.get_by_role("cell", name="Unassigned", exact=True).is_visible()
    admin_page.get_by_label("Assignment").select_option("unassigned")
    admin_page.get_by_role("button", name="Apply filters").click()
    admin_page.wait_for_url(re.compile(r".*/dashboard\?.*assignment=unassigned.*"))
    assert admin_page.get_by_text(f"#{case_id}", exact=True).is_visible()
    admin_page.goto(f"{live_server}/admin/")
    assert admin_page.get_by_text(f"#{case_id}", exact=True).is_visible()
    admin_context.close()

    student_context = browser.new_context()
    student_page = student_context.new_page()
    _sign_in(
        student_page,
        live_server,
        "student",
        "e2e-student",
        "E2eStudentPass123!",
    )
    student_page.goto(f"{live_server}/dashboard")
    assert student_page.get_by_text(f"#{case_id}", exact=True).is_visible()
    student_page.goto(f"{live_server}/cases/{case_id}")
    assert student_page.get_by_role(
        "heading", name=f"Case #{case_id}"
    ).is_visible()
    student_context.close()
