from datetime import date, datetime, time

from flask import Blueprint, abort, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required
from sqlalchemy import and_, or_

from app import db
from app.audit import record_audit
from app.decorators import role_required
from app.notifications import active_administrators, send_case_notification
from app.models import (
    CaseAssignment,
    CaseHistory,
    CaseMessage,
    CaseNote,
    SupportCase,
    User,
)

cases_bp = Blueprint("cases", __name__)

CATEGORIES = [
    "Academic",
    "Financial",
    "Wellbeing",
    "Disability",
    "Accommodation",
    "Other",
]
STATUSES = ["New", "In Progress", "Awaiting Student", "Closed"]
ALL_STATUSES = STATUSES + ["Withdrawn"]
PRIORITIES = ["Low", "Normal", "High"]


def record_case_history(case_id, actor_id, previous_status, new_status, description):
    db.session.add(
        CaseHistory(
            case_id=case_id,
            updated_by_id=actor_id,
            previous_status=previous_status,
            new_status=new_status,
            update_description=description,
        )
    )


def _staff_department_categories(user):
    if user.department_id is None:
        return None
    department = user.department
    if department is None or not department.is_active:
        return set()
    return {item.category for item in department.categories}


def _notify_case_parties(event, case, recipients):
    if not send_case_notification(event, case.id, recipients):
        flash(
            "The case update was saved, but one or more notification emails could "
            "not be sent. Check the email delivery settings.",
            "warning",
        )


@cases_bp.route("/dashboard")
@login_required
def dashboard():
    if current_user.role == "student":
        query = SupportCase.query.filter_by(student_id=current_user.id)
    elif current_user.role == "staff":
        staff_access = SupportCase.assigned_to_id == current_user.id
        department_categories = _staff_department_categories(current_user)
        if department_categories is not None:
            staff_access = or_(
                staff_access,
                and_(
                    SupportCase.assigned_to_id.is_(None),
                    SupportCase.category.in_(sorted(department_categories)),
                ),
            )
        else:
            staff_access = or_(
                staff_access, SupportCase.assigned_to_id.is_(None)
            )
        query = SupportCase.query.filter(
            SupportCase.status != "Withdrawn",
            staff_access,
        )
    else:
        query = SupportCase.query

    dashboard_stats = {
        "total": query.count(),
        "new": query.filter(SupportCase.status == "New").count(),
        "active": query.filter(
            SupportCase.status.in_(("In Progress", "Awaiting Student"))
        ).count(),
        "closed": query.filter(SupportCase.status == "Closed").count(),
    }

    search = request.args.get("q", "").strip()
    category = request.args.get("category", "")
    status = request.args.get("status", "")
    priority = request.args.get("priority", "")
    start_date = request.args.get("from_date", "")
    end_date = request.args.get("to_date", "")
    if len(search) > 100:
        abort(400)
    if category and category not in CATEGORIES:
        abort(400)
    if status and status not in ALL_STATUSES:
        abort(400)
    if priority and priority not in PRIORITIES:
        abort(400)
    try:
        parsed_start = date.fromisoformat(start_date) if start_date else None
        parsed_end = date.fromisoformat(end_date) if end_date else None
    except ValueError:
        abort(400)
    if parsed_start and parsed_end and parsed_start > parsed_end:
        abort(400)

    if search:
        search_pattern = f"%{search}%"
        search_conditions = [SupportCase.category.ilike(search_pattern)]
        if search.isdecimal():
            search_conditions.append(SupportCase.id == int(search))
        if current_user.role != "student":
            search_conditions.append(
                SupportCase.student.has(
                    or_(
                        User.full_name.ilike(search_pattern),
                        User.email.ilike(search_pattern),
                        User.username.ilike(search_pattern),
                    )
                )
            )
        query = query.filter(or_(*search_conditions))
    if category:
        query = query.filter(SupportCase.category == category)
    if status:
        query = query.filter(SupportCase.status == status)
    if priority:
        query = query.filter(SupportCase.priority == priority)
    if parsed_start:
        query = query.filter(
            SupportCase.submission_date >= datetime.combine(parsed_start, time.min)
        )
    if parsed_end:
        query = query.filter(
            SupportCase.submission_date <= datetime.combine(parsed_end, time.max)
        )

    cases = query.order_by(SupportCase.last_updated.desc()).all()
    return render_template(
        "cases/dashboard.html",
        cases=cases,
        categories=CATEGORIES,
        statuses=ALL_STATUSES,
        priorities=PRIORITIES,
        dashboard_stats=dashboard_stats,
        filters={
            "q": search,
            "category": category,
            "status": status,
            "priority": priority,
            "from_date": start_date,
            "to_date": end_date,
        },
    )


@cases_bp.route("/cases/new", methods=["GET", "POST"])
@role_required("student")
def new_case():
    form_category = ""
    form_description = ""
    if request.method == "GET":
        form_category = request.args.get("category", "")
        if not form_category:
            return render_template("cases/categories.html", categories=CATEGORIES)
        if form_category not in CATEGORIES:
            abort(400)
    if request.method == "POST":
        category = request.form.get("category", "")
        description = request.form.get("description", "").strip()
        form_category = category
        form_description = description
        if (
            category not in CATEGORIES
            or len(description) < 20
            or len(description) > 5000
        ):
            flash("Choose a valid category and enter 20 to 5,000 characters.", "danger")
        else:
            case = SupportCase(
                student_id=current_user.id,
                category=category,
                description=description,
                status="New",
                consent_to_share=request.form.get("consent_to_share") == "yes",
            )
            db.session.add(case)
            db.session.flush()
            record_audit(current_user.id, "CASE_CREATED", "SupportCase", case.id)
            record_case_history(
                case.id, current_user.id, None, case.status, "Request submitted"
            )
            db.session.commit()
            flash("Your support request has been submitted.", "success")
            _notify_case_parties(
                "new_case",
                case,
                [current_user, *active_administrators()],
            )
            return redirect(url_for("cases.view_case", case_id=case.id))
    return render_template(
        "cases/form.html",
        categories=CATEGORIES,
        form_category=form_category,
        form_description=form_description,
    )


@cases_bp.route("/cases/<int:case_id>/edit", methods=["GET", "POST"])
@role_required("student")
def edit_case(case_id):
    case = db.session.get(SupportCase, case_id)
    if not case:
        abort(404)
    if case.student_id != current_user.id:
        abort(403)
    if case.status != "New" or case.assigned_to_id is not None:
        flash("Only new, unassigned requests can be edited.", "warning")
        return redirect(url_for("cases.view_case", case_id=case.id))

    form_category = case.category
    form_description = case.description
    if request.method == "POST":
        category = request.form.get("category", "")
        description = request.form.get("description", "").strip()
        form_category = category
        form_description = description
        if (
            category not in CATEGORIES
            or len(description) < 20
            or len(description) > 5000
        ):
            flash("Choose a valid category and enter 20 to 5,000 characters.", "danger")
        else:
            result = db.session.execute(
                db.update(SupportCase)
                .where(
                    SupportCase.id == case.id,
                    SupportCase.student_id == current_user.id,
                    SupportCase.status == "New",
                    SupportCase.assigned_to_id.is_(None),
                )
                .values(category=category, description=description)
            )
            if result.rowcount != 1:
                db.session.rollback()
                flash("This request can no longer be edited.", "warning")
                return redirect(url_for("cases.view_case", case_id=case.id))
            record_audit(current_user.id, "CASE_EDITED", "SupportCase", case.id)
            record_case_history(
                case.id, current_user.id, "New", "New", "Request details updated"
            )
            db.session.commit()
            flash("Your support request was updated.", "success")
            return redirect(url_for("cases.view_case", case_id=case.id))
    return render_template(
        "cases/form.html",
        categories=CATEGORIES,
        case=case,
        form_category=form_category,
        form_description=form_description,
    )


@cases_bp.route("/cases/<int:case_id>/withdraw", methods=["POST"])
@role_required("student")
def withdraw_case(case_id):
    case = db.session.get(SupportCase, case_id)
    if not case:
        abort(404)
    if case.student_id != current_user.id:
        abort(403)
    if case.status != "New" or case.assigned_to_id is not None:
        flash("Only new, unassigned requests can be withdrawn.", "warning")
        return redirect(url_for("cases.view_case", case_id=case.id))

    result = db.session.execute(
        db.update(SupportCase)
        .where(
            SupportCase.id == case.id,
            SupportCase.student_id == current_user.id,
            SupportCase.status == "New",
            SupportCase.assigned_to_id.is_(None),
        )
        .values(status="Withdrawn")
    )
    if result.rowcount != 1:
        db.session.rollback()
        flash("This request can no longer be withdrawn.", "warning")
        return redirect(url_for("cases.view_case", case_id=case.id))
    record_audit(current_user.id, "CASE_WITHDRAWN", "SupportCase", case.id)
    record_case_history(
        case.id, current_user.id, "New", "Withdrawn", "Request withdrawn"
    )
    db.session.commit()
    flash("Your support request was withdrawn.", "success")
    return redirect(url_for("cases.view_case", case_id=case.id))


@cases_bp.route("/cases/<int:case_id>")
@login_required
def view_case(case_id):
    case = db.session.get(SupportCase, case_id)
    if not case:
        abort(404)
    if current_user.role == "student" and case.student_id != current_user.id:
        abort(403)
    if current_user.role == "staff" and case.assigned_to_id not in (
        None,
        current_user.id,
    ):
        abort(403)
    if current_user.role == "staff" and case.assigned_to_id is None:
        department_categories = _staff_department_categories(current_user)
        if (
            department_categories is not None
            and case.category not in department_categories
        ):
            abort(403)
    if current_user.role == "staff" and case.status == "Withdrawn":
        abort(403)
    record_audit(
        current_user.id,
        "CASE_VIEWED",
        "SupportCase",
        case.id,
        f"Role: {current_user.role}",
    )
    db.session.commit()
    staff = (
        User.query.filter_by(role="staff", is_active=True)
        .order_by(User.full_name)
        .all()
    )
    history = (
        CaseHistory.query.filter_by(
            case_id=case.id,
        )
        .order_by(CaseHistory.updated_at, CaseHistory.id)
        .all()
    )
    case_notes = []
    assignments = []
    if current_user.role in ("staff", "administrator"):
        case_notes = (
            CaseNote.query.filter_by(case_id=case.id)
            .order_by(CaseNote.created_at, CaseNote.id)
            .all()
        )
        assignments = (
            CaseAssignment.query.filter_by(case_id=case.id)
            .order_by(CaseAssignment.assigned_at, CaseAssignment.id)
            .all()
        )
    messages = (
        CaseMessage.query.filter_by(case_id=case.id)
        .order_by(CaseMessage.created_at, CaseMessage.id)
        .all()
    )
    can_message = case.status not in ("Closed", "Withdrawn") and (
        current_user.role == "administrator"
        or (
            current_user.role == "student"
            and case.student_id == current_user.id
        )
        or (
            current_user.role == "staff"
            and case.assigned_to_id == current_user.id
        )
    )
    return render_template(
        "cases/detail.html",
        case=case,
        statuses=ALL_STATUSES if current_user.role == "administrator" else STATUSES,
        staff=staff,
        history=history,
        case_notes=case_notes,
        assignments=assignments,
        messages=messages,
        can_message=can_message,
    )


@cases_bp.route("/cases/<int:case_id>/claim", methods=["POST"])
@role_required("staff")
def claim_case(case_id):
    case = db.session.get(SupportCase, case_id)
    if not case:
        abort(404)
    if case.status == "Withdrawn":
        abort(403)
    if case.assigned_to_id == current_user.id:
        flash("This case is already assigned to you.", "info")
        return redirect(url_for("cases.view_case", case_id=case_id))
    if case.assigned_to_id is not None:
        abort(403)
    department_categories = _staff_department_categories(current_user)
    if (
        department_categories is not None
        and case.category not in department_categories
    ):
        abort(403)

    result = db.session.execute(
        db.update(SupportCase)
        .where(
            SupportCase.id == case_id,
            SupportCase.assigned_to_id.is_(None),
            SupportCase.status != "Withdrawn",
        )
        .values(assigned_to_id=current_user.id)
    )
    if result.rowcount != 1:
        db.session.rollback()
        abort(409)

    record_audit(current_user.id, "CASE_CLAIMED", "SupportCase", case_id)
    db.session.add(
        CaseAssignment(
            case_id=case_id,
            staff_id=current_user.id,
            assigned_by_id=current_user.id,
            action="assigned",
        )
    )
    record_case_history(
        case_id,
        current_user.id,
        case.status,
        case.status,
        "Case claimed by support staff",
    )
    db.session.commit()
    flash("Case assigned to you.", "success")
    _notify_case_parties(
        "assignment",
        case,
        [case.student, current_user],
    )
    return redirect(url_for("cases.view_case", case_id=case_id))


@cases_bp.route("/cases/<int:case_id>/return-to-queue", methods=["POST"])
@role_required("staff")
def return_case_to_queue(case_id):
    case = db.session.get(SupportCase, case_id)
    if not case:
        abort(404)
    if case.assigned_to_id != current_user.id:
        abort(403)
    if case.status in ("Closed", "Withdrawn") or case.admin_review_requested:
        flash("This case cannot be returned to the queue in its current state.", "warning")
        return redirect(url_for("cases.view_case", case_id=case.id))

    previous_status = case.status
    case.assigned_to_id = None
    db.session.add(
        CaseAssignment(
            case_id=case.id,
            staff_id=current_user.id,
            assigned_by_id=current_user.id,
            action="unassigned",
        )
    )
    record_case_history(
        case.id,
        current_user.id,
        previous_status,
        previous_status,
        "Case returned to the support team queue",
    )
    record_audit(
        current_user.id,
        "CASE_RETURNED_TO_QUEUE",
        "SupportCase",
        case.id,
    )
    db.session.commit()
    flash("Case returned to the support team queue.", "success")
    _notify_case_parties(
        "assignment",
        case,
        [case.student, *active_administrators()],
    )
    return redirect(url_for("cases.dashboard"))


@cases_bp.route("/cases/<int:case_id>/escalate", methods=["POST"])
@role_required("staff")
def escalate_case(case_id):
    case = db.session.get(SupportCase, case_id)
    if not case:
        abort(404)
    if case.assigned_to_id != current_user.id:
        abort(403)
    if case.status in ("Closed", "Withdrawn"):
        abort(403)
    if case.admin_review_requested:
        flash("This case is already awaiting administrator review.", "info")
        return redirect(url_for("cases.view_case", case_id=case.id))

    reason = request.form.get("reason", "").strip()
    if len(reason) < 10 or len(reason) > 1000:
        flash("Explain the review request using 10 to 1,000 characters.", "danger")
        return redirect(url_for("cases.view_case", case_id=case.id))

    case.admin_review_requested = True
    case.admin_review_reason = reason
    record_case_history(
        case.id,
        current_user.id,
        case.status,
        case.status,
        "Administrator review requested by support staff",
    )
    record_audit(
        current_user.id,
        "CASE_ESCALATED_TO_ADMIN",
        "SupportCase",
        case.id,
        "Administrator review requested",
    )
    db.session.commit()
    flash("Administrator review requested.", "success")
    _notify_case_parties(
        "admin_review_requested",
        case,
        active_administrators(),
    )
    return redirect(url_for("cases.view_case", case_id=case.id))


@cases_bp.route("/cases/<int:case_id>/admin-review/resolve", methods=["POST"])
@role_required("administrator")
def resolve_admin_review(case_id):
    case = db.session.get(SupportCase, case_id)
    if not case:
        abort(404)
    if not case.admin_review_requested:
        flash("This case is not awaiting administrator review.", "warning")
        return redirect(url_for("cases.view_case", case_id=case.id))

    previous_status = case.status
    case.admin_review_requested = False
    record_case_history(
        case.id,
        current_user.id,
        previous_status,
        previous_status,
        "Administrator review completed",
    )
    record_audit(
        current_user.id,
        "CASE_ADMIN_REVIEW_COMPLETED",
        "SupportCase",
        case.id,
    )
    db.session.commit()
    flash("Administrator review marked as complete.", "success")
    if case.assigned_to:
        _notify_case_parties(
            "admin_review_resolved",
            case,
            [case.assigned_to],
        )
    return redirect(url_for("cases.view_case", case_id=case.id))


@cases_bp.route("/cases/<int:case_id>/messages", methods=["POST"])
@login_required
def send_message(case_id):
    case = db.session.get(SupportCase, case_id)
    if not case:
        abort(404)
    allowed = (
        case.status not in ("Closed", "Withdrawn")
        and (
            current_user.role == "administrator"
            or (
                current_user.role == "student"
                and case.student_id == current_user.id
            )
            or (
                current_user.role == "staff"
                and case.assigned_to_id == current_user.id
            )
        )
    )
    if not allowed:
        abort(403)
    message = request.form.get("message", "").strip()
    if not message or len(message) > 5000:
        flash("Messages must contain 1 to 5,000 characters.", "danger")
        return redirect(url_for("cases.view_case", case_id=case.id))
    db.session.add(
        CaseMessage(
            case_id=case.id,
            author_id=current_user.id,
            message=message,
        )
    )
    record_audit(
        current_user.id,
        "CASE_MESSAGE_SENT",
        "SupportCase",
        case.id,
        f"Role: {current_user.role}",
    )
    db.session.commit()
    flash("Your message has been sent.", "success")
    if current_user.role == "student":
        recipients = (
            [case.assigned_to]
            if case.assigned_to
            else active_administrators()
        )
    else:
        recipients = [case.student]
        if current_user.role == "administrator" and case.assigned_to:
            recipients.append(case.assigned_to)
    _notify_case_parties("message", case, recipients)
    return redirect(url_for("cases.view_case", case_id=case.id))


@cases_bp.route("/cases/<int:case_id>/consent", methods=["POST"])
@role_required("student")
def update_sharing_consent(case_id):
    case = db.session.get(SupportCase, case_id)
    if not case:
        abort(404)
    if case.student_id != current_user.id:
        abort(403)
    consent = request.form.get("consent_to_share") == "yes"
    if consent != case.consent_to_share:
        case.consent_to_share = consent
        record_audit(
            current_user.id,
            "CASE_SHARING_CONSENT_CHANGED",
            "SupportCase",
            case.id,
            "Granted" if consent else "Withdrawn",
        )
        db.session.commit()
        flash("Your sharing preference has been updated.", "success")
    return redirect(url_for("cases.view_case", case_id=case.id))


@cases_bp.route("/cases/<int:case_id>/update", methods=["POST"])
@role_required("staff", "administrator")
def update_case(case_id):
    case = db.session.get(SupportCase, case_id)
    if not case:
        abort(404)
    if current_user.role == "staff" and case.assigned_to_id != current_user.id:
        abort(403)
    if current_user.role == "staff" and case.status == "Withdrawn":
        abort(403)

    status = request.form.get("status", "")
    priority = request.form.get("priority", case.priority)
    notes = request.form.get("internal_notes", "").strip()

    allowed_statuses = (
        ALL_STATUSES if current_user.role == "administrator" else STATUSES
    )
    if status not in allowed_statuses:
        flash("Invalid case status.", "danger")
        return redirect(url_for("cases.view_case", case_id=case_id))
    if priority not in PRIORITIES:
        flash("Invalid case priority.", "danger")
        return redirect(url_for("cases.view_case", case_id=case_id))
    if len(notes) > 5000:
        flash("Internal notes must be 5,000 characters or fewer.", "danger")
        return redirect(url_for("cases.view_case", case_id=case_id))

    previous_status = case.status
    previous_priority = case.priority
    previous_assignee_id = case.assigned_to_id
    assignment_detail = ""
    if current_user.role == "administrator":
        assigned_to_id = request.form.get("assigned_to_id", "").strip()
        if assigned_to_id:
            if not assigned_to_id.isdecimal():
                flash("Invalid support staff member.", "danger")
                return redirect(url_for("cases.view_case", case_id=case_id))
            assignee = db.session.get(User, int(assigned_to_id))
            if not assignee or assignee.role != "staff" or not assignee.is_active:
                flash("Invalid support staff member.", "danger")
                return redirect(url_for("cases.view_case", case_id=case_id))
            case.assigned_to_id = assignee.id
            assignment_detail = f"; assigned to staff user {assignee.id}"
        else:
            case.assigned_to_id = None
            assignment_detail = "; unassigned"

    case.status = status
    case.priority = priority
    if notes:
        db.session.add(
            CaseNote(
                case_id=case.id,
                author_id=current_user.id,
                note=notes,
            )
        )

    if previous_assignee_id != case.assigned_to_id:
        if previous_assignee_id is not None:
            db.session.add(
                CaseAssignment(
                    case_id=case.id,
                    staff_id=previous_assignee_id,
                    assigned_by_id=current_user.id,
                    action="unassigned",
                )
            )
        if case.assigned_to_id is not None:
            db.session.add(
                CaseAssignment(
                    case_id=case.id,
                    staff_id=case.assigned_to_id,
                    assigned_by_id=current_user.id,
                    action="assigned",
                )
            )

    history_events = []
    if previous_status != status:
        history_events.append(f"Status changed to {status}")
    if previous_priority != priority:
        history_events.append(f"Priority changed to {priority}")
    if previous_assignee_id != case.assigned_to_id:
        history_events.append("Support assignment updated")
    if notes:
        history_events.append("Internal staff note added")
    if not history_events:
        history_events.append("Case reviewed")
    record_case_history(
        case.id,
        current_user.id,
        previous_status,
        status,
        "; ".join(history_events),
    )
    record_audit(
        current_user.id,
        "CASE_UPDATED",
        "SupportCase",
        case.id,
        f"{'; '.join(history_events)}{assignment_detail}",
    )
    db.session.commit()
    flash("Case updated successfully.", "success")
    notifications_sent = True
    if previous_status != status:
        notifications_sent = (
            send_case_notification("status", case.id, [case.student])
            and notifications_sent
        )
    if previous_assignee_id != case.assigned_to_id:
        recipients = [case.student]
        if previous_assignee_id:
            previous_assignee = db.session.get(User, previous_assignee_id)
            if previous_assignee:
                recipients.append(previous_assignee)
        if case.assigned_to:
            recipients.append(case.assigned_to)
        if not send_case_notification("assignment", case.id, recipients):
            notifications_sent = False
    if not notifications_sent:
        flash(
            "The case update was saved, but one or more notification emails could "
            "not be sent. Check the email delivery settings.",
            "warning",
        )
    return redirect(url_for("cases.view_case", case_id=case_id))


@cases_bp.route("/cases/<int:case_id>/archive", methods=["POST"])
@role_required("administrator")
def archive_case(case_id):
    case = db.session.get(SupportCase, case_id)
    if not case:
        abort(404)
    previous_status = case.status
    case.status = "Closed"
    record_audit(current_user.id, "CASE_ARCHIVED", "SupportCase", case.id)
    record_case_history(
        case.id, current_user.id, previous_status, "Closed", "Case archived"
    )
    db.session.commit()
    flash("Case archived by closing it.", "success")
    _notify_case_parties("status", case, [case.student])
    return redirect(url_for("cases.dashboard"))
