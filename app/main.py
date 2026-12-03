from flask import Blueprint, redirect, render_template, url_for
from flask_login import current_user

main_bp = Blueprint("main", __name__)


@main_bp.route("/")
def index():
    if current_user.is_authenticated:
        if current_user.role == "administrator":
            return redirect(url_for("admin.overview"))
        return redirect(url_for("cases.dashboard"))
    return render_template("main/index.html")
