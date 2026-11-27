from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_login import current_user
from sqlalchemy import or_

from app import db
from app.audit import record_audit
from app.decorators import role_required
from app.models import AuditLog, User


admin_bp = Blueprint("admin", __name__, url_prefix="/admin")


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
        query = query.filter(or_(
            User.full_name.ilike(pattern),
            User.username.ilike(pattern),
            User.email.ilike(pattern),
            User.student_id.ilike(pattern),
        ))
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
        full_name = request.form.get("full_name", "").strip()
        email = request.form.get("email", "").strip().lower()
        role = request.form.get("role", "")
        password = request.form.get("password", "")
        student_id = request.form.get("student_id", "").strip() or None
        course = request.form.get("course", "").strip() or None

        if len(username) < 3 or len(full_name) < 2 or len(password) < 12:
            flash("Use a username of 3+ characters and password of 12+ characters.", "danger")
        elif role not in ("student", "staff", "administrator"):
            flash("Invalid role.", "danger")
        elif User.query.filter((User.username == username) | (User.email == email)).first():
            flash("Username or email already exists.", "danger")
        else:
            user = User(username=username, full_name=full_name, email=email, role=role,
                        student_id=student_id, course=course)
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
    user.is_active = not user.is_active
    record_audit(current_user.id, "USER_STATUS_CHANGED", "User", user.id,
                 f"Active: {user.is_active}")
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
    user.role = role
    record_audit(current_user.id, "USER_ROLE_CHANGED", "User", user.id,
                 f"Role changed from {old_role} to {role}")
    db.session.commit()
    flash("User role updated.", "success")
    return redirect(url_for("admin.users"))


@admin_bp.route("/audit")
@role_required("administrator")
def audit():
    entries = AuditLog.query.order_by(AuditLog.created_at.desc()).limit(500).all()
    return render_template("admin/audit.html", entries=entries)
