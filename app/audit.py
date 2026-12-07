import hashlib
import json
from datetime import datetime, timezone

from flask import request
from sqlalchemy import select

from app import db
from app.models import AuditLog


def audit_entry_hash(previous_hash, actor_id, action, target_type, target_id,
                     details, created_at, ip_address):
    if isinstance(created_at, str):
        created_at = datetime.fromisoformat(created_at)
    if created_at.tzinfo is not None:
        created_at = created_at.astimezone(timezone.utc).replace(tzinfo=None)
    values = {
        "actor_id": actor_id,
        "action": action,
        "target_type": target_type,
        "target_id": target_id,
        "details": details,
        "created_at": created_at.isoformat(timespec="microseconds"),
        "ip_address": ip_address,
    }
    payload = json.dumps(values, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(f"{previous_hash or ''}\n{payload}".encode("utf-8")).hexdigest()


def verify_audit_chain():
    previous_hash = None
    statement = select(
        AuditLog.actor_id,
        AuditLog.action,
        AuditLog.target_type,
        AuditLog.target_id,
        AuditLog.details,
        AuditLog.created_at,
        AuditLog.ip_address,
        AuditLog.previous_hash,
        AuditLog.entry_hash,
    ).order_by(AuditLog.id).execution_options(stream_results=True)
    entries = db.session.execute(statement).yield_per(500)
    for entry in entries:
        expected_hash = audit_entry_hash(
            previous_hash,
            entry.actor_id,
            entry.action,
            entry.target_type,
            entry.target_id,
            entry.details,
            entry.created_at,
            entry.ip_address,
        )
        if entry.previous_hash != previous_hash or entry.entry_hash != expected_hash:
            return False
        previous_hash = entry.entry_hash
    return True


def record_audit(actor_id, action, target_type, target_id=None, details=None):
    db.session.flush()
    session = db.session()
    audit_connection = session.connection(bind_arguments={"mapper": AuditLog})
    if audit_connection.connection.in_transaction:
        audit_connection.exec_driver_sql(
            "UPDATE audit_write_lock SET lock_version = lock_version + 1 WHERE id = 1"
        )
    else:
        audit_connection.exec_driver_sql("BEGIN IMMEDIATE")
    previous = AuditLog.query.order_by(AuditLog.id.desc()).first()
    previous_hash = previous.entry_hash if previous else None
    entry = AuditLog(
        actor_id=actor_id,
        action=action,
        target_type=target_type,
        target_id=target_id,
        details=details,
        ip_address=request.remote_addr if request else None,
        created_at=datetime.now(timezone.utc),
        previous_hash=previous_hash,
    )
    entry.entry_hash = audit_entry_hash(
        entry.previous_hash,
        entry.actor_id,
        entry.action,
        entry.target_type,
        entry.target_id,
        entry.details,
        entry.created_at,
        entry.ip_address,
    )
    db.session.add(entry)
