import hmac
import json
import re
import secrets
from datetime import datetime, timedelta, timezone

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
    session,
    url_for,
)
from flask_login import current_user, login_required, login_user, logout_user
from sqlalchemy import delete, update
from sqlalchemy.exc import IntegrityError
from werkzeug.security import check_password_hash, generate_password_hash
import pyotp

from app import db, limiter
from app.audit import record_audit
from app.models import MFARecoveryCode, SupportCase, User

auth_bp = Blueprint("auth", __name__)
LOGIN_ROLES = {
    "student": "Student",
    "staff": "Staff",
    "administrator": "Admin",
}
MAX_FAILED_LOGINS = 5
ACCOUNT_LOCKOUT = timedelta(minutes=15)
MFA_RECOVERY_CODE_COUNT = 10


@auth_bp.before_app_request
def require_mfa_enrollment():
    if (
        not current_app.config.get("MFA_REQUIRED")
        or not current_user.is_authenticated
        or current_user.mfa_enabled
    ):
        return None
    allowed_endpoints = {
        "auth.account",
        "auth.setup_mfa",
        "auth.confirm_mfa",
        "auth.logout",
        "static",
    }
    if request.endpoint not in allowed_endpoints:
        flash("Set up multi-factor authentication to continue.", "warning")
        return redirect(url_for("auth.account"))
    return None


def _matching_totp_counter(user, code):
    if not user.mfa_secret or not re.fullmatch(r"\d{6}", code or ""):
        return None
    totp = pyotp.TOTP(user.mfa_secret)
    current_counter = totp.timecode(datetime.now(timezone.utc))
    for counter in (current_counter - 1, current_counter, current_counter + 1):
        if counter <= user.mfa_last_counter:
            continue
        if hmac.compare_digest(totp.generate_otp(counter), code):
            return counter
    return None


def _consume_recovery_code(user, submitted_code):
    if not submitted_code or len(submitted_code) > 64:
        return False
    for recovery_code in MFARecoveryCode.query.filter_by(user_id=user.id).all():
        if check_password_hash(recovery_code.code_hash, submitted_code):
            result = db.session.execute(
                delete(MFARecoveryCode).where(
                    MFARecoveryCode.id == recovery_code.id,
                    MFARecoveryCode.code_hash == recovery_code.code_hash,
                )
            )
            return result.rowcount == 1
    return False


def _consume_totp_code(user, code):
    counter = _matching_totp_counter(user, code)
    if counter is None:
        return None
    result = db.session.execute(
        update(User)
        .where(
            User.id == user.id,
            User.mfa_enabled.is_(True),
            User.mfa_last_counter < counter,
        )
        .values(mfa_last_counter=counter)
        .execution_options(synchronize_session=False)
    )
    if result.rowcount != 1:
        return None
    user.mfa_last_counter = counter
    return counter


def _replace_recovery_codes(user):
    MFARecoveryCode.query.filter_by(user_id=user.id).delete()
    codes = [secrets.token_hex(8).upper() for _ in range(MFA_RECOVERY_CODE_COUNT)]
    db.session.add_all(
        MFARecoveryCode(
            user_id=user.id,
            code_hash=generate_password_hash(code, method="scrypt"),
        )
        for code in codes
    )
    return codes


@auth_bp.route("/register", methods=["GET", "POST"])
@limiter.limit("3 per hour", methods=["POST"])
def register():
    if current_user.is_authenticated:
        return redirect(url_for("cases.dashboard"))

    if request.method == "POST":
        username = request.form.get("username", "").strip().lower()
        first_name = request.form.get("first_name", "").strip()
        surname = request.form.get("surname", "").strip()
        phone_number = request.form.get("phone_number", "").strip() or None
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        student_id = request.form.get("student_id", "").strip().upper()
        course = request.form.get("course", "").strip()
        study_level = request.form.get("study_level", "").strip() or None

        errors = []
        if not re.fullmatch(r"[a-z0-9_.-]{3,32}", username):
            errors.append(
                "Username must be 3 to 32 characters and use letters, numbers, dots, underscores or hyphens."
            )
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

        if (
            not errors
            and User.query.filter(
                (User.username == username)
                | (User.email == email)
                | (User.student_id == student_id)
            ).first()
        ):
            errors.append(
                "That username, email address or student ID is already registered."
            )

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
                flash(
                    "That username, email address or student ID is already registered.",
                    "danger",
                )
            else:
                flash("Your student account is ready. Please sign in.", "success")
                return redirect(url_for("auth.login"))

    return render_template("auth/register.html")


@auth_bp.route("/login", methods=["GET", "POST"])
@limiter.limit("5 per minute", methods=["POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("cases.dashboard"))
    selected_role = request.values.get("role", "").strip().lower()
    if selected_role not in LOGIN_ROLES:
        selected_role = ""
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        mfa_code = request.form.get("mfa_code", "").strip()
        user = User.query.filter_by(username=username, is_active=True).first()
        now = datetime.now(timezone.utc)
        locked = bool(
            user
            and user.locked_until
            and user.locked_until.replace(tzinfo=timezone.utc) > now
        )
        if user and user.locked_until and not locked:
            user.locked_until = None
            user.failed_login_attempts = 0

        valid_credentials = bool(
            not locked
            and user
            and user.check_password(password)
            and (not selected_role or user.role == selected_role)
        )
        recovery_used = False
        if valid_credentials and user.mfa_enabled:
            if _consume_totp_code(user, mfa_code) is None:
                recovery_used = _consume_recovery_code(user, mfa_code)
                if not recovery_used:
                    valid_credentials = False

        if locked or not valid_credentials:
            if user and not locked:
                user.failed_login_attempts += 1
                if user.failed_login_attempts >= MAX_FAILED_LOGINS:
                    user.locked_until = now + ACCOUNT_LOCKOUT
            record_audit(None, "LOGIN_FAILED", "User", details=f"Username: {username}")
            db.session.commit()
            flash(
                "Invalid username, password or account type.",
                "danger",
            )
        else:
            user.failed_login_attempts = 0
            user.locked_until = None
            session.clear()
            login_user(user, remember=False)
            session.permanent = True
            session["_session_version"] = user.session_version
            record_audit(user.id, "LOGIN_SUCCESS", "User", user.id)
            if recovery_used:
                record_audit(
                    user.id,
                    "MFA_RECOVERY_CODE_USED",
                    "User",
                    user.id,
                )
            db.session.commit()
            flash("Welcome to UniCare.", "success")
            if current_app.config.get("MFA_REQUIRED") and not user.mfa_enabled:
                return redirect(url_for("auth.account"))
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
    session.pop("_session_version", None)
    flash("You have been logged out.", "info")
    return redirect(url_for("auth.login"))


@auth_bp.route("/account")
@login_required
def account():
    return render_template(
        "auth/account.html",
        mfa_required=current_app.config.get("MFA_REQUIRED", False),
        mfa_setup_uri=(
            pyotp.TOTP(current_user.mfa_secret).provisioning_uri(
                name=current_user.email,
                issuer_name="UniCare",
            )
            if current_user.mfa_secret and not current_user.mfa_enabled
            else None
        ),
    )


@auth_bp.route("/account/mfa/setup", methods=["POST"])
@login_required
@limiter.limit("5 per minute", methods=["POST"])
def setup_mfa():
    if current_user.mfa_enabled:
        flash("Multi-factor authentication is already enabled.", "info")
        return redirect(url_for("auth.account"))
    if not current_user.check_password(request.form.get("current_password", "")):
        flash("Current password is incorrect.", "danger")
        return redirect(url_for("auth.account"))

    current_user.mfa_secret = pyotp.random_base32()
    current_user.mfa_last_counter = -1
    record_audit(current_user.id, "MFA_SETUP_STARTED", "User", current_user.id)
    db.session.commit()
    flash(
        "Add the displayed UniCare key to your authenticator app, then verify a code.",
        "info",
    )
    return redirect(url_for("auth.account"))


@auth_bp.route("/account/mfa/confirm", methods=["POST"])
@login_required
@limiter.limit("5 per minute", methods=["POST"])
def confirm_mfa():
    if current_user.mfa_enabled or not current_user.mfa_secret:
        abort(400)
    counter = _matching_totp_counter(
        current_user,
        request.form.get("mfa_code", "").strip(),
    )
    if counter is None:
        record_audit(
            current_user.id,
            "MFA_SETUP_FAILED",
            "User",
            current_user.id,
        )
        db.session.commit()
        flash("That authenticator code is invalid or expired.", "danger")
        return redirect(url_for("auth.account"))

    result = db.session.execute(
        update(User)
        .where(
            User.id == current_user.id,
            User.mfa_enabled.is_(False),
            User.mfa_last_counter < counter,
        )
        .values(mfa_enabled=True, mfa_last_counter=counter)
        .execution_options(synchronize_session=False)
    )
    if result.rowcount != 1:
        db.session.rollback()
        abort(409)
    db.session.refresh(current_user)
    recovery_codes = _replace_recovery_codes(current_user)
    record_audit(current_user.id, "MFA_ENABLED", "User", current_user.id)
    db.session.commit()
    return render_template(
        "auth/account.html",
        mfa_required=current_app.config.get("MFA_REQUIRED", False),
        mfa_setup_uri=None,
        recovery_codes=recovery_codes,
    )


@auth_bp.route("/account/mfa/recovery-codes", methods=["POST"])
@login_required
@limiter.limit("3 per minute", methods=["POST"])
def regenerate_mfa_recovery_codes():
    if not current_user.mfa_enabled:
        abort(400)
    if not current_user.check_password(request.form.get("current_password", "")):
        flash("Current password is incorrect.", "danger")
        return redirect(url_for("auth.account"))
    counter = _consume_totp_code(
        current_user,
        request.form.get("mfa_code", "").strip(),
    )
    if counter is None:
        flash("Enter a current authenticator code to replace recovery codes.", "danger")
        return redirect(url_for("auth.account"))

    recovery_codes = _replace_recovery_codes(current_user)
    record_audit(
        current_user.id,
        "MFA_RECOVERY_CODES_REGENERATED",
        "User",
        current_user.id,
    )
    db.session.commit()
    return render_template(
        "auth/account.html",
        mfa_required=current_app.config.get("MFA_REQUIRED", False),
        mfa_setup_uri=None,
        recovery_codes=recovery_codes,
    )


@auth_bp.route("/account/mfa/disable", methods=["POST"])
@login_required
@limiter.limit("3 per minute", methods=["POST"])
def disable_mfa():
    if current_app.config.get("MFA_REQUIRED"):
        abort(403)
    if not current_user.mfa_enabled:
        abort(400)
    if not current_user.check_password(request.form.get("current_password", "")):
        flash("Current password is incorrect.", "danger")
        return redirect(url_for("auth.account"))
    counter = _consume_totp_code(
        current_user,
        request.form.get("mfa_code", "").strip(),
    )
    if counter is None:
        flash("Enter a current authenticator code to disable MFA.", "danger")
        return redirect(url_for("auth.account"))

    user_id = current_user.id
    current_user.mfa_secret = None
    current_user.mfa_enabled = False
    current_user.session_version += 1
    MFARecoveryCode.query.filter_by(user_id=user_id).delete()
    record_audit(user_id, "MFA_DISABLED", "User", user_id)
    db.session.commit()
    logout_user()
    session.pop("_session_version", None)
    flash("Multi-factor authentication was disabled. Please sign in again.", "info")
    return redirect(url_for("auth.login"))


@auth_bp.route("/account/password", methods=["POST"])
@login_required
@limiter.limit("5 per minute", methods=["POST"])
def change_password():
    current_password = request.form.get("current_password", "")
    new_password = request.form.get("new_password", "")
    confirmation = request.form.get("confirm_password", "")
    if not current_user.check_password(current_password):
        flash("Current password is incorrect.", "danger")
        return redirect(url_for("auth.account"))
    if len(new_password) < 12 or len(new_password) > 128:
        flash("New password must be between 12 and 128 characters.", "danger")
        return redirect(url_for("auth.account"))
    if new_password != confirmation:
        flash("New password and confirmation do not match.", "danger")
        return redirect(url_for("auth.account"))

    user_id = current_user.id
    current_user.set_password(new_password)
    current_user.session_version += 1
    record_audit(user_id, "PASSWORD_CHANGED", "User", user_id)
    db.session.commit()
    logout_user()
    session.pop("_session_version", None)
    flash("Password changed. Please sign in again.", "success")
    return redirect(url_for("auth.login"))


@auth_bp.route("/account/export")
@login_required
def export_account_data():
    user = current_user
    data = {
        "profile": {
            "username": user.username,
            "first_name": user.first_name,
            "surname": user.surname,
            "email": user.email,
            "phone_number": user.phone_number,
            "role": user.role,
            "student_id": user.student_id,
            "course": user.course,
            "study_level": user.study_level,
        },
        "support_cases": [],
    }

    if user.role == "student":
        cases = SupportCase.query.filter_by(student_id=user.id).order_by(
            SupportCase.submission_date
        ).all()
        for case in cases:
            history = []
            for entry in case.history:
                if entry.update_description == "Request submitted":
                    description = "Request submitted"
                elif entry.update_description == "Request details updated":
                    description = "Request details updated"
                elif entry.new_status == "Withdrawn":
                    description = "Request withdrawn"
                elif entry.update_description == "Case claimed by support staff":
                    description = "Request accepted by support staff"
                elif entry.new_status and entry.previous_status != entry.new_status:
                    description = f"Status changed to {entry.new_status}"
                else:
                    description = "Support team updated your request"
                history.append(
                    {
                        "at": entry.updated_at.isoformat(),
                        "actor": (
                            "You"
                            if entry.updated_by_id == user.id
                            else "Support team"
                        ),
                        "description": description,
                    }
                )
            data["support_cases"].append(
                {
                    "id": case.id,
                    "category": case.category,
                    "description": case.description,
                    "status": case.status,
                    "priority": case.priority,
                    "consent_to_share": case.consent_to_share,
                    "submitted_at": case.submission_date.isoformat(),
                    "last_updated": case.last_updated.isoformat(),
                    "messages": [
                        {
                            "at": message.created_at.isoformat(),
                            "from": (
                                "You"
                                if message.author_id == user.id
                                else "Support team"
                            ),
                            "message": message.message,
                        }
                        for message in case.messages
                    ],
                    "history": history,
                }
            )

    record_audit(user.id, "ACCOUNT_DATA_EXPORTED", "User", user.id)
    db.session.commit()
    response = Response(
        json.dumps(data, ensure_ascii=False, indent=2),
        mimetype="application/json",
    )
    response.headers["Content-Disposition"] = (
        f'attachment; filename="unicare-account-export-{user.id}.json"'
    )
    return response
