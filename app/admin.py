import csv
import io
import re
import smtplib
from datetime import date, datetime, time, timezone

from email_validator import EmailNotValidError, validate_email
from flask import (
    Blueprint,
    current_app,
    Response,
    abort,
    flash,
    redirect,
    render_template,
    request,
    url_for,
)
from flask_login import current_user
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import joinedload

from app import db
from app.audit import record_audit, verify_audit_chain
from app.auth import send_password_reset_link
from app.cases import ALL_STATUSES, CATEGORIES
from app.decorators import role_required
from app.models import (
    AuditLog,
    CaseAssignment,
    CaseHistory,
    CaseMessage,
    CaseSatisfactionRating,
    DepartmentCategory,
    StaffCaseOutcome,
    SupportDepartment,
    SupportCase,
    User,
)
from app.mailer import email_delivery_configured
from app.notifications import active_administrators, send_case_notification

admin_bp = Blueprint("admin", __name__, url_prefix="/admin")

USER_MANAGEMENT_PAGE_SIZE = 10
MAX_USER_MANAGEMENT_PAGE = (2**63 - 1) // USER_MANAGEMENT_PAGE_SIZE
REPORT_PAGE_SIZE = 10
MAX_REPORT_PAGE = (2**63 - 1) // REPORT_PAGE_SIZE
AUDIT_PAGE_SIZE = 25
MAX_AUDIT_PAGE = (2**63 - 1) // AUDIT_PAGE_SIZE
ARCHIVED_CASE_PAGE_SIZE = 10
MAX_ARCHIVED_CASE_PAGE = (2**63 - 1) // ARCHIVED_CASE_PAGE_SIZE
RATING_PAGE_SIZE = 10
MAX_RATING_PAGE = (2**63 - 1) // RATING_PAGE_SIZE


def _report_query():
    category = request.args.get("category", "")
    status = request.args.get("status", "")
    start_text = request.args.get("from_date", "")
    end_text = request.args.get("to_date", "")
    if category and category not in CATEGORIES:
        abort(400)
    if status and status not in ALL_STATUSES:
        abort(400)
    try:
        start_date = date.fromisoformat(start_text) if start_text else None
        end_date = date.fromisoformat(end_text) if end_text else None
    except ValueError:
        abort(400)
    if (
        (start_date and start_date.isoformat() != start_text)
        or (end_date and end_date.isoformat() != end_text)
        or (start_date and end_date and start_date > end_date)
    ):
        abort(400)

    filters = {
        "category": category,
        "status": status,
        "from_date": start_text,
        "to_date": end_text,
    }
    query = SupportCase.query
    if category:
        query = query.filter(SupportCase.category == category)
    if status:
        query = query.filter(SupportCase.status == status)
    if start_date:
        query = query.filter(
            SupportCase.submission_date >= datetime.combine(start_date, time.min)
        )
    if end_date:
        query = query.filter(
            SupportCase.submission_date <= datetime.combine(end_date, time.max)
        )
    return filters, query


def _report_cases(page_number=None):
    filters, query = _report_query()
    total_cases = query.count()
    category_counts = dict(
        query.with_entities(SupportCase.category, func.count(SupportCase.id))
        .group_by(SupportCase.category)
        .all()
    )
    status_counts = dict(
        query.with_entities(SupportCase.status, func.count(SupportCase.id))
        .group_by(SupportCase.status)
        .all()
    )

    closure_dates_query = db.session.query(
        CaseHistory.case_id,
        func.max(CaseHistory.updated_at).label("resolved_at"),
    ).filter(CaseHistory.new_status == "Closed").group_by(CaseHistory.case_id)
    closure_dates_subquery = closure_dates_query.subquery()
    elapsed_hours = (
        func.julianday(closure_dates_subquery.c.resolved_at)
        - func.julianday(SupportCase.submission_date)
    ) * 24
    average_resolution, resolution_count = (
        query.filter(SupportCase.status == "Closed")
        .join(
            closure_dates_subquery,
            closure_dates_subquery.c.case_id == SupportCase.id,
        )
        .filter(elapsed_hours >= 0)
        .with_entities(func.avg(elapsed_hours), func.count(SupportCase.id))
        .one()
    )

    unassigned_cases = query.filter(
        SupportCase.assigned_to_id.is_(None),
        SupportCase.status.notin_(("Closed", "Withdrawn")),
    ).count()
    outstanding_cases = query.filter(
        SupportCase.status.notin_(("Closed", "Withdrawn"))
    ).count()
    first_assignments = (
        db.session.query(
            CaseAssignment.case_id.label("case_id"),
            func.min(CaseAssignment.assigned_at).label("first_assigned_at"),
        )
        .filter(CaseAssignment.action == "assigned")
        .group_by(CaseAssignment.case_id)
        .subquery()
    )
    assignment_elapsed = (
        func.julianday(first_assignments.c.first_assigned_at)
        - func.julianday(SupportCase.submission_date)
    ) * 24
    average_assignment_delay, assignment_count = (
        query.join(
            first_assignments,
            first_assignments.c.case_id == SupportCase.id,
        )
        .filter(assignment_elapsed >= 0)
        .with_entities(func.avg(assignment_elapsed), func.count(SupportCase.id))
        .one()
    )
    first_staff_responses = (
        db.session.query(
            CaseMessage.case_id.label("case_id"),
            func.min(CaseMessage.created_at).label("first_response_at"),
        )
        .join(User, User.id == CaseMessage.author_id)
        .filter(User.role == "staff")
        .group_by(CaseMessage.case_id)
        .subquery()
    )
    first_response_elapsed = (
        func.julianday(first_staff_responses.c.first_response_at)
        - func.julianday(SupportCase.submission_date)
    ) * 24
    average_first_response, first_response_count = (
        query.join(
            first_staff_responses,
            first_staff_responses.c.case_id == SupportCase.id,
        )
        .filter(first_response_elapsed >= 0)
        .with_entities(func.avg(first_response_elapsed), func.count(SupportCase.id))
        .one()
    )

    staff_workload_query = (
        query.filter(
            SupportCase.assigned_to_id.is_not(None),
            SupportCase.status.notin_(("Closed", "Withdrawn")),
        )
        .join(User, SupportCase.assigned_to_id == User.id)
        .with_entities(
            User.id,
            User.full_name,
            func.count(SupportCase.id),
        )
        .group_by(User.id, User.first_name, User.surname)
        .order_by(func.count(SupportCase.id).desc(), User.first_name, User.surname)
        .all()
    )

    ordered_query = query.options(
        joinedload(SupportCase.student),
        joinedload(SupportCase.assigned_to),
    ).order_by(SupportCase.submission_date.desc(), SupportCase.id.desc())
    pagination = None
    if page_number is None:
        cases = ordered_query.all()
    else:
        pagination = ordered_query.paginate(
            page=page_number,
            per_page=REPORT_PAGE_SIZE,
            error_out=False,
        )
        cases = pagination.items

    closed_ids = [case.id for case in cases if case.status == "Closed"]
    page_ids = [case.id for case in cases]
    closure_dates = {}
    assignment_dates = {}
    first_response_dates = {}
    if closed_ids:
        closure_dates = dict(
            db.session.query(
                CaseHistory.case_id,
                func.max(CaseHistory.updated_at),
            )
            .filter(
                CaseHistory.case_id.in_(closed_ids),
                CaseHistory.new_status == "Closed",
            )
            .group_by(CaseHistory.case_id)
            .all()
        )
    if page_ids:
        assignment_dates = dict(
            db.session.query(
                CaseAssignment.case_id,
                func.max(CaseAssignment.assigned_at),
            )
            .filter(
                CaseAssignment.case_id.in_(page_ids),
                CaseAssignment.action == "assigned",
            )
            .group_by(CaseAssignment.case_id)
            .all()
        )
        first_response_dates = dict(
            db.session.query(
                CaseMessage.case_id,
                func.min(CaseMessage.created_at),
            )
            .join(User, User.id == CaseMessage.author_id)
            .filter(
                CaseMessage.case_id.in_(page_ids),
                User.role == "staff",
            )
            .group_by(CaseMessage.case_id)
            .all()
        )

    report_cases = []
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    for case in cases:
        resolved_at = closure_dates.get(case.id)
        resolution_hours = None
        if resolved_at:
            elapsed = (resolved_at - case.submission_date).total_seconds() / 3600
            if elapsed >= 0:
                resolution_hours = round(elapsed, 1)
            else:
                resolved_at = None
        report_cases.append(
            {
                "case": case,
                "assignment_at": (
                    assignment_dates.get(case.id)
                    if case.assigned_to_id is not None
                    else None
                ),
                "assignment_delay_hours": round(
                    max(
                        (
                            (assignment_dates[case.id] - case.submission_date)
                            if case.id in assignment_dates
                            else (now - case.submission_date)
                        ).total_seconds(),
                        0,
                    )
                    / 3600,
                    1,
                ),
                "first_response_at": first_response_dates.get(case.id),
                "first_response_hours": (
                    round(
                        (
                            first_response_dates[case.id] - case.submission_date
                        ).total_seconds()
                        / 3600,
                        1,
                    )
                    if case.id in first_response_dates
                    else None
                ),
                "resolved_at": resolved_at,
                "resolution_hours": resolution_hours,
            }
        )

    category_rows = [
        {
            "name": name,
            "count": count,
            "percent": round(count * 100 / max(category_counts.values(), default=1)),
        }
        for name, count in sorted(category_counts.items())
    ]
    status_rows = [
        {
            "name": name,
            "count": status_counts.get(name, 0),
            "percent": round(
                status_counts.get(name, 0) * 100 / max(status_counts.values(), default=1)
            ),
        }
        for name in sorted(set(ALL_STATUSES) | set(status_counts))
    ]
    return {
        "filters": filters,
        "categories": CATEGORIES,
        "statuses": ALL_STATUSES,
        "cases": report_cases,
        "total_cases": total_cases,
        "closed_cases": status_counts.get("Closed", 0),
        "unassigned_cases": unassigned_cases,
        "outstanding_cases": outstanding_cases,
        "average_assignment_delay_hours": (
            round(float(average_assignment_delay), 1)
            if average_assignment_delay is not None
            else None
        ),
        "assignment_count": assignment_count,
        "average_first_response_hours": (
            round(float(average_first_response), 1)
            if average_first_response is not None
            else None
        ),
        "first_response_count": first_response_count,
        "average_resolution_hours": (
            round(float(average_resolution), 1)
            if average_resolution is not None
            else None
        ),
        "resolution_count": resolution_count,
        "category_rows": category_rows,
        "status_rows": status_rows,
        "staff_workload": sorted(
            (
                {"name": name, "count": count}
                for _user_id, name, count in staff_workload_query
            ),
            key=lambda entry: (-entry["count"], entry["name"]),
        ),
        "pagination": pagination,
    }


def _safe_csv_cell(value):
    if isinstance(value, str) and value.startswith(("=", "+", "-", "@", "\t", "\r")):
        return "'" + value
    return value


def _return_active_cases_to_queue(staff_id, administrator_id, reason):
    cases = SupportCase.query.filter(
        SupportCase.assigned_to_id == staff_id,
        SupportCase.status.notin_(("Closed", "Withdrawn")),
    ).all()
    for case in cases:
        case.assigned_to_id = None
        db.session.add(
            CaseAssignment(
                case_id=case.id,
                staff_id=staff_id,
                assigned_by_id=administrator_id,
                action="unassigned",
            )
        )
        db.session.add(
            CaseHistory(
                case_id=case.id,
                updated_by_id=administrator_id,
                previous_status=case.status,
                new_status=case.status,
                update_description=reason,
            )
        )
        record_audit(
            administrator_id,
            "CASE_RETURNED_TO_QUEUE",
            "SupportCase",
            case.id,
            reason,
        )
    return cases


def _notify_reassigned_cases(cases):
    delivered = True
    administrators = active_administrators()
    for case in cases:
        if not send_case_notification(
            "assignment",
            case.id,
            [case.student, *administrators],
        ):
            delivered = False
    return delivered


def _database_available(engine):
    try:
        with engine.connect() as connection:
            connection.exec_driver_sql("SELECT 1").scalar_one()
    except SQLAlchemyError:
        current_app.logger.exception("System status database check failed.")
        return False
    return True


@admin_bp.route("/")
@role_required("administrator")
def overview():
    total_cases = SupportCase.query.count()
    new_cases = SupportCase.query.filter_by(status="New").count()
    active_cases = SupportCase.query.filter(
        SupportCase.status.in_(("In Progress", "Awaiting Student"))
    ).count()
    unassigned_cases = SupportCase.query.filter(
        SupportCase.status.notin_(("Closed", "Withdrawn")),
        SupportCase.assigned_to_id.is_(None),
    ).count()
    active_users = User.query.filter_by(is_active=True, is_approved=True).count()
    disabled_users = User.query.filter_by(is_active=False, is_approved=True).count()
    pending_staff = User.query.filter_by(role="staff", is_approved=False).count()
    pending_administrators = User.query.filter_by(
        role="administrator", is_approved=False
    ).count()
    recent_cases = SupportCase.query.order_by(
        SupportCase.last_updated.desc(), SupportCase.id.desc()
    ).limit(6).all()

    return render_template(
        "admin/overview.html",
        total_cases=total_cases,
        new_cases=new_cases,
        active_cases=active_cases,
        unassigned_cases=unassigned_cases,
        active_users=active_users,
        disabled_users=disabled_users,
        pending_staff=pending_staff,
        pending_administrators=pending_administrators,
        recent_cases=recent_cases,
        review_cases=SupportCase.query.filter_by(admin_review_requested=True)
        .order_by(SupportCase.last_updated.desc(), SupportCase.id.desc())
        .limit(5)
        .all(),
        review_count=SupportCase.query.filter_by(admin_review_requested=True).count(),
        review_outcomes={
            outcome.case_id: outcome
            for outcome in StaffCaseOutcome.query.filter_by(
                state="pending_admin"
            )
            .options(joinedload(StaffCaseOutcome.staff))
            .order_by(StaffCaseOutcome.created_at, StaffCaseOutcome.id)
            .all()
        },
    )


@admin_bp.route("/archived-cases")
@role_required("administrator")
def archived_cases():
    page_number = request.args.get("page", default=1, type=int) or 1
    page_number = min(max(page_number, 1), MAX_ARCHIVED_CASE_PAGE)
    query = (
        SupportCase.query.filter(
            SupportCase.history.any(CaseHistory.update_description == "Case archived")
        )
        .options(joinedload(SupportCase.student))
        .order_by(SupportCase.last_updated.desc(), SupportCase.id.desc())
    )
    pagination = query.paginate(
        page=page_number,
        per_page=ARCHIVED_CASE_PAGE_SIZE,
        error_out=False,
    )
    if pagination.pages and page_number > pagination.pages:
        return redirect(url_for("admin.archived_cases", page=pagination.pages))
    case_ids = [case.id for case in pagination.items]
    archived_at = {}
    if case_ids:
        archived_at = dict(
            db.session.query(CaseHistory.case_id, func.max(CaseHistory.updated_at))
            .filter(
                CaseHistory.case_id.in_(case_ids),
                CaseHistory.update_description == "Case archived",
            )
            .group_by(CaseHistory.case_id)
            .all()
        )
    page_urls = {
        key: url_for("admin.archived_cases", page=value)
        for key, value in (
            ("previous", pagination.prev_num),
            ("next", pagination.next_num),
        )
        if (key == "previous" and pagination.has_prev)
        or (key == "next" and pagination.has_next)
    }
    return render_template(
        "admin/archived_cases.html",
        cases=pagination.items,
        pagination=pagination,
        archived_at=archived_at,
        page_urls=page_urls,
    )


@admin_bp.route("/system-status")
@role_required("administrator")
def system_status():
    operational_database_available = _database_available(db.engine)
    audit_database_available = _database_available(db.engines["audit"])
    mail_ready = email_delivery_configured()
    audit_chain_valid = None
    if audit_database_available:
        try:
            audit_chain_valid = verify_audit_chain()
        except SQLAlchemyError:
            current_app.logger.exception("System status audit check failed.")

    checks = [
        {
            "name": "Operational database",
            "status": "Available" if operational_database_available else "Unavailable",
            "healthy": operational_database_available,
        },
        {
            "name": "Audit database",
            "status": "Available" if audit_database_available else "Unavailable",
            "healthy": audit_database_available,
        },
        {
            "name": "Audit-chain integrity",
            "status": (
                "Verified"
                if audit_chain_valid is True
                else "Invalid"
                if audit_chain_valid is False
                else "Not checked"
            ),
            "healthy": audit_chain_valid is True,
        },
        {
            "name": "Email delivery",
            "status": (
                "Configured"
                if mail_ready
                else "Not configured or incomplete"
            ),
            "healthy": mail_ready,
        },
        {
            "name": "SMTP transport encryption",
            "status": (
                "TLS enabled"
                if current_app.config.get("MAIL_USE_TLS")
                else "TLS disabled"
            ),
            "healthy": bool(current_app.config.get("MAIL_USE_TLS")),
        },
        {
            "name": "Encryption key",
            "status": (
                "Present; existing ciphertext compatibility not verified"
                if current_app.config.get("ENCRYPTION_KEY")
                else "Missing"
            ),
            "healthy": bool(current_app.config.get("ENCRYPTION_KEY")),
        },
        {
            "name": "Authenticator MFA policy",
            "status": "Required" if current_app.config.get("MFA_REQUIRED") else "Optional",
            "healthy": True,
        },
        {
            "name": "Secure session cookies",
            "status": (
                "Enabled"
                if current_app.config.get("SESSION_COOKIE_SECURE")
                else "Disabled"
            ),
            "healthy": bool(current_app.config.get("SESSION_COOKIE_SECURE")),
        },
    ]
    return render_template("admin/system_status.html", checks=checks)


@admin_bp.route("/reports")
@role_required("administrator")
def reports():
    page_number = request.args.get("page", default=1, type=int) or 1
    page_number = min(max(page_number, 1), MAX_REPORT_PAGE)
    report = _report_cases(page_number)
    pagination = report["pagination"]
    if pagination.pages and page_number > pagination.pages:
        return redirect(
            url_for("admin.reports", page=pagination.pages, **report["filters"])
        )
    page_urls = {}
    if pagination.has_prev:
        page_urls["previous"] = url_for(
            "admin.reports", page=pagination.prev_num, **report["filters"]
        )
    if pagination.has_next:
        page_urls["next"] = url_for(
            "admin.reports", page=pagination.next_num, **report["filters"]
        )
    report["page_urls"] = page_urls
    return render_template("admin/reports.html", **report)


@admin_bp.route("/reports.csv")
@role_required("administrator")
def export_report():
    report = _report_cases()
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(
        (
            "Case ID",
            "Student",
            "Category",
            "Status",
            "Priority",
            "Submitted",
            "Last updated",
            "Assigned staff",
            "Resolved",
            "Resolution hours",
        )
    )
    for row in report["cases"]:
        case = row["case"]
        writer.writerow(
            _safe_csv_cell(value)
            for value in (
                case.id,
                case.student.full_name,
                case.category,
                case.status,
                case.priority,
                case.submission_date.isoformat(),
                case.last_updated.isoformat(),
                case.assigned_to.full_name if case.assigned_to else "",
                row["resolved_at"].isoformat() if row["resolved_at"] else "",
                row["resolution_hours"]
                if row["resolution_hours"] is not None
                else "",
            )
        )
    record_audit(
        current_user.id,
        "CASE_REPORT_EXPORTED",
        "SupportCase",
        details=(
            f"Rows: {report['total_cases']}; "
            f"category: {report['filters']['category'] or 'all'}; "
            f"status: {report['filters']['status'] or 'all'}"
        ),
    )
    db.session.commit()
    response = Response(output.getvalue(), mimetype="text/csv")
    response.headers["Content-Disposition"] = (
        'attachment; filename="unicare-case-report.csv"'
    )
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


def _render_user_profile(user):
    profile_fields = (
        "username",
        "first_name",
        "surname",
        "email",
        "phone_number",
        "student_id",
        "course",
        "study_level",
    )
    form_values = {
        field: request.form.get(field, getattr(user, field) or "")
        for field in profile_fields
    }
    user_cases = SupportCase.query.filter(
        or_(
            SupportCase.student_id == user.id,
            SupportCase.assigned_to_id == user.id,
        )
    ).order_by(SupportCase.last_updated.desc(), SupportCase.id.desc()).limit(10).all()
    user_audit = (
        AuditLog.query.filter_by(target_type="User", target_id=user.id)
        .order_by(AuditLog.created_at.desc())
        .limit(10)
        .all()
    )
    return render_template(
        "admin/user_profile.html",
        user=user,
        form_values=form_values,
        user_cases=user_cases,
        user_audit=user_audit,
    )


@admin_bp.route("/users")
@role_required("administrator")
def users():
    search = request.args.get("q", "").strip()
    role = request.args.get("role", "")
    status = request.args.get("status", "")
    if len(search) > 100:
        flash("Search text must be 100 characters or fewer.", "danger")
        search = search[:100]
    if role and role not in ("student", "staff", "administrator"):
        flash("Invalid role filter.", "danger")
        role = ""
    if status and status not in ("active", "disabled", "pending"):
        flash("Invalid account status filter.", "danger")
        status = ""

    query = User.query
    if search:
        pattern = f"%{search}%"
        query = query.filter(
            or_(
                User.full_name.ilike(pattern),
                User.username.ilike(pattern),
                User.email.ilike(pattern),
                User.student_id.ilike(pattern),
            )
        )
    if role:
        query = query.filter(User.role == role)
    if status == "pending":
        query = query.filter(
            User.role.in_(("staff", "administrator")),
            User.is_approved.is_(False),
        )
    elif status:
        query = query.filter(
            User.is_approved.is_(True),
            User.is_active.is_(status == "active"),
        )
    filters = {"q": search, "role": role, "status": status}
    page_number = request.args.get("page", default=1, type=int) or 1
    page_number = min(max(page_number, 1), MAX_USER_MANAGEMENT_PAGE)
    pagination = query.order_by(User.full_name, User.id).paginate(
        page=page_number,
        per_page=USER_MANAGEMENT_PAGE_SIZE,
        error_out=False,
    )
    if pagination.pages and page_number > pagination.pages:
        return redirect(
            url_for("admin.users", page=pagination.pages, **filters)
        )
    page_urls = {}
    if pagination.has_prev:
        page_urls["previous"] = url_for(
            "admin.users", page=pagination.prev_num, **filters
        )
    if pagination.has_next:
        page_urls["next"] = url_for(
            "admin.users", page=pagination.next_num, **filters
        )
    return render_template(
        "admin/users.html",
        users=pagination.items,
        pagination=pagination,
        page_urls=page_urls,
        filters=filters,
    )


@admin_bp.route("/users/<int:user_id>/profile", methods=["GET", "POST"])
@role_required("administrator")
def user_profile(user_id):
    user = db.session.get(User, user_id)
    if not user:
        abort(404)
    if request.method == "POST":
        username = request.form.get("username", "").strip().lower()
        first_name = request.form.get("first_name", "").strip()
        surname = request.form.get("surname", "").strip()
        email = request.form.get("email", "").strip().lower()
        phone_number = request.form.get("phone_number", "").strip() or None
        student_id = request.form.get("student_id", "").strip().upper() or None
        course = request.form.get("course", "").strip() or None
        study_level = request.form.get("study_level", "").strip() or None
        errors = []

        if not re.fullmatch(r"[a-z0-9_.-]{3,32}", username):
            errors.append("Username must be 3 to 32 characters and use letters, numbers, dots, underscores or hyphens.")
        if not first_name or len(first_name) > 80:
            errors.append("Enter a first name using no more than 80 characters.")
        if not surname or len(surname) > 100:
            errors.append("Enter a surname using no more than 100 characters.")
        if phone_number and len(phone_number) > 30:
            errors.append("Phone number must be 30 characters or fewer.")
        if user.role == "student":
            if not student_id or len(student_id) > 20:
                errors.append("Students must have a student ID of 20 characters or fewer.")
            if not course or len(course) > 150:
                errors.append("Students must have a course of 150 characters or fewer.")
            if study_level and study_level not in (
                "Foundation",
                "Undergraduate",
                "Postgraduate",
                "Other",
            ):
                errors.append("Choose a valid study level.")
        else:
            student_id = None
            course = None
            study_level = None
        try:
            email = validate_email(email, check_deliverability=False).normalized
        except EmailNotValidError:
            errors.append("Enter a valid email address.")

        duplicates = User.query.filter(
            User.id != user.id,
            or_(User.username == username, User.email == email),
        ).first()
        if duplicates:
            errors.append("That username or email address is already in use.")
        if student_id and User.query.filter(
            User.id != user.id, User.student_id == student_id
        ).first():
            errors.append("That student ID is already in use.")

        if errors:
            for error in errors:
                flash(error, "danger")
            return _render_user_profile(user)

        updates = {
            "username": username,
            "first_name": first_name,
            "surname": surname,
            "email": email,
            "phone_number": phone_number,
            "student_id": student_id,
            "course": course,
            "study_level": study_level,
        }
        changed_fields = [
            field for field, value in updates.items() if getattr(user, field) != value
        ]
        if changed_fields:
            for field, value in updates.items():
                setattr(user, field, value)
            record_audit(
                current_user.id,
                "USER_PROFILE_UPDATED",
                "User",
                user.id,
                "Updated fields: " + ", ".join(changed_fields),
            )
            db.session.commit()
            flash("User profile updated.", "success")
        else:
            flash("No profile changes to save.", "info")
        return redirect(url_for("admin.user_profile", user_id=user.id))

    return _render_user_profile(user)


@admin_bp.route("/users/<int:user_id>/reset-password", methods=["POST"])
@role_required("administrator")
def reset_user_password(user_id):
    user = db.session.get(User, user_id)
    if not user:
        abort(404)
    if not user.is_active or not user.is_approved:
        flash("Only active, approved accounts can receive a reset link.", "danger")
        return redirect(url_for("admin.user_profile", user_id=user.id))
    try:
        send_password_reset_link(user)
    except (OSError, RuntimeError, smtplib.SMTPException):
        record_audit(
            current_user.id,
            "ADMIN_PASSWORD_RESET_EMAIL_FAILED",
            "User",
            user.id,
        )
        db.session.commit()
        flash(
            "The reset email could not be sent. Check the email delivery settings and try again.",
            "danger",
        )
    else:
        record_audit(
            current_user.id,
            "ADMIN_PASSWORD_RESET_EMAIL_SENT",
            "User",
            user.id,
        )
        db.session.commit()
        flash("A password reset link was sent to the user's email.", "success")
    return redirect(url_for("admin.user_profile", user_id=user.id))


def _render_department_edit(department):
    staff = (
        User.query.filter_by(role="staff", is_active=True, is_approved=True)
        .order_by(User.full_name)
        .all()
    )
    selected_categories = (
        set(request.form.getlist("categories"))
        if request.method == "POST"
        else {item.category for item in department.categories}
    )
    selected_staff = (
        {int(value) for value in request.form.getlist("staff_ids") if value.isdecimal()}
        if request.method == "POST"
        else {user.id for user in department.staff}
    )
    return render_template(
        "admin/department_form.html",
        department=department,
        categories=CATEGORIES,
        selected_categories=selected_categories,
        staff=staff,
        selected_staff=selected_staff,
    )


@admin_bp.route("/departments", methods=["GET", "POST"])
@role_required("administrator")
def departments():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        description = request.form.get("description", "").strip()
        if not name or len(name) > 100 or len(description) > 500:
            flash("Enter a department name and description of up to 500 characters.", "danger")
        elif SupportDepartment.query.filter(
            func.lower(SupportDepartment.name) == name.lower()
        ).first():
            flash("A department with that name already exists.", "danger")
        else:
            department = SupportDepartment(name=name, description=description)
            db.session.add(department)
            db.session.flush()
            record_audit(
                current_user.id,
                "DEPARTMENT_CREATED",
                "SupportDepartment",
                department.id,
            )
            db.session.commit()
            flash("Department created. Assign staff and categories to finish setup.", "success")
            return redirect(url_for("admin.edit_department", department_id=department.id))
    department_list = SupportDepartment.query.order_by(SupportDepartment.name).all()
    return render_template(
        "admin/departments.html",
        departments=department_list,
    )


@admin_bp.route("/departments/<int:department_id>", methods=["GET", "POST"])
@role_required("administrator")
def edit_department(department_id):
    department = db.session.get(SupportDepartment, department_id)
    if not department:
        abort(404)
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        description = request.form.get("description", "").strip()
        is_active = request.form.get("is_active") == "yes"
        category_names = request.form.getlist("categories")
        staff_ids_text = request.form.getlist("staff_ids")
        if (
            not name
            or len(name) > 100
            or len(description) > 500
            or any(category not in CATEGORIES for category in category_names)
        ):
            flash("Enter valid department details and choose supported categories.", "danger")
            return _render_department_edit(department)
        if SupportDepartment.query.filter(
            SupportDepartment.id != department.id,
            func.lower(SupportDepartment.name) == name.lower(),
        ).first():
            flash("A department with that name already exists.", "danger")
            return _render_department_edit(department)
        if any(not value.isdecimal() for value in staff_ids_text):
            flash("Choose valid staff members.", "danger")
            return _render_department_edit(department)
        requested_staff_ids = {int(value) for value in staff_ids_text}
        selected_staff = User.query.filter(
            User.id.in_(requested_staff_ids),
            User.role == "staff",
            User.is_active.is_(True),
            User.is_approved.is_(True),
        ).all() if requested_staff_ids else []
        if {user.id for user in selected_staff} != requested_staff_ids:
            flash("Only active, approved staff can be assigned to a department.", "danger")
            return _render_department_edit(department)
        if not is_active and requested_staff_ids:
            flash("Remove staff assignments before deactivating a department.", "danger")
            return _render_department_edit(department)

        changed_details = []
        if department.name != name:
            department.name = name
            changed_details.append("name")
        if department.description != description:
            department.description = description
            changed_details.append("description")
        if department.is_active != is_active:
            department.is_active = is_active
            changed_details.append("active status")

        old_categories = {item.category for item in department.categories}
        requested_categories = set(category_names)
        if old_categories != requested_categories:
            for item in list(department.categories):
                db.session.delete(item)
            db.session.add_all(
                DepartmentCategory(department_id=department.id, category=category)
                for category in sorted(requested_categories)
            )
            changed_details.append("category assignments")

        staff_to_update = {
            user.id: user
            for user in User.query.filter(
                User.role == "staff",
                User.department_id == department.id,
            ).all()
        }
        staff_to_update.update({user.id: user for user in selected_staff})
        for staff_user in staff_to_update.values():
            new_department_id = (
                department.id if staff_user.id in requested_staff_ids else None
            )
            if staff_user.department_id != new_department_id:
                previous_department_id = staff_user.department_id
                staff_user.department_id = new_department_id
                record_audit(
                    current_user.id,
                    "STAFF_DEPARTMENT_CHANGED",
                    "User",
                    staff_user.id,
                    f"Department changed from {previous_department_id or 'none'} "
                    f"to {new_department_id or 'none'}",
                )
                changed_details.append("staff assignments")

        if changed_details:
            record_audit(
                current_user.id,
                "DEPARTMENT_UPDATED",
                "SupportDepartment",
                department.id,
                "Updated: " + ", ".join(sorted(set(changed_details))),
            )
            db.session.commit()
            flash("Department settings saved.", "success")
        else:
            flash("No department changes to save.", "info")
        return redirect(url_for("admin.edit_department", department_id=department.id))
    return _render_department_edit(department)


@admin_bp.route("/users/new", methods=["GET", "POST"])
@role_required("administrator")
def new_user():
    if request.method == "POST":
        username = request.form.get("username", "").strip().lower()
        first_name = request.form.get("first_name", "").strip()
        surname = request.form.get("surname", "").strip()
        phone_number = request.form.get("phone_number", "").strip() or None
        email = request.form.get("email", "").strip().lower()
        role = request.form.get("role", "").strip().lower()
        password = request.form.get("password", "")
        password_confirmation = request.form.get("confirm_password", "")
        student_id = request.form.get("student_id", "").strip().upper() or None
        course = request.form.get("course", "").strip() or None
        study_level = request.form.get("study_level", "").strip() or None

        errors = []
        if not re.fullmatch(r"[a-z0-9_.-]{3,32}", username):
            errors.append(
                "Username must be 3 to 32 characters and use letters, numbers, dots, underscores or hyphens."
            )
        if not first_name or len(first_name) > 80:
            errors.append("Enter a first name using no more than 80 characters.")
        if not surname or len(surname) > 100:
            errors.append("Enter a surname using no more than 100 characters.")
        if phone_number and len(phone_number) > 30:
            errors.append("Phone number must be 30 characters or fewer.")
        if role not in ("student", "staff", "administrator"):
            errors.append("Invalid role.")
        if role == "student":
            if not student_id:
                errors.append("Students must have a student ID.")
            elif len(student_id) > 20:
                errors.append("Student ID must be 20 characters or fewer.")
            if not course:
                errors.append("Students must have a course.")
            elif len(course) > 150:
                errors.append("Course must be 150 characters or fewer.")
        if study_level and study_level not in (
            "Foundation",
            "Undergraduate",
            "Postgraduate",
            "Other",
        ):
            errors.append("Choose a valid study level.")
        if len(password) < 12 or len(password) > 128:
            errors.append("Password must be between 12 and 128 characters.")
        elif password != password_confirmation:
            errors.append("Password and confirmation do not match.")
        try:
            email = validate_email(email, check_deliverability=False).normalized
        except EmailNotValidError:
            errors.append("Enter a valid email address.")

        if errors:
            for error in errors:
                flash(error, "danger")
            return render_template("admin/new_user.html")

        duplicate_errors = []
        if User.query.filter(func.lower(User.username) == username).first():
            duplicate_errors.append("That username is already in use.")
        if User.query.filter(func.lower(User.email) == email).first():
            duplicate_errors.append("That email address is already in use.")
        if student_id and User.query.filter(
            func.upper(User.student_id) == student_id
        ).first():
            duplicate_errors.append("That student ID is already in use.")
        if duplicate_errors:
            for error in duplicate_errors:
                flash(error, "danger")
            return render_template("admin/new_user.html")

        user = User(
            username=username,
            first_name=first_name,
            surname=surname,
            phone_number=phone_number,
            email=email,
            role=role,
            student_id=student_id,
            course=course,
            study_level=study_level,
        )
        user.set_password(password)
        db.session.add(user)
        try:
            db.session.flush()
            record_audit(current_user.id, "USER_CREATED", "User", user.id)
            db.session.commit()
        except IntegrityError as error:
            db.session.rollback()
            duplicate_errors = []
            if User.query.filter(func.lower(User.username) == username).first():
                duplicate_errors.append("That username is already in use.")
            if User.query.filter(func.lower(User.email) == email).first():
                duplicate_errors.append("That email address is already in use.")
            if student_id and User.query.filter(
                func.upper(User.student_id) == student_id
            ).first():
                duplicate_errors.append("That student ID is already in use.")
            if duplicate_errors:
                for duplicate_error in duplicate_errors:
                    flash(duplicate_error, "danger")
            else:
                current_app.logger.error(
                    "Administrator account creation failed with %s.",
                    type(error).__name__,
                )
                flash(
                    "The account could not be created because the database rejected "
                    "the submitted account details.",
                    "danger",
                )
            return render_template("admin/new_user.html")

        flash("User created successfully.", "success")
        return redirect(url_for("admin.users"))
    return render_template("admin/new_user.html")


@admin_bp.route("/users/<int:user_id>/toggle", methods=["POST"])
@role_required("administrator")
def toggle_user(user_id):
    user = db.session.get(User, user_id)
    if not user:
        flash("User not found.", "danger")
        return redirect(url_for("admin.users"))
    if user.id == current_user.id:
        flash("You cannot deactivate your own account.", "danger")
        return redirect(url_for("admin.users"))
    returned_cases = []
    if not user.is_approved:
        if user.role not in ("staff", "administrator"):
            flash(
                "Only pending staff or administrator applications can be approved here.",
                "danger",
            )
            return redirect(url_for("admin.users"))
        user.is_approved = True
        user.is_active = True
        role_label = "Staff" if user.role == "staff" else "Administrator"
        action = (
            "STAFF_ACCOUNT_APPROVED"
            if user.role == "staff"
            else "ADMIN_APPLICATION_APPROVED"
        )
        details = f"{role_label} applicant approved"
        flash(f"{role_label} application approved and activated.", "success")
    else:
        if user.is_active and user.role == "staff":
            returned_cases = _return_active_cases_to_queue(
                user.id,
                current_user.id,
                "Assigned staff account deactivated; active case returned to queue",
            )
        user.is_active = not user.is_active
        action = "USER_STATUS_CHANGED"
        details = f"Active: {user.is_active}"
        flash("User status updated.", "success")
    user.session_version += 1
    record_audit(
        current_user.id,
        action,
        "User",
        user.id,
        details,
    )
    db.session.commit()
    if returned_cases and not _notify_reassigned_cases(returned_cases):
        flash(
            "The account was updated, but one or more case notification emails "
            "could not be sent. Check the email delivery settings.",
            "warning",
        )
    return redirect(url_for("admin.users"))


@admin_bp.route("/users/<int:user_id>/reject", methods=["POST"])
@role_required("administrator")
def reject_application(user_id):
    user = db.session.get(User, user_id)
    if not user:
        flash("User not found.", "danger")
        return redirect(url_for("admin.users"))
    if user.role not in ("staff", "administrator") or user.is_approved:
        flash(
            "Only pending staff or administrator applications can be rejected.",
            "danger",
        )
        return redirect(url_for("admin.users"))

    role_label = "staff" if user.role == "staff" else "administrator"
    record_audit(
        current_user.id,
        "STAFF_APPLICATION_REJECTED"
        if user.role == "staff"
        else "ADMIN_APPLICATION_REJECTED",
        "User",
        user.id,
        f"Pending {role_label} application rejected",
    )
    db.session.delete(user)
    db.session.commit()
    flash(f"{role_label.capitalize()} application rejected and removed.", "success")
    return redirect(url_for("admin.users"))


@admin_bp.route("/users/<int:user_id>/role", methods=["POST"])
@role_required("administrator")
def update_user_role(user_id):
    user = db.session.get(User, user_id)
    if not user:
        flash("User not found.", "danger")
        return redirect(url_for("admin.users"))

    role = request.form.get("role", "")
    if role not in ("student", "staff", "administrator"):
        flash("Invalid role.", "danger")
        return redirect(url_for("admin.users"))
    if not user.is_approved:
        flash(
            "Approve this pending staff or administrator application before changing its role.",
            "danger",
        )
        return redirect(url_for("admin.users"))
    if user.id == current_user.id and role != user.role:
        flash("You cannot change your own role.", "danger")
        return redirect(url_for("admin.users"))

    old_role = user.role
    returned_cases = []
    if old_role == "staff" and role != "staff":
        returned_cases = _return_active_cases_to_queue(
            user.id,
            current_user.id,
            "Assigned staff role removed; active case returned to queue",
        )
    if old_role != role:
        user.session_version += 1
    user.role = role
    record_audit(
        current_user.id,
        "USER_ROLE_CHANGED",
        "User",
        user.id,
        f"Role changed from {old_role} to {role}",
    )
    db.session.commit()
    flash("User role updated.", "success")
    if returned_cases and not _notify_reassigned_cases(returned_cases):
        flash(
            "The role was updated, but one or more case notification emails could "
            "not be sent. Check the email delivery settings.",
            "warning",
        )
    return redirect(url_for("admin.users"))


@admin_bp.route("/ratings")
@role_required("administrator")
def satisfaction_ratings():
    page_number = request.args.get("page", default=1, type=int) or 1
    page_number = min(max(page_number, 1), MAX_RATING_PAGE)
    query = CaseSatisfactionRating.query.options(
        joinedload(CaseSatisfactionRating.case).joinedload(SupportCase.student),
        joinedload(CaseSatisfactionRating.student),
        joinedload(CaseSatisfactionRating.staff),
    ).order_by(CaseSatisfactionRating.created_at.desc(), CaseSatisfactionRating.id.desc())
    pagination = query.paginate(
        page=page_number,
        per_page=RATING_PAGE_SIZE,
        error_out=False,
    )
    if pagination.pages and page_number > pagination.pages:
        return redirect(url_for("admin.satisfaction_ratings", page=pagination.pages))
    total_ratings = CaseSatisfactionRating.query.count()
    average_rating = db.session.query(func.avg(CaseSatisfactionRating.rating)).scalar()
    return render_template(
        "admin/ratings.html",
        ratings=pagination.items,
        pagination=pagination,
        total_ratings=total_ratings,
        average_rating=round(average_rating, 2) if average_rating is not None else None,
        page_urls={
            key: url_for("admin.satisfaction_ratings", page=value)
            for key, value in (
                ("previous", pagination.prev_num),
                ("next", pagination.next_num),
            )
            if (key == "previous" and pagination.has_prev)
            or (key == "next" and pagination.has_next)
        },
    )


@admin_bp.route("/audit")
@role_required("administrator")
def audit():
    page_number = request.args.get("page", default=1, type=int) or 1
    page_number = min(max(page_number, 1), MAX_AUDIT_PAGE)
    pagination = AuditLog.query.order_by(
        AuditLog.created_at.desc(), AuditLog.id.desc()
    ).paginate(page=page_number, per_page=AUDIT_PAGE_SIZE, error_out=False)
    if pagination.pages and page_number > pagination.pages:
        return redirect(url_for("admin.audit", page=pagination.pages))
    entries = pagination.items
    actor_ids = {entry.actor_id for entry in entries if entry.actor_id is not None}
    actors = {}
    if actor_ids:
        actors = {
            user.id: user for user in User.query.filter(User.id.in_(actor_ids)).all()
        }
    return render_template(
        "admin/audit.html",
        entries=entries,
        actors=actors,
        pagination=pagination,
        page_urls={
            key: url_for("admin.audit", page=value)
            for key, value in (
                ("previous", pagination.prev_num),
                ("next", pagination.next_num),
            )
            if (key == "previous" and pagination.has_prev)
            or (key == "next" and pagination.has_next)
        },
        audit_chain_valid=verify_audit_chain(),
    )
