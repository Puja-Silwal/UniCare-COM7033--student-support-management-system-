from flask import request

from app import db
from app.models import AuditLog


def record_audit(actor_id, action, target_type, target_id=None, details=None):
    entry = AuditLog(
        actor_id=actor_id,
        action=action,
        target_type=target_type,
        target_id=target_id,
        details=details,
        ip_address=request.remote_addr if request else None,
    )
    db.session.add(entry)

