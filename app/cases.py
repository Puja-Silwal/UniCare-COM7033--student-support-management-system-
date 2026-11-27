from flask import Blueprint, abort, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from app import db
from app.audit import record_audit
from app.decorators import role_required
from app.models import SupportCase, User


cases_bp = Blueprint("cases", __name__)

CATEGORIES = ["Academic", "Financial", "Wellbeing", "Disability", "Accommodation", "Other"]
STATUSES = ["New", "In Progress", "Awaiting Student", "Closed"]


@cases_bp.route("/dashboard")
@login_required
def dashboard():
    if current_user.role == "student":
        cases = SupportCase.query.filter_by(student_id=current_user.id).order_by(SupportCase.last_updated.desc()).all()
    elif current_user.role == "staff":
        cases = SupportCase.query.filter(
            (SupportCase.assigned_to_id == current_user.id) | (SupportCase.assigned_to_id.is_(None))
        ).order_by(SupportCase.last_updated.desc()).all()
    else:
        cases = SupportCase.query.order_by(SupportCase.last_updated.desc()).all()
    return render_template("cases/dashboard.html", cases=cases)


@cases_bp.route("/cases/new", methods=["GET", "POST"])
@role_required("student")
def new_case():
    if request.method == "POST":
        category = request.form.get("category", "")
        description = request.form.get("description", "").strip()
        if category not in CATEGORIES or len(description) < 20 or len(description) > 5000:
            flash("Choose a valid category and enter 20 to 5,000 characters.", "danger")
        else:
            case = SupportCase(
                student_id=current_user.id,
                category=category,
                description=description,
                status="New",
            )
            db.session.add(case)
            db.session.flush()
            record_audit(current_user.id, "CASE_CREATED", "SupportCase", case.id)
            db.session.commit()
            flash("Your support request has been submitted.", "success")
            return redirect(url_for("cases.view_case", case_id=case.id))
    return render_template("cases/form.html", categories=CATEGORIES)


@cases_bp.route("/cases/<int:case_id>")
@login_required
def view_case(case_id):
    case = db.session.get(SupportCase, case_id)
    if not case:
        abort(404)
    if current_user.role == "student" and case.student_id != current_user.id:
        abort(403)
    if current_user.role == "staff" and case.assigned_to_id not in (None, current_user.id):
        abort(403)
    staff = User.query.filter_by(role="staff", is_active=True).order_by(User.full_name).all()
    return render_template("cases/detail.html", case=case, statuses=STATUSES, staff=staff)


@cases_bp.route("/cases/<int:case_id>/update", methods=["POST"])
@role_required("staff", "administrator")
def update_case(case_id):
    case = db.session.get(SupportCase, case_id)
    if not case:
        abort(404)
    if current_user.role == "staff" and case.assigned_to_id not in (None, current_user.id):
        abort(403)

    status = request.form.get("status", "")
    notes = request.form.get("internal_notes", "").strip()
    assigned_to_id = request.form.get("assigned_to_id", "").strip()

    if status not in STATUSES:
        flash("Invalid case status.", "danger")
        return redirect(url_for("cases.view_case", case_id=case_id))
    if len(notes) > 5000:
        flash("Internal notes must be 5,000 characters or fewer.", "danger")
        return redirect(url_for("cases.view_case", case_id=case_id))

    if assigned_to_id:
        assignee = db.session.get(User, int(assigned_to_id))
        if not assignee or assignee.role != "staff" or not assignee.is_active:
            flash("Invalid support staff member.", "danger")
            return redirect(url_for("cases.view_case", case_id=case_id))
        case.assigned_to_id = assignee.id
    elif current_user.role == "administrator":
        case.assigned_to_id = None

    case.status = status
    case.internal_notes = notes or None
    record_audit(current_user.id, "CASE_UPDATED", "SupportCase", case.id,
                 f"Status changed to {status}")
    db.session.commit()
    flash("Case updated successfully.", "success")
    return redirect(url_for("cases.view_case", case_id=case_id))


@cases_bp.route("/cases/<int:case_id>/archive", methods=["POST"])
@role_required("administrator")
def archive_case(case_id):
    case = db.session.get(SupportCase, case_id)
    if not case:
        abort(404)
    case.status = "Closed"
    record_audit(current_user.id, "CASE_ARCHIVED", "SupportCase", case.id)
    db.session.commit()
    flash("Case archived by closing it.", "success")
    return redirect(url_for("cases.dashboard"))
