from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_login import current_user
from sqlalchemy import or_

from app import db
from app.audit import record_audit, verify_audit_chain
from app.decorators import role_required
from app.models import (
    AuditLog,
    CaseAssignment,
    CaseHistory,
    SupportCase,
    User,
)

admin_bp = Blueprint("admin", __name__, url_prefix="/admin")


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
    return len(cases)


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
    if status and status not in ("active", "disabled"):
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
    if status:
        query = query.filter(User.is_active.is_(status == "active"))
    all_users = query.order_by(User.full_name).all()
    return render_template(
        "admin/users.html",
        users=all_users,
        filters={"q": search, "role": role, "status": status},
    )


@admin_bp.route("/users/new", methods=["GET", "POST"])
@role_required("administrator")
def new_user():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        first_name = request.form.get("first_name", "").strip()
        surname = request.form.get("surname", "").strip()
        phone_number = request.form.get("phone_number", "").strip() or None
        email = request.form.get("email", "").strip().lower()
        role = request.form.get("role", "")
        password = request.form.get("password", "")
        student_id = request.form.get("student_id", "").strip() or None
        course = request.form.get("course", "").strip() or None
        study_level = request.form.get("study_level", "").strip() or None

        if (
            len(username) < 3
            or not first_name
            or len(first_name) > 80
            or not surname
            or len(surname) > 100
            or len(password) < 12
            or (phone_number and len(phone_number) > 30)
            or (study_level and len(study_level) > 50)
        ):
            flash(
                "Enter valid name and profile details, a username of 3+ characters and password of 12+ characters.",
                "danger",
            )
        elif role not in ("student", "staff", "administrator"):
            flash("Invalid role.", "danger")
        elif User.query.filter(
            (User.username == username) | (User.email == email)
        ).first():
            flash("Username or email already exists.", "danger")
        else:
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
            db.session.flush()
            record_audit(current_user.id, "USER_CREATED", "User", user.id)
            db.session.commit()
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
    if user.is_active and user.role == "staff":
        _return_active_cases_to_queue(
            user.id,
            current_user.id,
            "Assigned staff account deactivated; active case returned to queue",
        )
    user.is_active = not user.is_active
    user.session_version += 1
    record_audit(
        current_user.id,
        "USER_STATUS_CHANGED",
        "User",
        user.id,
        f"Active: {user.is_active}",
    )
    db.session.commit()
    flash("User status updated.", "success")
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
    if user.id == current_user.id and role != user.role:
        flash("You cannot change your own role.", "danger")
        return redirect(url_for("admin.users"))

    old_role = user.role
    if old_role == "staff" and role != "staff":
        _return_active_cases_to_queue(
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
