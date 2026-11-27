import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import inspect, text

from app.crypto import EncryptedText
from app.models import AuditLog, CaseAssignment, CaseHistory, CaseNote, SupportCase


CURRENT_SCHEMA_VERSION = 1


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


def _backup_database(engine):
    database_path = engine.url.database
    if not database_path or database_path == ":memory:":
        return None

    source_path = Path(database_path)
    if not source_path.is_absolute():
        source_path = Path.cwd() / source_path
    if not source_path.is_file():
        return None

    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    backup_path = source_path.with_name(
        f"{source_path.stem}.before-schema-v{CURRENT_SCHEMA_VERSION}.{timestamp}{source_path.suffix}"
    )
    source = sqlite3.connect(f"file:{source_path.as_posix()}?mode=ro", uri=True)
    destination = sqlite3.connect(backup_path)
    try:
        source.backup(destination)
    finally:
        destination.close()
        source.close()
    return backup_path


def _split_legacy_names(connection):
    columns = _column_names(connection, "user")
    if "first_name" not in columns:
        connection.exec_driver_sql(
            'ALTER TABLE "user" ADD COLUMN first_name VARCHAR(80) NOT NULL DEFAULT \'\''
        )
    if "surname" not in columns:
        connection.exec_driver_sql(
            'ALTER TABLE "user" ADD COLUMN surname VARCHAR(100) NOT NULL DEFAULT \'\''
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
        rows = connection.execute(
            text('SELECT id, full_name FROM "user"')
        ).all()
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
    connection.exec_driver_sql(
        "ALTER TABLE support_case DROP COLUMN internal_notes"
    )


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
        if _current_version(connection) >= CURRENT_SCHEMA_VERSION:
            return backup_path

        tables = set(inspect(connection).get_table_names())
        if "user" in tables:
            CaseNote.__table__.create(connection, checkfirst=True)
            CaseHistory.__table__.create(connection, checkfirst=True)
            CaseAssignment.__table__.create(connection, checkfirst=True)
            _split_legacy_names(connection)
            if "support_case" in tables:
                _migrate_case_notes(connection)
                _backfill_case_history(connection)
                _backfill_case_assignments(connection)

        for model in (SupportCase, AuditLog):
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
