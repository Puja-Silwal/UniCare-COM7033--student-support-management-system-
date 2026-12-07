from datetime import datetime, timezone

from flask_login import UserMixin
from sqlalchemy import CheckConstraint, Index, UniqueConstraint, func
from sqlalchemy.ext.hybrid import hybrid_property
from werkzeug.security import check_password_hash, generate_password_hash

from app import db
from app.crypto import EncryptedText


class SupportDepartment(db.Model):
    __tablename__ = "support_departments"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False, unique=True)
    description = db.Column(db.String(500), nullable=False, default="")
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(
        db.DateTime,
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )

    staff = db.relationship("User", back_populates="department")
    categories = db.relationship(
        "DepartmentCategory",
        back_populates="department",
        cascade="all, delete-orphan",
        order_by="DepartmentCategory.category",
    )


class DepartmentCategory(db.Model):
    __tablename__ = "department_categories"
    __table_args__ = (
        UniqueConstraint(
            "department_id", "category", name="uq_department_category"
        ),
    )

    id = db.Column(db.Integer, primary_key=True)
    department_id = db.Column(
        db.Integer,
        db.ForeignKey("support_departments.id", ondelete="CASCADE"),
        nullable=False,
    )
    category = db.Column(db.String(30), nullable=False)

    department = db.relationship("SupportDepartment", back_populates="categories")


class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(100), unique=True, nullable=False)
    first_name = db.Column(db.String(80), nullable=False)
    surname = db.Column(db.String(100), nullable=False)
    phone_number = db.Column(db.String(30), nullable=True)
    email = db.Column(db.String(254), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(20), nullable=False, default="student")
    student_id = db.Column(db.String(20), unique=True, nullable=True)
    course = db.Column(db.String(150), nullable=True)
    study_level = db.Column(db.String(50), nullable=True)
    department_id = db.Column(
        db.Integer,
        db.ForeignKey("support_departments.id"),
        nullable=True,
        index=True,
    )
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    is_approved = db.Column(db.Boolean, nullable=False, default=True)
    failed_login_attempts = db.Column(db.Integer, nullable=False, default=0)
    locked_until = db.Column(db.DateTime, nullable=True)
    session_version = db.Column(db.Integer, nullable=False, default=0)
    mfa_secret = db.Column(EncryptedText(), nullable=True)
    mfa_enabled = db.Column(db.Boolean, nullable=False, default=False)
    mfa_last_counter = db.Column(db.Integer, nullable=False, default=-1)
    created_at = db.Column(
        db.DateTime,
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )
    department = db.relationship("SupportDepartment", back_populates="staff")

    @hybrid_property
    def full_name(self):
        return " ".join(
            part for part in (self.first_name, self.surname) if part
        ).strip()

    @full_name.setter
    def full_name(self, value):
        parts = value.split()
        self.first_name = parts[0] if parts else ""
        self.surname = " ".join(parts[1:]) if len(parts) > 1 else ""

    @full_name.expression
    def full_name(cls):
        return func.trim(cls.first_name + " " + cls.surname)

    def set_password(self, password):
        self.password_hash = generate_password_hash(password, method="scrypt")

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)


class PasswordResetToken(db.Model):
    __tablename__ = "password_reset_tokens"
    __table_args__ = (Index("ix_password_reset_tokens_user", "user_id"),)

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer, db.ForeignKey("user.id", ondelete="CASCADE"), nullable=False
    )
    token_hash = db.Column(db.String(64), nullable=False, unique=True)
    created_at = db.Column(db.DateTime, nullable=False)
    expires_at = db.Column(db.DateTime, nullable=False)

    user = db.relationship("User")


class MFARecoveryCode(db.Model):
    __tablename__ = "mfa_recovery_codes"
    __table_args__ = (
        Index("ix_mfa_recovery_codes_user", "user_id"),
    )

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer, db.ForeignKey("user.id", ondelete="CASCADE"), nullable=False
    )
    code_hash = db.Column(db.String(255), nullable=False)
    created_at = db.Column(
        db.DateTime,
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )

    user = db.relationship("User")


class SupportCase(db.Model):
    __table_args__ = (
        Index("ix_support_case_student_status", "student_id", "status"),
        Index("ix_support_case_assigned_status", "assigned_to_id", "status"),
    )

    id = db.Column(db.Integer, primary_key=True)
    student_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    category = db.Column(db.String(30), nullable=False)
    description = db.Column(EncryptedText(), nullable=False)
    status = db.Column(db.String(30), nullable=False, default="New")
    assigned_to_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=True)
    priority = db.Column(db.String(20), nullable=False, default="Normal")
    admin_review_requested = db.Column(db.Boolean, nullable=False, default=False)
    admin_review_reason = db.Column(EncryptedText(), nullable=True)
    consent_to_share = db.Column(db.Boolean, nullable=False, default=False)
    submission_date = db.Column(
        db.DateTime,
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )
    last_updated = db.Column(
        db.DateTime,
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    student = db.relationship(
        "User", foreign_keys=[student_id], backref="support_cases"
    )
    assigned_to = db.relationship("User", foreign_keys=[assigned_to_id])
    notes = db.relationship(
        "CaseNote", back_populates="case", order_by="CaseNote.created_at"
    )
    history = db.relationship(
        "CaseHistory", back_populates="case", order_by="CaseHistory.updated_at"
    )
    assignments = db.relationship(
        "CaseAssignment", back_populates="case", order_by="CaseAssignment.assigned_at"
    )
    messages = db.relationship(
        "CaseMessage",
        back_populates="case",
        order_by="(CaseMessage.created_at, CaseMessage.id)",
    )
    staff_outcomes = db.relationship(
        "StaffCaseOutcome",
        back_populates="case",
        order_by="(StaffCaseOutcome.created_at, StaffCaseOutcome.id)",
    )
    satisfaction_rating = db.relationship(
        "CaseSatisfactionRating",
        back_populates="case",
        uselist=False,
    )


class CaseMessage(db.Model):
    __tablename__ = "case_messages"
    __table_args__ = (Index("ix_case_messages_case_created", "case_id", "created_at"),)

    id = db.Column(db.Integer, primary_key=True)
    case_id = db.Column(
        db.Integer, db.ForeignKey("support_case.id", ondelete="CASCADE"), nullable=False
    )
    author_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=True)
    message = db.Column(EncryptedText(), nullable=False)
    created_at = db.Column(
        db.DateTime,
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )

    case = db.relationship("SupportCase", back_populates="messages")
    author = db.relationship("User")


class CaseNote(db.Model):
    __tablename__ = "case_notes"
    __table_args__ = (Index("ix_case_notes_case_created", "case_id", "created_at"),)

    id = db.Column(db.Integer, primary_key=True)
    case_id = db.Column(
        db.Integer, db.ForeignKey("support_case.id", ondelete="CASCADE"), nullable=False
    )
    author_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=True)
    note = db.Column(EncryptedText(), nullable=False)
    created_at = db.Column(
        db.DateTime,
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )

    case = db.relationship("SupportCase", back_populates="notes")
    author = db.relationship("User")


class CaseHistory(db.Model):
    __tablename__ = "case_history"
    __table_args__ = (Index("ix_case_history_case_updated", "case_id", "updated_at"),)

    id = db.Column(db.Integer, primary_key=True)
    case_id = db.Column(
        db.Integer, db.ForeignKey("support_case.id", ondelete="CASCADE"), nullable=False
    )
    updated_by_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=True)
    previous_status = db.Column(db.String(30), nullable=True)
    new_status = db.Column(db.String(30), nullable=True)
    update_description = db.Column(db.String(500), nullable=False)
    updated_at = db.Column(
        db.DateTime,
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )

    case = db.relationship("SupportCase", back_populates="history")
    updated_by = db.relationship("User")


class CaseAssignment(db.Model):
    __tablename__ = "case_assignments"
    __table_args__ = (
        CheckConstraint(
            "action IN ('assigned', 'unassigned')", name="ck_case_assignment_action"
        ),
        Index("ix_case_assignments_case_assigned", "case_id", "assigned_at"),
    )

    id = db.Column(db.Integer, primary_key=True)
    case_id = db.Column(
        db.Integer, db.ForeignKey("support_case.id", ondelete="CASCADE"), nullable=False
    )
    staff_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=True)
    assigned_by_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=True)
    action = db.Column(db.String(20), nullable=False)
    assigned_at = db.Column(
        db.DateTime,
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )

    case = db.relationship("SupportCase", back_populates="assignments")
    staff = db.relationship("User", foreign_keys=[staff_id])
    assigned_by = db.relationship("User", foreign_keys=[assigned_by_id])


class StaffCaseOutcome(db.Model):
    __tablename__ = "staff_case_outcomes"
    __table_args__ = (
        CheckConstraint(
            "requested_action IN ('Resolved', 'Further Assignment Required', "
            "'Reassessment Required', 'Awaiting Student Response', 'In Progress')",
            name="ck_staff_case_outcome_action",
        ),
        CheckConstraint(
            "state IN ('pending_admin', 'awaiting_staff', 'recorded', 'completed')",
            name="ck_staff_case_outcome_state",
        ),
        Index("ix_staff_case_outcomes_case_created", "case_id", "created_at"),
        Index("ix_staff_case_outcomes_state_created", "state", "created_at"),
    )

    id = db.Column(db.Integer, primary_key=True)
    case_id = db.Column(
        db.Integer,
        db.ForeignKey("support_case.id", ondelete="CASCADE"),
        nullable=False,
    )
    staff_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    requested_action = db.Column(db.String(40), nullable=False)
    details = db.Column(EncryptedText(), nullable=True)
    state = db.Column(db.String(20), nullable=False, default="recorded")
    admin_response = db.Column(EncryptedText(), nullable=True)
    reviewed_by_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=True)
    created_at = db.Column(
        db.DateTime,
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )
    reviewed_at = db.Column(db.DateTime, nullable=True)

    case = db.relationship("SupportCase", back_populates="staff_outcomes")
    staff = db.relationship("User", foreign_keys=[staff_id])
    reviewed_by = db.relationship("User", foreign_keys=[reviewed_by_id])


class CaseSatisfactionRating(db.Model):
    __tablename__ = "case_satisfaction_ratings"
    __table_args__ = (
        CheckConstraint("rating BETWEEN 1 AND 5", name="ck_case_rating_range"),
        UniqueConstraint("case_id", name="uq_case_satisfaction_rating_case"),
        Index("ix_case_satisfaction_ratings_staff_created", "staff_id", "created_at"),
    )

    id = db.Column(db.Integer, primary_key=True)
    case_id = db.Column(
        db.Integer,
        db.ForeignKey("support_case.id", ondelete="CASCADE"),
        nullable=False,
    )
    student_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    staff_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    rating = db.Column(db.Integer, nullable=False)
    feedback = db.Column(EncryptedText(), nullable=True)
    created_at = db.Column(
        db.DateTime,
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )

    case = db.relationship("SupportCase", back_populates="satisfaction_rating")
    student = db.relationship("User", foreign_keys=[student_id])
    staff = db.relationship("User", foreign_keys=[staff_id])


class AuditLog(db.Model):
    __bind_key__ = "audit"
    __table_args__ = (
        Index("ix_audit_log_target_created", "target_type", "target_id", "created_at"),
    )

    id = db.Column(db.Integer, primary_key=True)
    # This ID refers to the operational database; SQLite binds cannot enforce a cross-file FK.
    actor_id = db.Column(db.Integer, nullable=True)
    action = db.Column(db.String(100), nullable=False)
    target_type = db.Column(db.String(50), nullable=False)
    target_id = db.Column(db.Integer, nullable=True)
    details = db.Column(db.Text, nullable=True)
    previous_hash = db.Column(db.String(64), nullable=True)
    entry_hash = db.Column(db.String(64), nullable=True)
    created_at = db.Column(
        db.DateTime,
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )
    ip_address = db.Column(db.String(45), nullable=True)
