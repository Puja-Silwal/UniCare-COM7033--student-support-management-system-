"""Capture synthetic UniCare evidence using temporary SQLite databases."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
import secrets
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from socketserver import ThreadingMixIn
from wsgiref.simple_server import make_server
from wsgiref.simple_server import WSGIServer

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from playwright.sync_api import sync_playwright

from app import create_app, db
from app.models import (CaseAssignment, CaseHistory, CaseMessage, CaseNote,
                        DepartmentCategory, SupportCase, SupportDepartment, User)

OUT = Path(__file__).resolve().parent
USERS = {
    "student": ("alex.taylor", "Alex", "Taylor", "alex.taylor@example.test"),
    "other": ("sam.rivera", "Sam", "Rivera", "sam.rivera@example.test"),
    "staff": ("amara.okafor", "Amara", "Okafor", "amara.okafor@example.test"),
    "admin": ("priya.shah", "Priya", "Shah", "priya.shah@example.test"),
    "locktest": ("locktest", "Casey", "Morgan", "casey.morgan@example.test"),
}
PASSWORDS = {kind: secrets.token_urlsafe(18) + "A1!" for kind in USERS}
CAPTIONS = {
  1:("fig01_role-selection.png","Role selection page","Role-aware entry points."), 2:("fig02_student-login.png","Student login","Student authentication."),
  3:("fig03_registration-validation.png","Registration validation error","Password validation."), 4:("fig04_category-selection.png","Category selection","Support category workflow."),
  5:("fig05_new-request.png","New support request form","Case submission."), 6:("fig06_student-dashboard.png","Student dashboard","Student-owned case visibility."),
  7:("fig07_case-history.png","Case detail and history","Chronological case history."), 8:("fig08_staff-dashboard.png","Staff dashboard queue","Staff case queue."),
  9:("fig09_staff-management.png","Staff case management","Assignment, status and internal notes."), 10:("fig10_student-case-privacy.png","Student view of the same case","Staff-only note privacy."),
  11:("fig11_forbidden-other-case.png","Unauthorised case access","IDOR protection."), 12:("fig12_admin-overview.png","Admin overview","Administrator oversight."),
  13:("fig13_pending-application.png","Pending staff application","Approval workflow."), 14:("fig14_departments.png","Departments","Department management."),
  15:("fig15_reports.png","Reports","Reporting and pagination."), 16:("fig16_audit-verified.png","Audit log integrity verified","Tamper-evident audit chain."),
  17:("fig17_mfa-setup-redacted.png","MFA setup with secret redacted","MFA control without exposing secrets."), 18:("fig18_account-locked.png","Generic response after five failed logins (lock state not disclosed)","Repeated-login protection and non-disclosing errors."),
  19:("fig19_system-status.png","System status","Operational status visibility."),
}
class ThreadingWSGIServer(ThreadingMixIn, WSGIServer):
    daemon_threads = True

def make_user(kind, role=None, approved=True, active=True):
    username, first, last, email = USERS[kind]
    record = User(username=username, first_name=first, surname=last, email=email,
                  role=role or kind, is_approved=approved, is_active=active)
    if kind in ("student", "other"):
        record.student_id = "SYN001" if kind == "student" else "SYN002"
        record.course = "Synthetic Computing"
    record.set_password(PASSWORDS[kind])
    return record

def seed(app):
    with app.app_context():
        db.create_all()
        department = SupportDepartment(name="Synthetic Student Support", description="Synthetic evidence department")
        db.session.add(department); db.session.flush()
        for category in ("Academic", "Financial", "Wellbeing"):
            db.session.add(DepartmentCategory(department_id=department.id, category=category))
        student, other, locktest = make_user("student"), make_user("other"), make_user("locktest", "student")
        staff = make_user("staff", "staff")
        admin = make_user("admin", "administrator")
        pending = User(username="pending.staff", first_name="Jordan", surname="Lee", email="jordan.lee@example.test", role="staff", is_approved=False, is_active=False)
        pending_password = secrets.token_urlsafe(18) + "A1!"
        pending.set_password(pending_password)
        db.session.add_all([student, other, locktest, staff, admin, pending]); db.session.flush()
        staff.department_id = department.id
        now = datetime.now(timezone.utc)
        case = SupportCase(student_id=student.id, category="Academic", description="Synthetic case about course support.", status="In Progress", assigned_to_id=staff.id, consent_to_share=True)
        other_case = SupportCase(student_id=other.id, category="Financial", description="Synthetic private case for access testing.", status="New")
        queue_case = SupportCase(student_id=student.id, category="Wellbeing", description="Synthetic queue case for staff management.", status="New")
        db.session.add_all([case, other_case, queue_case]); db.session.flush()
        db.session.add_all([
          CaseHistory(case_id=case.id, updated_by_id=student.id, new_status="New", update_description="Request submitted", updated_at=now-timedelta(days=1)),
          CaseHistory(case_id=case.id, updated_by_id=staff.id, previous_status="New", new_status="In Progress", update_description="Staff started review", updated_at=now),
          CaseAssignment(case_id=case.id, staff_id=staff.id, assigned_by_id=admin.id, action="assigned", assigned_at=now),
          CaseNote(case_id=case.id, author_id=staff.id, note="Synthetic internal note: staff-only.", created_at=now),
          CaseMessage(case_id=case.id, author_id=student.id, message="Synthetic student message.", created_at=now),
        ])
        for index in range(12):
            db.session.add(SupportCase(student_id=student.id, category="Academic", description=f"Synthetic report case {index}.", status="Closed" if index % 2 else "New"))
        db.session.commit()
        return {"student":student.id,"other":other.id,"staff":staff.id,"admin":admin.id,"case":case.id,"other_case":other_case.id,"queue":queue_case.id}

def main():
    captured = {}
    with TemporaryDirectory(prefix="unicare-evidence-") as temp:
        root = Path(temp)
        app = create_app({"TESTING":True,"SECRET_KEY":"synthetic-secret-key-0123456789-abcdef","ENCRYPTION_KEY":"synthetic-encryption-key-0123456789-abcdef","SQLALCHEMY_DATABASE_URI":f"sqlite:///{root/'app.db'}","SQLALCHEMY_BINDS":{"audit":f"sqlite:///{root/'audit.db'}"},"WTF_CSRF_ENABLED":True,"MFA_REQUIRED":False,"RATELIMIT_ENABLED":False})
        ids = seed(app)
        passwords = PASSWORDS
        server = make_server("127.0.0.1", 0, app, server_class=ThreadingWSGIServer); thread = Thread(target=server.serve_forever, daemon=True); thread.start()
        try:
            with sync_playwright() as pw:
                browser = pw.chromium.launch(headless=True); page = browser.new_page(viewport={"width":1280,"height":800}); page.set_default_timeout(15000); base = f"http://127.0.0.1:{server.server_port}"
                def shot(number, redact=False):
                    if redact: page.locator("code").evaluate_all("els => els.forEach(e => e.textContent = '[redacted for evidence]')")
                    body = page.locator("body").inner_text()
                    forbidden = [str(root), "SECRET_KEY", "ENCRYPTION_KEY"]
                    if any(item in body for item in forbidden): raise RuntimeError(f"sensitive text detected in figure {number}")
                    page.screenshot(path=str(OUT/CAPTIONS[number][0]), full_page=False); captured[number] = True
                def login(kind, role):
                    if page.locator("form[action='/logout']").count():
                        page.locator("form[action='/logout'] button").click()
                        page.wait_for_load_state("networkidle")
                    page.goto(f"{base}/login?role={role}"); page.get_by_label("Username", exact=True).fill(USERS[kind][0]); page.get_by_role("textbox", name="Password", exact=True).fill(passwords[kind]); page.get_by_role("button", name="Sign in").click(); page.wait_for_load_state("networkidle")
                page.goto(base+"/"); shot(1)
                page.goto(base+"/login?role=student"); shot(2)
                page.goto(base+"/register?role=staff"); page.locator("#password").evaluate("e=>e.removeAttribute('minlength')"); page.locator("#confirm_password").evaluate("e=>e.removeAttribute('minlength')"); page.get_by_label("First name", exact=True).fill("Synthetic"); page.get_by_label("Surname", exact=True).fill("Applicant"); page.get_by_label("University email address", exact=True).fill("synthetic.applicant@example.test"); page.get_by_label("Username", exact=True).fill("synthetic.applicant"); page.get_by_role("textbox", name="Password", exact=True).fill("weak"); page.get_by_role("textbox", name="Confirm password", exact=True).fill("weak"); page.get_by_role("button", name="Create account").click(); shot(3)
                login("student","student"); page.goto(base+"/cases/new"); shot(4); page.goto(base+"/cases/new?category=Academic"); shot(5); page.goto(base+"/dashboard"); shot(6); page.goto(f"{base}/cases/{ids['case']}"); shot(7)
                login("staff","staff"); page.goto(base+"/dashboard"); shot(8); page.goto(f"{base}/cases/{ids['queue']}"); page.get_by_role("button", name="Assign this case to me").click(); page.wait_for_load_state("networkidle"); page.get_by_label("Status", exact=True).select_option("In Progress"); page.get_by_label("Add an internal staff note", exact=True).fill("Synthetic internal note for evidence."); page.get_by_role("button", name="Save changes").click(); page.wait_for_load_state("networkidle"); shot(9)
                login("student","student"); page.goto(f"{base}/cases/{ids['queue']}"); shot(10); page.goto(f"{base}/cases/{ids['other_case']}"); shot(11)
                login("admin","administrator"); page.goto(base+"/admin/"); shot(12); page.goto(base+"/admin/users"); shot(13); page.goto(base+"/admin/departments"); shot(14); page.goto(base+"/admin/reports"); shot(15); page.goto(base+"/admin/audit"); shot(16)
                page.goto(base+"/account"); mfa_panel = page.locator("section.panel").filter(has_text="Multi-factor authentication"); setup = mfa_panel.get_by_role("button", name="Set up authenticator MFA")
                if setup.count(): mfa_panel.get_by_label("Current password", exact=True).fill(passwords["admin"]); setup.click(); page.wait_for_load_state("networkidle"); shot(17, True)
                page.goto(base+"/admin/system-status"); shot(19)
                if page.locator("form[action='/logout']").count():
                    page.locator("form[action='/logout'] button").click(); page.wait_for_load_state("networkidle")
                page.goto(f"{base}/login?role=student"); page.get_by_label("Username", exact=True).fill(USERS["locktest"][0]); page.get_by_role("textbox", name="Password", exact=True).fill(secrets.token_urlsafe(12))
                for _ in range(5): page.get_by_role("button", name="Sign in").click()
                shot(18); browser.close()
        finally:
            server.shutdown(); thread.join(timeout=5)
            with app.app_context():
                db.session.remove()
                db.engine.dispose()
                db.engines["audit"].dispose()
    lines = ["# Screenshot evidence", "", "Generated with temporary SQLite databases and synthetic accounts only.", ""]
    for number, (filename, caption, evidence) in CAPTIONS.items():
        status = "captured" if number in captured else "not captured"
        lines.append(f"- **{filename}** — {caption}; {status}; requirement/control: {evidence}")
    (OUT/"figures.md").write_text("\n".join(lines)+"\n", encoding="utf-8")
    print(f"Captured {len(captured)} of {len(CAPTIONS)} figures")

if __name__ == "__main__": main()
