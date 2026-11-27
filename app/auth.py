import re

from email_validator import EmailNotValidError, validate_email
from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required, login_user, logout_user
from sqlalchemy.exc import IntegrityError

from app import db
from app.audit import record_audit
from app.models import User


auth_bp = Blueprint("auth", __name__)
LOGIN_ROLES = {
    "student": "Student",
    "staff": "Staff",
    "administrator": "Admin",
}


@auth_bp.route("/register", methods=["GET", "POST"])
def register():
    if current_user.is_authenticated:
        return redirect(url_for("cases.dashboard"))

    if request.method == "POST":
        username = request.form.get("username", "").strip().lower()
        first_name = request.form.get("first_name", "").strip()
        surname = request.form.get("surname", "").strip()
        if not first_name and not surname:
            name_parts = request.form.get("full_name", "").split()
            first_name = name_parts[0] if name_parts else ""
            surname = " ".join(name_parts[1:])
        phone_number = request.form.get("phone_number", "").strip() or None
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        student_id = request.form.get("student_id", "").strip().upper()
        course = request.form.get("course", "").strip()
        study_level = request.form.get("study_level", "").strip() or None

        errors = []
        if not re.fullmatch(r"[a-z0-9_.-]{3,32}", username):
            errors.append("Username must be 3 to 32 characters and use letters, numbers, dots, underscores or hyphens.")
        if not first_name or len(first_name) > 80:
            errors.append("Enter your first name using no more than 80 characters.")
        if not surname or len(surname) > 100:
            errors.append("Enter your surname using no more than 100 characters.")
        if phone_number and len(phone_number) > 30:
            errors.append("Phone number must be 30 characters or fewer.")
        if not student_id or len(student_id) > 20:
            errors.append("Enter a student ID using no more than 20 characters.")
        if not course or len(course) > 150:
            errors.append("Enter your course using no more than 150 characters.")
        if study_level and len(study_level) > 50:
            errors.append("Study level must be 50 characters or fewer.")
        if len(password) < 12 or len(password) > 128:
            errors.append("Password must be between 12 and 128 characters.")
        try:
            email = validate_email(email, check_deliverability=False).normalized
        except EmailNotValidError:
            errors.append("Enter a valid email address.")

        if not errors and User.query.filter(
            (User.username == username)
            | (User.email == email)
            | (User.student_id == student_id)
        ).first():
            errors.append("That username, email address or student ID is already registered.")

        if errors:
            for error in errors:
                flash(error, "danger")
        else:
            user = User(
                username=username,
                first_name=first_name,
                surname=surname,
                phone_number=phone_number,
                email=email,
                role="student",
                student_id=student_id,
                course=course,
                study_level=study_level,
            )
            user.set_password(password)
            db.session.add(user)
            try:
                db.session.flush()
                record_audit(user.id, "STUDENT_REGISTERED", "User", user.id)
                db.session.commit()
            except IntegrityError:
                db.session.rollback()
                flash("That username, email address or student ID is already registered.", "danger")
            else:
                flash("Your student account is ready. Please sign in.", "success")
                return redirect(url_for("auth.login"))

    return render_template("auth/register.html")


@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("cases.dashboard"))
    selected_role = request.values.get("role", "").strip().lower()
    if selected_role not in LOGIN_ROLES:
        selected_role = ""
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = User.query.filter_by(username=username, is_active=True).first()
        if (
            user is None
            or not user.check_password(password)
            or (selected_role and user.role != selected_role)
        ):
            record_audit(None, "LOGIN_FAILED", "User", details=f"Username: {username}")
            db.session.commit()
            flash("Invalid username, password or account type.", "danger")
        else:
            login_user(user, remember=False)
            record_audit(user.id, "LOGIN_SUCCESS", "User", user.id)
            db.session.commit()
            flash("Welcome to UniCare.", "success")
            return redirect(url_for("cases.dashboard"))
    return render_template(
        "auth/login.html",
        selected_role=selected_role,
        role_label=LOGIN_ROLES.get(selected_role),
    )


@auth_bp.route("/logout", methods=["POST"])
@login_required
def logout():
    record_audit(current_user.id, "LOGOUT", "User", current_user.id)
    db.session.commit()
    logout_user()
    flash("You have been logged out.", "info")
    return redirect(url_for("auth.login"))
