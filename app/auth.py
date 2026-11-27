from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required, login_user, logout_user

from app import db
from app.audit import record_audit
from app.models import User


auth_bp = Blueprint("auth", __name__)


@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("cases.dashboard"))
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = User.query.filter_by(username=username, is_active=True).first()
        if user is None or not user.check_password(password):
            record_audit(None, "LOGIN_FAILED", "User", details=f"Username: {username}")
            db.session.commit()
            flash("Invalid username or password.", "danger")
        else:
            login_user(user, remember=False)
            record_audit(user.id, "LOGIN_SUCCESS", "User", user.id)
            db.session.commit()
            flash("Welcome to UniCare.", "success")
            return redirect(url_for("cases.dashboard"))
    return render_template("auth/login.html")


@auth_bp.route("/logout", methods=["POST"])
@login_required
def logout():
    record_audit(current_user.id, "LOGOUT", "User", current_user.id)
    db.session.commit()
    logout_user()
    flash("You have been logged out.", "info")
    return redirect(url_for("auth.login"))
