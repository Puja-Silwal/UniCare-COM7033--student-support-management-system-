from datetime import datetime, timezone

from flask_login import UserMixin
from sqlalchemy import CheckConstraint, Index, func
from sqlalchemy.ext.hybrid import hybrid_property
from werkzeug.security import check_password_hash, generate_password_hash

from app import db
from app.crypto import EncryptedText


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
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(
        db.DateTime,
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )

    @hybrid_property
    def full_name(self):
        return " ".join(part for part in (self.first_name, self.surname) if part).strip()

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

    @property
    def active(self):
        return bool(self.is_active)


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

    student = db.relationship("User", foreign_keys=[student_id], backref="support_cases")
    assigned_to = db.relationship("User", foreign_keys=[assigned_to_id])
    notes = db.relationship("CaseNote", back_populates="case", order_by="CaseNote.created_at")
    history = db.relationship("CaseHistory", back_populates="case", order_by="CaseHistory.updated_at")
    assignments = db.relationship("CaseAssignment", back_populates="case", order_by="CaseAssignment.assigned_at")


class CaseNote(db.Model):
    __tablename__ = "case_notes"
    __table_args__ = (Index("ix_case_notes_case_created", "case_id", "created_at"),)

    id = db.Column(db.Integer, primary_key=True)
    case_id = db.Column(db.Integer, db.ForeignKey("support_case.id", ondelete="CASCADE"), nullable=False)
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
    case_id = db.Column(db.Integer, db.ForeignKey("support_case.id", ondelete="CASCADE"), nullable=False)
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
        CheckConstraint("action IN ('assigned', 'unassigned')", name="ck_case_assignment_action"),
        Index("ix_case_assignments_case_assigned", "case_id", "assigned_at"),
    )

    id = db.Column(db.Integer, primary_key=True)
    case_id = db.Column(db.Integer, db.ForeignKey("support_case.id", ondelete="CASCADE"), nullable=False)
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


class AuditLog(db.Model):
    __table_args__ = (
        Index("ix_audit_log_target_created", "target_type", "target_id", "created_at"),
    )

    id = db.Column(db.Integer, primary_key=True)
    actor_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=True)
    action = db.Column(db.String(100), nullable=False)
    target_type = db.Column(db.String(50), nullable=False)
    target_id = db.Column(db.Integer, nullable=True)
    details = db.Column(db.Text, nullable=True)
    created_at = db.Column(
        db.DateTime,
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )
    ip_address = db.Column(db.String(45), nullable=True)

    actor = db.relationship("User")

