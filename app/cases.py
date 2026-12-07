from datetime import date, datetime, time, timezone

from flask import Blueprint, abort, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required
from sqlalchemy import and_, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import joinedload

from app import db
from app.audit import record_audit
from app.decorators import role_required
from app.notifications import active_administrators, send_case_notification
from app.models import (
    CaseAssignment,
    CaseHistory,
    CaseMessage,
    CaseNote,
    CaseSatisfactionRating,
    StaffCaseOutcome,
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
DASHBOARD_PAGE_SIZE = 10
MAX_DASHBOARD_PAGE = (2**63 - 1) // DASHBOARD_PAGE_SIZE
STAFF_OUTCOME_ACTIONS = (
    "Resolved",
    "Further Assignment Required",
    "Reassessment Required",
    "Awaiting Student Response",
    "In Progress",
)


def _latest_message_is_from(user_id):
    latest_author_id = (
        select(CaseMessage.author_id)
        .where(CaseMessage.case_id == SupportCase.id)
        .order_by(CaseMessage.created_at.desc(), CaseMessage.id.desc())
        .limit(1)
        .scalar_subquery()
    )
    return func.coalesce(latest_author_id, -1) == user_id


def _elapsed_hours(started_at, ended_at):
    if started_at is None or ended_at is None:
        return None
    if started_at.tzinfo is not None:
        started_at = started_at.astimezone(timezone.utc).replace(tzinfo=None)
    if ended_at.tzinfo is not None:
        ended_at = ended_at.astimezone(timezone.utc).replace(tzinfo=None)
    seconds = (ended_at - started_at).total_seconds()
    return round(max(seconds, 0) / 3600, 1)


def _case_stage(case, latest_message_author_id=None):
    if case.admin_review_requested:
        return "Awaiting Admin Review"
    if case.status == "Closed":
        return "Resolved"
    if case.status == "Withdrawn":
        return "Withdrawn"
    if case.status == "Awaiting Student":
        return "Awaiting Student Response"
    if case.status == "New":
        return "Assigned" if case.assigned_to_id else "Not Assigned"
    if (
        case.status == "In Progress"
        and case.assigned_to_id is not None
        and latest_message_author_id == case.assigned_to_id
    ):
        return "Responded"
    return case.status


def _case_timing(case, messages, history):
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    first_assignment_at = db.session.scalar(
        select(CaseAssignment.assigned_at)
        .where(
            CaseAssignment.case_id == case.id,
            CaseAssignment.action == "assigned",
        )
        .order_by(CaseAssignment.assigned_at, CaseAssignment.id)
        .limit(1)
    )
    current_assignment_at = None
    if case.assigned_to_id is not None:
        current_assignment_at = db.session.scalar(
            select(CaseAssignment.assigned_at)
            .where(
                CaseAssignment.case_id == case.id,
                CaseAssignment.staff_id == case.assigned_to_id,
                CaseAssignment.action == "assigned",
            )
            .order_by(CaseAssignment.assigned_at.desc(), CaseAssignment.id.desc())
            .limit(1)
        )
    first_response_at = db.session.scalar(
        select(CaseMessage.created_at)
        .join(User, User.id == CaseMessage.author_id)
        .where(
            CaseMessage.case_id == case.id,
            User.role.in_(("staff", "administrator")),
        )
        .order_by(CaseMessage.created_at, CaseMessage.id)
        .limit(1)
    )
    resolution_at = None
    if case.status == "Closed":
        resolution_at = next(
            (
                entry.updated_at
                for entry in reversed(history)
                if entry.new_status == "Closed"
            ),
            None,
        )

    latest_message = messages[-1] if messages else None
    waiting_since = None
    waiting_label = None
    if case.status not in ("Closed", "Withdrawn"):
        if case.admin_review_requested:
            pending_review = db.session.scalar(
                select(StaffCaseOutcome.created_at)
                .where(
                    StaffCaseOutcome.case_id == case.id,
                    StaffCaseOutcome.state == "pending_admin",
                )
                .order_by(StaffCaseOutcome.created_at.desc(), StaffCaseOutcome.id.desc())
                .limit(1)
            )
            waiting_since = pending_review or case.submission_date
            waiting_label = "Waiting for Admin review"
        elif case.status == "Awaiting Student":
            waiting_since = next(
                (
                    entry.updated_at
                    for entry in reversed(history)
                    if entry.new_status == "Awaiting Student"
                ),
                case.submission_date,
            )
            waiting_label = "Waiting for Student"
        elif latest_message is None or latest_message.author_id == case.student_id:
            waiting_since = latest_message.created_at if latest_message else case.submission_date
            waiting_label = (
                "Waiting for Staff response"
                if case.assigned_to_id is not None
                else "Waiting for assignment"
            )

    return {
        "first_assignment_at": first_assignment_at,
        "current_assignment_at": current_assignment_at,
        "assignment_delay_hours": _elapsed_hours(
            case.submission_date, first_assignment_at or now
        ),
        "assignment_pending": first_assignment_at is None,
        "first_response_at": first_response_at,
        "first_response_hours": _elapsed_hours(case.submission_date, first_response_at),
        "first_response_pending_hours": (
            _elapsed_hours(case.submission_date, now)
            if first_response_at is None
            else None
        ),
        "resolution_at": resolution_at,
        "resolution_hours": _elapsed_hours(case.submission_date, resolution_at),
        "open_hours": (
            _elapsed_hours(case.submission_date, now)
            if case.status not in ("Closed", "Withdrawn")
            else None
        ),
        "waiting_label": waiting_label,
        "waiting_hours": _elapsed_hours(waiting_since, now),
    }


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


def _case_has_assignment_history(case_id):
    return (
        db.session.scalar(
            select(CaseAssignment.id)
            .where(CaseAssignment.case_id == case_id)
            .limit(1)
        )
        is not None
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


def _create_case(student, actor, category, description, consent_to_share=False):
    case = SupportCase(
        student_id=student.id,
        category=category,
        description=description,
        status="New",
        consent_to_share=consent_to_share,
    )
    db.session.add(case)
    db.session.flush()
    record_audit(actor.id, "CASE_CREATED", "SupportCase", case.id)
    history_description = (
        "Request submitted"
        if actor.id == student.id
        else "Request submitted by support staff on behalf of student"
    )
    record_case_history(
        case.id, actor.id, None, case.status, history_description
    )
    db.session.commit()
    return case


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

    worklist = request.args.get("worklist", "")
    worklist_specs = {}
    staff_worklists = []
    if current_user.role == "staff":
        assigned_cases = SupportCase.query.filter(
            SupportCase.assigned_to_id == current_user.id,
            SupportCase.status != "Withdrawn",
        )
        worklist_specs = {
            "pending_assigned": (
                "Pending assigned cases",
                and_(
                    SupportCase.status == "New",
                    SupportCase.admin_review_requested.is_(False),
                ),
            ),
            "in_progress": (
                "In progress cases",
                and_(
                    SupportCase.status == "In Progress",
                    SupportCase.admin_review_requested.is_(False),
                    ~_latest_message_is_from(current_user.id),
                ),
            ),
            "responded": (
                "Responded cases",
                and_(
                    SupportCase.status == "In Progress",
                    SupportCase.admin_review_requested.is_(False),
                    _latest_message_is_from(current_user.id),
                ),
            ),
            "awaiting_student": (
                "Awaiting student response",
                SupportCase.status == "Awaiting Student",
            ),
            "awaiting_admin": (
                "Awaiting admin review",
                SupportCase.admin_review_requested.is_(True),
            ),
            "closed": ("Resolved/closed cases", SupportCase.status == "Closed"),
        }
        staff_worklists = [
            {
                "key": key,
                "label": label,
                "count": assigned_cases.filter(condition).count(),
            }
            for key, (label, condition) in worklist_specs.items()
        ]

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
    assignment = request.args.get("assignment", "")
    if worklist and (
        current_user.role != "staff" or worklist not in worklist_specs
    ):
        abort(400)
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
    if assignment not in ("", "assigned", "unassigned"):
        abort(400)
    if assignment and current_user.role != "administrator":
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
    if assignment == "assigned":
        query = query.filter(SupportCase.assigned_to_id.is_not(None))
    elif assignment == "unassigned":
        query = query.filter(SupportCase.assigned_to_id.is_(None))
    if worklist:
        query = query.filter(
            SupportCase.assigned_to_id == current_user.id,
            worklist_specs[worklist][1],
        )

    filters = {
        "q": search,
        "category": category,
        "status": status,
        "priority": priority,
        "assignment": assignment,
        "worklist": worklist,
        "from_date": start_date,
        "to_date": end_date,
    }
    page_number = request.args.get("page", default=1, type=int) or 1
    page_number = min(max(page_number, 1), MAX_DASHBOARD_PAGE)
    if current_user.role != "student":
        query = query.options(
            joinedload(SupportCase.student), joinedload(SupportCase.assigned_to)
        )
    pagination = query.order_by(
        SupportCase.last_updated.desc(), SupportCase.id.desc()
    ).paginate(
        page=page_number,
        per_page=DASHBOARD_PAGE_SIZE,
        error_out=False,
    )
    if pagination.pages and page_number > pagination.pages:
        return redirect(
            url_for("cases.dashboard", page=pagination.pages, **filters)
        )
    page_urls = {}
    if pagination.has_prev:
        page_urls["previous"] = url_for(
            "cases.dashboard", page=pagination.prev_num, **filters
        )
    if pagination.has_next:
        page_urls["next"] = url_for(
            "cases.dashboard", page=pagination.next_num, **filters
        )
    page_case_ids = [case.id for case in pagination.items]
    latest_authors = {}
    if page_case_ids:
        latest_messages = (
            db.session.query(
                CaseMessage.case_id.label("case_id"),
                CaseMessage.author_id.label("author_id"),
                func.row_number()
                .over(
                    partition_by=CaseMessage.case_id,
                    order_by=(CaseMessage.created_at.desc(), CaseMessage.id.desc()),
                )
                .label("message_order"),
            )
            .filter(CaseMessage.case_id.in_(page_case_ids))
            .subquery()
        )
        latest_authors = dict(
            db.session.query(latest_messages.c.case_id, latest_messages.c.author_id)
            .filter(latest_messages.c.message_order == 1)
            .all()
        )
    case_stages = {
        case.id: _case_stage(case, latest_authors.get(case.id))
        for case in pagination.items
    }
    return render_template(
        "cases/dashboard.html",
        cases=pagination.items,
        case_stages=case_stages,
        pagination=pagination,
        page_urls=page_urls,
        categories=CATEGORIES,
        statuses=ALL_STATUSES,
        priorities=PRIORITIES,
        dashboard_stats=dashboard_stats,
        staff_worklists=staff_worklists,
        filters=filters,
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
            case = _create_case(
                current_user,
                current_user,
                category,
                description,
                consent_to_share=request.form.get("consent_to_share") == "yes",
            )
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


@cases_bp.route("/cases/new-for-student", methods=["GET", "POST"])
@role_required("staff")
def staff_new_case():
    department_categories = _staff_department_categories(current_user)
    available_categories = (
        CATEGORIES
        if department_categories is None
        else [category for category in CATEGORIES if category in department_categories]
    )
    if not available_categories:
        flash("Your department has no case categories configured.", "warning")
        return redirect(url_for("cases.dashboard"))

    student_identifier = ""
    form_category = ""
    form_description = ""
    if request.method == "POST":
        student_identifier = request.form.get("student_identifier", "").strip()
        category = request.form.get("category", "")
        description = request.form.get("description", "").strip()
        form_category = category
        form_description = description
        student = None
        if 1 <= len(student_identifier) <= 254:
            normalized_identifier = student_identifier.strip()
            student = User.query.filter(
                User.role == "student",
                User.is_active.is_(True),
                User.is_approved.is_(True),
                or_(
                    func.upper(User.student_id) == normalized_identifier.upper(),
                    func.lower(User.email) == normalized_identifier.lower(),
                ),
            ).first()
        if (
            student is None
            or category not in available_categories
            or len(description) < 20
            or len(description) > 5000
        ):
            flash(
                "Check the active student's ID or email, choose an available category, "
                "and enter 20 to 5,000 characters.",
                "danger",
            )
        else:
            case = _create_case(student, current_user, category, description)
            flash("The support request was submitted for the student.", "success")
            _notify_case_parties(
                "new_case",
                case,
                [student, *active_administrators()],
            )
            return redirect(url_for("cases.view_case", case_id=case.id))

    return render_template(
        "cases/form.html",
        categories=available_categories,
        form_category=form_category,
        form_description=form_description,
        staff_submission=True,
        student_identifier=student_identifier,
    )


@cases_bp.route("/cases/<int:case_id>/edit", methods=["GET", "POST"])
@role_required("student")
def edit_case(case_id):
    case = db.session.get(SupportCase, case_id)
    if not case:
        abort(404)
    if case.student_id != current_user.id:
        abort(403)
    if (
        case.status != "New"
        or case.assigned_to_id is not None
        or _case_has_assignment_history(case.id)
    ):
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
                    ~select(CaseAssignment.id)
                    .where(CaseAssignment.case_id == case.id)
                    .exists(),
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
    case = db.session.get(
        SupportCase,
        case_id,
        options=(joinedload(SupportCase.student), joinedload(SupportCase.assigned_to)),
    )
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
    student_can_edit = (
        current_user.role == "student"
        and case.student_id == current_user.id
        and case.status == "New"
        and case.assigned_to_id is None
        and not _case_has_assignment_history(case.id)
    )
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
        db.session.scalars(
            select(CaseHistory)
            .options(joinedload(CaseHistory.updated_by))
            .where(CaseHistory.case_id == case.id)
            .order_by(CaseHistory.updated_at, CaseHistory.id)
        )
        .all()
    )
    case_notes = []
    assignments = []
    staff_outcomes = []
    if current_user.role in ("staff", "administrator"):
        case_notes = (
            db.session.scalars(
                select(CaseNote)
                .options(joinedload(CaseNote.author))
                .where(CaseNote.case_id == case.id)
                .order_by(CaseNote.created_at, CaseNote.id)
            )
            .all()
        )
        assignments = (
            db.session.scalars(
                select(CaseAssignment)
                .options(
                    joinedload(CaseAssignment.staff),
                    joinedload(CaseAssignment.assigned_by),
                )
                .where(CaseAssignment.case_id == case.id)
                .order_by(CaseAssignment.assigned_at, CaseAssignment.id)
            )
            .all()
        )
        if current_user.role == "administrator" or case.assigned_to_id == current_user.id:
            staff_outcomes = (
                db.session.scalars(
                    select(StaffCaseOutcome)
                    .options(
                        joinedload(StaffCaseOutcome.staff),
                        joinedload(StaffCaseOutcome.reviewed_by),
                    )
                    .where(StaffCaseOutcome.case_id == case.id)
                    .order_by(StaffCaseOutcome.created_at, StaffCaseOutcome.id)
                )
                .all()
            )
    messages = (
        db.session.scalars(
            select(CaseMessage)
            .options(joinedload(CaseMessage.author))
            .where(CaseMessage.case_id == case.id)
            .order_by(CaseMessage.created_at, CaseMessage.id)
        )
        .all()
    )
    case_stage = _case_stage(
        case,
        messages[-1].author_id if messages else None,
    )
    case_timing = _case_timing(case, messages, history)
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
    case_rating = db.session.scalar(
        select(CaseSatisfactionRating)
        .options(
            joinedload(CaseSatisfactionRating.student),
            joinedload(CaseSatisfactionRating.staff),
        )
        .where(CaseSatisfactionRating.case_id == case.id)
    )
    rating_visible = (
        case_rating is not None
        and (
            current_user.role == "administrator"
            or (
                current_user.role == "student"
                and case_rating.student_id == current_user.id
            )
            or (
                current_user.role == "staff"
                and case_rating.staff_id == current_user.id
            )
        )
    )
    assigned_staff_responded = (
        case.assigned_to_id is not None
        and db.session.scalar(
            select(CaseMessage.id)
            .where(
                CaseMessage.case_id == case.id,
                CaseMessage.author_id == case.assigned_to_id,
            )
            .limit(1)
        )
        is not None
    )
    can_rate = (
        current_user.role == "student"
        and case.student_id == current_user.id
        and case_rating is None
        and assigned_staff_responded
    )
    return render_template(
        "cases/detail.html",
        case=case,
        case_stage=case_stage,
        case_timing=case_timing,
        statuses=ALL_STATUSES if current_user.role == "administrator" else STATUSES,
        staff=staff,
        history=history,
        case_notes=case_notes,
        assignments=assignments,
        staff_outcomes=staff_outcomes,
        messages=messages,
        can_message=can_message,
        case_rating=case_rating if rating_visible else None,
        can_rate=can_rate,
        student_can_edit=student_can_edit,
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
    db.session.add(
        StaffCaseOutcome(
            case_id=case.id,
            staff_id=current_user.id,
            requested_action="Reassessment Required",
            details=reason,
            state="pending_admin",
        )
    )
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
    pending_outcome = db.session.scalar(
        select(StaffCaseOutcome)
        .where(
            StaffCaseOutcome.case_id == case.id,
            StaffCaseOutcome.state == "pending_admin",
        )
        .order_by(StaffCaseOutcome.created_at.desc(), StaffCaseOutcome.id.desc())
        .limit(1)
    )
    if pending_outcome:
        pending_outcome.state = "completed"
        pending_outcome.reviewed_by_id = current_user.id
        pending_outcome.reviewed_at = datetime.now(timezone.utc).replace(tzinfo=None)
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


@cases_bp.route(
    "/cases/<int:case_id>/outcomes/<int:outcome_id>/request-work",
    methods=["POST"],
)
@role_required("administrator")
def request_further_staff_work(case_id, outcome_id):
    case = db.session.get(SupportCase, case_id)
    outcome = db.session.get(StaffCaseOutcome, outcome_id)
    if not case or not outcome or outcome.case_id != case.id:
        abort(404)
    if outcome.state != "pending_admin" or not case.admin_review_requested:
        flash("This staff outcome is no longer awaiting administrator review.", "warning")
        return redirect(url_for("cases.view_case", case_id=case.id))
    if (
        not case.assigned_to
        or case.assigned_to.role != "staff"
        or not case.assigned_to.is_active
        or not case.assigned_to.is_approved
    ):
        flash("Assign this case to an active staff member before requesting more work.", "warning")
        return redirect(url_for("cases.view_case", case_id=case.id))

    response = request.form.get("admin_response", "").strip()
    if len(response) < 10 or len(response) > 1000:
        flash("Explain the further work using 10 to 1,000 characters.", "danger")
        return redirect(url_for("cases.view_case", case_id=case.id))

    previous_status = case.status
    case.status = "In Progress"
    case.admin_review_requested = False
    outcome.admin_response = response
    outcome.state = "awaiting_staff"
    outcome.reviewed_by_id = current_user.id
    outcome.reviewed_at = datetime.now(timezone.utc).replace(tzinfo=None)
    record_case_history(
        case.id,
        current_user.id,
        previous_status,
        case.status,
        "Administrator requested further staff work",
    )
    record_audit(
        current_user.id,
        "CASE_FURTHER_STAFF_WORK_REQUESTED",
        "SupportCase",
        case.id,
        f"Staff outcome {outcome.id}",
    )
    db.session.commit()
    flash("Further work was requested from the assigned staff member.", "success")
    notifications_sent = send_case_notification(
        "admin_work_requested", case.id, [case.assigned_to]
    )
    if not notifications_sent:
        flash(
            "The request was saved, but its notification email could not be sent.",
            "warning",
        )
    if previous_status != case.status:
        _notify_case_parties("status", case, [case.student])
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
    previous_status = case.status
    if current_user.role == "student" and case.status == "Awaiting Student":
        case.status = "In Progress"
        record_case_history(
            case.id,
            current_user.id,
            previous_status,
            case.status,
            "Student provided further information",
        )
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
    if previous_status != case.status:
        record_audit(
            current_user.id,
            "CASE_STUDENT_RESPONSE_RECEIVED",
            "SupportCase",
            case.id,
            "Status returned to In Progress",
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


@cases_bp.route("/cases/<int:case_id>/staff-outcome", methods=["POST"])
@role_required("staff")
def submit_staff_outcome(case_id):
    case = db.session.get(SupportCase, case_id)
    if not case:
        abort(404)
    if case.assigned_to_id != current_user.id:
        abort(403)
    if case.status in ("Closed", "Withdrawn"):
        abort(403)
    if case.admin_review_requested:
        flash("This case is already awaiting administrator review.", "warning")
        return redirect(url_for("cases.view_case", case_id=case.id))

    action = request.form.get("requested_action", "")
    details = request.form.get("details", "").strip()
    if action not in STAFF_OUTCOME_ACTIONS:
        flash("Choose a valid case outcome.", "danger")
        return redirect(url_for("cases.view_case", case_id=case.id))
    if len(details) < 10 or len(details) > 1000:
        flash("Add 10 to 1,000 characters explaining the case outcome.", "danger")
        return redirect(url_for("cases.view_case", case_id=case.id))

    target_status = {
        "Resolved": "Closed",
        "Further Assignment Required": "In Progress",
        "Reassessment Required": "In Progress",
        "Awaiting Student Response": "Awaiting Student",
        "In Progress": "In Progress",
    }[action]
    requires_admin = action in (
        "Further Assignment Required",
        "Reassessment Required",
    )
    previous_status = case.status
    case.status = target_status
    case.admin_review_requested = requires_admin
    if requires_admin:
        case.admin_review_reason = details
    db.session.add(
        StaffCaseOutcome(
            case_id=case.id,
            staff_id=current_user.id,
            requested_action=action,
            details=details,
            state="pending_admin" if requires_admin else "recorded",
        )
    )
    record_case_history(
        case.id,
        current_user.id,
        previous_status,
        target_status,
        f"Staff outcome recorded: {action}",
    )
    record_audit(
        current_user.id,
        "CASE_STAFF_OUTCOME_SUBMITTED",
        "SupportCase",
        case.id,
        action,
    )
    db.session.commit()
    flash("The case outcome has been recorded.", "success")

    if previous_status != target_status:
        _notify_case_parties("status", case, [case.student])
    if requires_admin:
        _notify_case_parties(
            "admin_review_requested", case, active_administrators()
        )
    return redirect(url_for("cases.view_case", case_id=case.id))


@cases_bp.route("/cases/<int:case_id>/rating", methods=["POST"])
@role_required("student")
def submit_case_rating(case_id):
    case = db.session.get(SupportCase, case_id)
    if not case:
        abort(404)
    if case.student_id != current_user.id:
        abort(403)
    if db.session.scalar(
        select(CaseSatisfactionRating.id).where(
            CaseSatisfactionRating.case_id == case.id
        )
    ):
        flash("You have already rated the support for this case.", "warning")
        return redirect(url_for("cases.view_case", case_id=case.id))
    if case.assigned_to_id is None or db.session.scalar(
        select(CaseMessage.id)
        .where(
            CaseMessage.case_id == case.id,
            CaseMessage.author_id == case.assigned_to_id,
        )
        .limit(1)
    ) is None:
        abort(403)

    rating_text = request.form.get("rating", "")
    feedback = request.form.get("feedback", "").strip()
    if rating_text not in {"1", "2", "3", "4", "5"} or len(feedback) > 1000:
        flash("Choose a 1 to 5 star rating and keep feedback within 1,000 characters.", "danger")
        return redirect(url_for("cases.view_case", case_id=case.id))

    rating = CaseSatisfactionRating(
        case_id=case.id,
        student_id=current_user.id,
        staff_id=case.assigned_to_id,
        rating=int(rating_text),
        feedback=feedback or None,
    )
    db.session.add(rating)
    record_audit(
        current_user.id,
        "CASE_SATISFACTION_RATED",
        "SupportCase",
        case.id,
        f"Rating: {rating_text}/5",
    )
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        flash("You have already rated the support for this case.", "warning")
        return redirect(url_for("cases.view_case", case_id=case.id))
    flash("Thank you for rating the support you received.", "success")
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

    review_completed_by_reassignment = False
    if (
        current_user.role == "administrator"
        and previous_assignee_id != case.assigned_to_id
        and case.assigned_to_id is not None
        and case.admin_review_requested
    ):
        pending_outcome = db.session.scalar(
            select(StaffCaseOutcome)
            .where(
                StaffCaseOutcome.case_id == case.id,
                StaffCaseOutcome.state == "pending_admin",
            )
            .order_by(StaffCaseOutcome.created_at.desc(), StaffCaseOutcome.id.desc())
            .limit(1)
        )
        if pending_outcome:
            pending_outcome.state = "completed"
            pending_outcome.reviewed_by_id = current_user.id
            pending_outcome.reviewed_at = datetime.now(timezone.utc).replace(
                tzinfo=None
            )
            case.admin_review_requested = False
            review_completed_by_reassignment = True
    history_events = []
    if previous_status != status:
        history_events.append(f"Status changed to {status}")
    if previous_priority != priority:
        history_events.append(f"Priority changed to {priority}")
    if previous_assignee_id != case.assigned_to_id:
        history_events.append("Support assignment updated")
    if notes:
        history_events.append("Internal staff note added")
    if review_completed_by_reassignment:
        history_events.append("Administrator review completed after reassignment")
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
    if review_completed_by_reassignment:
        record_audit(
            current_user.id,
            "CASE_ADMIN_REVIEW_COMPLETED",
            "SupportCase",
            case.id,
            "Completed after reassignment",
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
    if case.status == "Withdrawn":
        record_audit(
            current_user.id,
            "CASE_ARCHIVE_SKIPPED_WITHDRAWN",
            "SupportCase",
            case.id,
            "Withdrawn status preserved",
        )
        db.session.commit()
        flash("Withdrawn cases cannot be archived; their status was preserved.", "warning")
        return redirect(url_for("cases.dashboard"))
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
