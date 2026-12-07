import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import inspect, text

from app.crypto import EncryptedText
from app.audit import audit_entry_hash
from app.models import (
    AuditLog,
    CaseAssignment,
    CaseHistory,
    CaseMessage,
    CaseNote,
    CaseSatisfactionRating,
    DepartmentCategory,
    MFARecoveryCode,
    StaffCaseOutcome,
    SupportDepartment,
    SupportCase,
    User,
)

CURRENT_SCHEMA_VERSION = 6


def _column_names(connection, table_name):
    return {
        row[1]
        for row in connection.exec_driver_sql(f'PRAGMA table_info("{table_name}")')
    }


def _current_version(connection):
    tables = inspect(connection).get_table_names()
    if "schema_migrations" not in tables:
        return 0
    version = connection.execute(
        text("SELECT MAX(version) FROM schema_migrations")
    ).scalar_one()
    return version or 0


def _backup_database(engine, reason=None):
    database_path = engine.url.database
    if not database_path or database_path == ":memory:":
        return None

    source_path = Path(database_path)
    if not source_path.is_absolute():
        source_path = Path.cwd() / source_path
    if not source_path.is_file():
        return None

    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    if reason is None:
        reason = f"before-schema-v{CURRENT_SCHEMA_VERSION}"
    backup_path = source_path.with_name(
        f"{source_path.stem}.{reason}.{timestamp}{source_path.suffix}"
    )
    source = sqlite3.connect(f"file:{source_path.as_posix()}?mode=ro", uri=True)
    try:
        destination = sqlite3.connect(backup_path)
        try:
            source.backup(destination)
        finally:
            destination.close()
    finally:
        source.close()
    return backup_path


def validate_audit_database(source_engine, audit_engine):
    if source_engine.dialect.name != "sqlite" or audit_engine.dialect.name != "sqlite":
        raise RuntimeError(
            "UniCare audit database migration currently supports SQLite only."
        )

    source_path = source_engine.url.database
    audit_path = audit_engine.url.database
    if (
        source_path
        and audit_path
        and source_path != ":memory:"
        and audit_path != ":memory:"
        and Path(source_path).resolve() == Path(audit_path).resolve()
    ):
        raise RuntimeError(
            "AUDIT_DATABASE_URL must point to a separate SQLite database."
        )


def migrate_legacy_audit_log(source_engine, audit_engine):
    validate_audit_database(source_engine, audit_engine)

    source_path = source_engine.url.database
    source_tables = set(inspect(source_engine).get_table_names())
    if "audit_log" in source_tables:
        with source_engine.connect() as source:
            columns = _column_names(source, "audit_log")
            required_columns = {
                "id",
                "actor_id",
                "action",
                "target_type",
                "target_id",
                "details",
                "created_at",
            }
            missing_columns = required_columns - columns
            if missing_columns:
                raise RuntimeError(
                    "Legacy audit log is missing required columns: "
                    + ", ".join(sorted(missing_columns))
                )
            ip_address = (
                "ip_address" if "ip_address" in columns else "NULL AS ip_address"
            )
            legacy_rows = [
                dict(row)
                for row in source.execute(
                    text(
                        "SELECT id, actor_id, action, target_type, target_id, "
                        f"details, created_at, {ip_address} FROM audit_log ORDER BY id"
                    )
                ).mappings()
            ]
    else:
        legacy_rows = []

    audit_columns = (
        "id, actor_id, action, target_type, target_id, details, created_at, ip_address"
    )
    audit_values = (
        ":id, :actor_id, :action, :target_type, :target_id, :details, "
        ":created_at, :ip_address"
    )
    with audit_engine.begin() as audit:
        audit.exec_driver_sql(
            "CREATE TABLE IF NOT EXISTS audit_schema_migrations "
            "(version INTEGER PRIMARY KEY, applied_at DATETIME NOT NULL)"
        )
        version = audit.execute(
            text("SELECT MAX(version) FROM audit_schema_migrations")
        ).scalar_one()
        if (version or 0) < 1:
            if legacy_rows:
                insert = text(
                    f"INSERT INTO audit_log ({audit_columns}) VALUES ({audit_values})"
                )
                audit.execute(insert, legacy_rows)
            audit.execute(
                text(
                    "INSERT INTO audit_schema_migrations (version, applied_at) "
                    "VALUES (1, :applied_at)"
                ),
                {"applied_at": datetime.now(timezone.utc).isoformat()},
            )

    if "audit_log" not in source_tables:
        ensure_audit_integrity(audit_engine)
        return None

    with audit_engine.connect() as audit:
        for row in legacy_rows:
            migrated = (
                audit.execute(
                    text(f"SELECT {audit_columns} FROM audit_log WHERE id = :id"),
                    {"id": row["id"]},
                )
                .mappings()
                .one_or_none()
            )
            if migrated is None or dict(migrated) != row:
                raise RuntimeError(
                    f"Audit record {row['id']} was not preserved during migration."
                )

    ensure_audit_integrity(audit_engine)

    backup_path = _backup_database(source_engine, "before-audit-separation")
    if source_path not in (None, "", ":memory:") and backup_path is None:
        raise RuntimeError(
            "Could not back up the legacy database before audit migration."
        )

    with source_engine.begin() as source:
        if "audit_log" in inspect(source).get_table_names():
            source.exec_driver_sql('DROP TABLE "audit_log"')
    return backup_path


def ensure_audit_integrity(audit_engine):
    audit_tables = set(inspect(audit_engine).get_table_names())
    with audit_engine.connect() as connection:
        if "audit_schema_migrations" in audit_tables:
            schema_version = connection.execute(
                text("SELECT MAX(version) FROM audit_schema_migrations")
            ).scalar_one() or 0
        else:
            schema_version = 0
        audit_rows = (
            connection.execute(text("SELECT COUNT(*) FROM audit_log")).scalar_one()
            if "audit_log" in audit_tables
            else 0
        )
    if schema_version < 2 and audit_rows:
        backup_path = _backup_database(audit_engine, "before-audit-hash-chain")
        if audit_engine.url.database not in (None, "", ":memory:") and not backup_path:
            raise RuntimeError(
                "Could not back up the audit database before hash-chain migration."
            )

    with audit_engine.begin() as connection:
        columns = _column_names(connection, "audit_log")
        connection.exec_driver_sql(
            "CREATE TABLE IF NOT EXISTS audit_schema_migrations "
            "(version INTEGER PRIMARY KEY, applied_at DATETIME NOT NULL)"
        )
        connection.exec_driver_sql(
            "CREATE TABLE IF NOT EXISTS audit_write_lock "
            "(id INTEGER PRIMARY KEY CHECK (id = 1), lock_version INTEGER NOT NULL)"
        )
        connection.exec_driver_sql(
            "INSERT OR IGNORE INTO audit_write_lock (id, lock_version) VALUES (1, 0)"
        )
        schema_version = connection.execute(
            text("SELECT MAX(version) FROM audit_schema_migrations")
        ).scalar_one() or 0
        allow_backfill = schema_version < 2
        if "previous_hash" not in columns:
            connection.exec_driver_sql(
                "ALTER TABLE audit_log ADD COLUMN previous_hash VARCHAR(64)"
            )
        if "entry_hash" not in columns:
            connection.exec_driver_sql(
                "ALTER TABLE audit_log ADD COLUMN entry_hash VARCHAR(64)"
            )

        rows = connection.execute(
            text(
                "SELECT id, actor_id, action, target_type, target_id, details, "
                "created_at, ip_address, previous_hash, entry_hash "
                "FROM audit_log ORDER BY id"
            )
        ).mappings().all()
        all_unhashed = all(
            row["previous_hash"] is None and row["entry_hash"] is None for row in rows
        )
        previous_hash = None
        for row in rows:
            expected_hash = audit_entry_hash(
                previous_hash,
                row["actor_id"],
                row["action"],
                row["target_type"],
                row["target_id"],
                row["details"],
                row["created_at"],
                row["ip_address"],
            )
            if allow_backfill and all_unhashed:
                connection.execute(
                    text(
                        "UPDATE audit_log SET previous_hash = :previous_hash, "
                        "entry_hash = :entry_hash WHERE id = :id"
                    ),
                    {
                        "previous_hash": previous_hash,
                        "entry_hash": expected_hash,
                        "id": row["id"],
                    },
                )
            elif (
                row["previous_hash"] != previous_hash
                or row["entry_hash"] != expected_hash
            ):
                raise RuntimeError(
                    f"Audit chain verification failed at record {row['id']}."
                )
            previous_hash = expected_hash

        connection.exec_driver_sql(
            "CREATE UNIQUE INDEX IF NOT EXISTS uq_audit_log_previous_hash "
            "ON audit_log(previous_hash) WHERE previous_hash IS NOT NULL"
        )
        connection.exec_driver_sql(
            "CREATE TRIGGER IF NOT EXISTS audit_log_no_update "
            "BEFORE UPDATE ON audit_log BEGIN "
            "SELECT RAISE(ABORT, 'audit_log is append-only'); END"
        )
        connection.exec_driver_sql(
            "CREATE TRIGGER IF NOT EXISTS audit_log_no_delete "
            "BEFORE DELETE ON audit_log BEGIN "
            "SELECT RAISE(ABORT, 'audit_log is append-only'); END"
        )
        connection.execute(
            text(
                "INSERT OR IGNORE INTO audit_schema_migrations (version, applied_at) "
                "VALUES (2, :applied_at)"
            ),
            {"applied_at": datetime.now(timezone.utc).isoformat()},
        )


def _split_legacy_names(connection):
    columns = _column_names(connection, "user")
    if "first_name" not in columns:
        connection.exec_driver_sql(
            "ALTER TABLE \"user\" ADD COLUMN first_name VARCHAR(80) NOT NULL DEFAULT ''"
        )
    if "surname" not in columns:
        connection.exec_driver_sql(
            "ALTER TABLE \"user\" ADD COLUMN surname VARCHAR(100) NOT NULL DEFAULT ''"
        )
    if "phone_number" not in columns:
        connection.exec_driver_sql(
            'ALTER TABLE "user" ADD COLUMN phone_number VARCHAR(30)'
        )
    if "study_level" not in columns:
        connection.exec_driver_sql(
            'ALTER TABLE "user" ADD COLUMN study_level VARCHAR(50)'
        )

    if "full_name" in columns:
        rows = connection.execute(text('SELECT id, full_name FROM "user"')).all()
        for user_id, full_name in rows:
            parts = (full_name or "").split()
            connection.execute(
                text(
                    'UPDATE "user" SET first_name = :first_name, surname = :surname '
                    "WHERE id = :user_id"
                ),
                {
                    "first_name": parts[0] if parts else "",
                    "surname": " ".join(parts[1:]) if len(parts) > 1 else "",
                    "user_id": user_id,
                },
            )
        connection.exec_driver_sql('ALTER TABLE "user" DROP COLUMN full_name')


def _migrate_case_notes(connection):
    columns = _column_names(connection, "support_case")
    if "internal_notes" not in columns:
        return

    encrypted_text = EncryptedText()
    rows = connection.execute(
        text(
            "SELECT id, assigned_to_id, internal_notes, last_updated "
            "FROM support_case "
            "WHERE internal_notes IS NOT NULL AND internal_notes != ''"
        )
    ).all()
    for case_id, assigned_to_id, stored_note, last_updated in rows:
        note = encrypted_text.process_result_value(stored_note, None)
        stored_note = encrypted_text.process_bind_param(note, None)
        author_id = None
        if assigned_to_id is not None:
            author_exists = connection.execute(
                text('SELECT 1 FROM "user" WHERE id = :user_id'),
                {"user_id": assigned_to_id},
            ).first()
            if author_exists:
                author_id = assigned_to_id
        connection.execute(
            text(
                "INSERT INTO case_notes (case_id, author_id, note, created_at) "
                "VALUES (:case_id, :author_id, :note, :created_at)"
            ),
            {
                "case_id": case_id,
                "author_id": author_id,
                "note": stored_note,
                "created_at": last_updated,
            },
        )
    connection.exec_driver_sql("ALTER TABLE support_case DROP COLUMN internal_notes")


def _backfill_case_history(connection):
    user_ids = {
        row[0] for row in connection.execute(text('SELECT id FROM "user"')).all()
    }
    rows = connection.execute(
        text(
            "SELECT actor_id, target_id, action, details, created_at "
            "FROM audit_log "
            "WHERE target_type = 'SupportCase' "
            "ORDER BY created_at, id"
        )
    ).all()
    status_pattern = re.compile(r"Status changed to ([^;]+)")
    for actor_id, case_id, action, details, created_at in rows:
        if case_id is None:
            continue
        previous_status = None
        new_status = None
        if action == "CASE_CREATED":
            new_status = "New"
            description = "Request submitted"
        elif action == "CASE_EDITED":
            previous_status = new_status = "New"
            description = "Request details updated"
        elif action == "CASE_WITHDRAWN":
            previous_status, new_status = "New", "Withdrawn"
            description = "Request withdrawn"
        elif action == "CASE_ARCHIVED":
            new_status = "Closed"
            description = "Case archived"
        elif action == "CASE_CLAIMED":
            description = "Case claimed by support staff"
        elif action == "CASE_UPDATED":
            match = status_pattern.search(details or "")
            new_status = match.group(1).strip() if match else None
            description = details or "Case updated"
        else:
            continue
        connection.execute(
            text(
                "INSERT INTO case_history "
                "(case_id, updated_by_id, previous_status, new_status, update_description, updated_at) "
                "VALUES (:case_id, :updated_by_id, :previous_status, :new_status, :description, :updated_at)"
            ),
            {
                "case_id": case_id,
                "updated_by_id": actor_id if actor_id in user_ids else None,
                "previous_status": previous_status,
                "new_status": new_status,
                "description": description,
                "updated_at": created_at,
            },
        )


def _backfill_case_assignments(connection):
    user_ids = {
        row[0] for row in connection.execute(text('SELECT id FROM "user"')).all()
    }
    rows = connection.execute(
        text(
            "SELECT actor_id, target_id, action, details, created_at "
            "FROM audit_log "
            "WHERE target_type = 'SupportCase' "
            "AND action IN ('CASE_CLAIMED', 'CASE_UPDATED') "
            "ORDER BY created_at, id"
        )
    ).all()
    assigned_pattern = re.compile(r"assigned to staff user (\d+)")
    for actor_id, case_id, action, details, created_at in rows:
        if case_id is None:
            continue
        if action == "CASE_CLAIMED":
            staff_id = actor_id
            assignment_action = "assigned"
        elif details and "; unassigned" in details:
            staff_id = None
            assignment_action = "unassigned"
        else:
            match = assigned_pattern.search(details or "")
            if not match:
                continue
            staff_id = int(match.group(1))
            assignment_action = "assigned"
        connection.execute(
            text(
                "INSERT INTO case_assignments "
                "(case_id, staff_id, assigned_by_id, action, assigned_at) "
                "VALUES (:case_id, :staff_id, :assigned_by_id, :action, :assigned_at)"
            ),
            {
                "case_id": case_id,
                "staff_id": staff_id if staff_id in user_ids else None,
                "assigned_by_id": actor_id if actor_id in user_ids else None,
                "action": assignment_action,
                "assigned_at": created_at,
            },
        )

    current_assignments = connection.execute(
        text(
            "SELECT id, assigned_to_id, last_updated FROM support_case "
            "WHERE assigned_to_id IS NOT NULL"
        )
    ).all()
    for case_id, staff_id, assigned_at in current_assignments:
        latest = connection.execute(
            text(
                "SELECT staff_id, action FROM case_assignments "
                "WHERE case_id = :case_id ORDER BY assigned_at DESC, id DESC LIMIT 1"
            ),
            {"case_id": case_id},
        ).first()
        if latest and latest[0] == staff_id and latest[1] == "assigned":
            continue
        connection.execute(
            text(
                "INSERT INTO case_assignments "
                "(case_id, staff_id, assigned_by_id, action, assigned_at) "
                "VALUES (:case_id, :staff_id, NULL, 'assigned', :assigned_at)"
            ),
            {
                "case_id": case_id,
                "staff_id": staff_id if staff_id in user_ids else None,
                "assigned_at": assigned_at,
            },
        )


def upgrade_schema(engine):
    if engine.dialect.name != "sqlite":
        raise RuntimeError("UniCare database migrations currently support SQLite only.")

    with engine.connect() as connection:
        if _current_version(connection) >= CURRENT_SCHEMA_VERSION:
            return None

    backup_path = _backup_database(engine)
    with engine.begin() as connection:
        connection.exec_driver_sql(
            "CREATE TABLE IF NOT EXISTS schema_migrations "
            "(version INTEGER PRIMARY KEY, applied_at DATETIME NOT NULL)"
        )
        version = _current_version(connection)
        if version >= CURRENT_SCHEMA_VERSION:
            return backup_path

        tables = set(inspect(connection).get_table_names())
        if version < 1 and "user" in tables:
            CaseNote.__table__.create(connection, checkfirst=True)
            CaseHistory.__table__.create(connection, checkfirst=True)
            CaseAssignment.__table__.create(connection, checkfirst=True)
            _split_legacy_names(connection)
            if "support_case" in tables:
                _migrate_case_notes(connection)
                _backfill_case_history(connection)
                _backfill_case_assignments(connection)

        if version < 2 and "user" in tables:
            user_columns = _column_names(connection, "user")
            if "failed_login_attempts" not in user_columns:
                connection.exec_driver_sql(
                    'ALTER TABLE "user" ADD COLUMN failed_login_attempts '
                    "INTEGER NOT NULL DEFAULT 0"
                )
            if "locked_until" not in user_columns:
                connection.exec_driver_sql(
                    'ALTER TABLE "user" ADD COLUMN locked_until DATETIME'
                )
            if "session_version" not in user_columns:
                connection.exec_driver_sql(
                    'ALTER TABLE "user" ADD COLUMN session_version '
                    "INTEGER NOT NULL DEFAULT 0"
                )
            if "support_case" in tables:
                case_columns = _column_names(connection, "support_case")
                if "priority" not in case_columns:
                    connection.exec_driver_sql(
                        "ALTER TABLE support_case ADD COLUMN priority "
                        "VARCHAR(20) NOT NULL DEFAULT 'Normal'"
                    )
                if "consent_to_share" not in case_columns:
                    connection.exec_driver_sql(
                        "ALTER TABLE support_case ADD COLUMN consent_to_share "
                        "BOOLEAN NOT NULL DEFAULT 0"
                    )
                CaseMessage.__table__.create(connection, checkfirst=True)

        if version < 3 and "user" in tables:
            user_columns = _column_names(connection, "user")
            if "mfa_secret" not in user_columns:
                connection.exec_driver_sql(
                    'ALTER TABLE "user" ADD COLUMN mfa_secret TEXT'
                )
            if "mfa_enabled" not in user_columns:
                connection.exec_driver_sql(
                    'ALTER TABLE "user" ADD COLUMN mfa_enabled '
                    "BOOLEAN NOT NULL DEFAULT 0"
                )
            if "mfa_last_counter" not in user_columns:
                connection.exec_driver_sql(
                    'ALTER TABLE "user" ADD COLUMN mfa_last_counter '
                    "INTEGER NOT NULL DEFAULT -1"
                )
            MFARecoveryCode.__table__.create(connection, checkfirst=True)

        if version < 4 and "user" in tables:
            user_columns = _column_names(connection, "user")
            if "is_approved" not in user_columns:
                connection.exec_driver_sql(
                    'ALTER TABLE "user" ADD COLUMN is_approved '
                    "BOOLEAN NOT NULL DEFAULT 1"
                )
            if "support_case" in tables:
                case_columns = _column_names(connection, "support_case")
                if "admin_review_requested" not in case_columns:
                    connection.exec_driver_sql(
                        "ALTER TABLE support_case ADD COLUMN "
                        "admin_review_requested BOOLEAN NOT NULL DEFAULT 0"
                    )
                if "admin_review_reason" not in case_columns:
                    connection.exec_driver_sql(
                        "ALTER TABLE support_case ADD COLUMN admin_review_reason TEXT"
                    )

        if version < 5:
            SupportDepartment.__table__.create(connection, checkfirst=True)
            DepartmentCategory.__table__.create(connection, checkfirst=True)
            if "user" in tables:
                user_columns = _column_names(connection, "user")
                if "department_id" not in user_columns:
                    connection.exec_driver_sql(
                        'ALTER TABLE "user" ADD COLUMN department_id '
                        "INTEGER REFERENCES support_departments(id)"
                    )
                connection.exec_driver_sql(
                    "CREATE INDEX IF NOT EXISTS ix_user_department_id "
                    'ON "user" (department_id)'
                )

        if version < 6:
            StaffCaseOutcome.__table__.create(connection, checkfirst=True)
            CaseSatisfactionRating.__table__.create(connection, checkfirst=True)

        tables = set(inspect(connection).get_table_names())
        for model in (
            SupportCase,
            AuditLog,
            CaseMessage,
            MFARecoveryCode,
            SupportDepartment,
            DepartmentCategory,
            StaffCaseOutcome,
            CaseSatisfactionRating,
        ):
            if model.__table__.name in tables:
                for index in model.__table__.indexes:
                    index.create(connection, checkfirst=True)

        connection.execute(
            text(
                "INSERT INTO schema_migrations (version, applied_at) "
                "VALUES (:version, :applied_at)"
            ),
            {
                "version": CURRENT_SCHEMA_VERSION,
                "applied_at": datetime.now(timezone.utc).isoformat(),
            },
        )
    return backup_path
