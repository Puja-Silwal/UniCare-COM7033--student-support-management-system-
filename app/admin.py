import csv
import io
import re
import smtplib
from datetime import date, datetime, time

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
from sqlalchemy import func, or_
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from app import db
from app.audit import record_audit, verify_audit_chain
from app.auth import send_password_reset_link
from app.cases import ALL_STATUSES, CATEGORIES
from app.decorators import role_required
from app.models import (
    AuditLog,
    CaseAssignment,
    CaseHistory,
    DepartmentCategory,
    SupportDepartment,
    SupportCase,
    User,
)
from app.mailer import email_delivery_configured
from app.notifications import active_administrators, send_case_notification

admin_bp = Blueprint("admin", __name__, url_prefix="/admin")


def _report_cases():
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
    cases = query.order_by(
        SupportCase.submission_date.desc(), SupportCase.id.desc()
    ).all()

    closed_ids = [case.id for case in cases if case.status == "Closed"]
    closure_dates = {}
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

    report_cases = []
    durations = []
    category_counts = {}
    status_counts = {}
    staff_load = {}
    for case in cases:
        category_counts[case.category] = category_counts.get(case.category, 0) + 1
        status_counts[case.status] = status_counts.get(case.status, 0) + 1
        resolved_at = closure_dates.get(case.id)
        resolution_hours = None
        if resolved_at:
            elapsed = (resolved_at - case.submission_date).total_seconds() / 3600
            if elapsed >= 0:
                resolution_hours = round(elapsed, 1)
                durations.append(resolution_hours)
            else:
                resolved_at = None
        report_cases.append(
            {
                "case": case,
                "resolved_at": resolved_at,
                "resolution_hours": resolution_hours,
            }
        )
        if (
            case.assigned_to_id
            and case.status not in ("Closed", "Withdrawn")
        ):
            staff = case.assigned_to
            if staff:
                entry = staff_load.setdefault(
                    staff.id, {"name": staff.full_name, "count": 0}
                )
                entry["count"] += 1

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
        "total_cases": len(cases),
        "closed_cases": status_counts.get("Closed", 0),
        "average_resolution_hours": (
            round(sum(durations) / len(durations), 1) if durations else None
        ),
        "resolution_count": len(durations),
        "category_rows": category_rows,
        "status_rows": status_rows,
        "staff_workload": sorted(
            staff_load.values(), key=lambda entry: (-entry["count"], entry["name"])
        ),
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
    report = _report_cases()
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
    all_users = query.order_by(User.full_name).all()
    return render_template(
        "admin/users.html",
        users=all_users,
        filters={"q": search, "role": role, "status": status},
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

        if role != "student":
            student_id = None
            course = None
            study_level = None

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
    if not user.is_approved and role != "staff":
        flash("Approve this staff application before changing its role.", "danger")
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


@admin_bp.route("/audit")
@role_required("administrator")
def audit():
    entries = AuditLog.query.order_by(AuditLog.created_at.desc()).limit(500).all()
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
        audit_chain_valid=verify_audit_chain(),
    )
