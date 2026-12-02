import os
from datetime import timedelta

from flask import Flask, session
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from flask_login import LoginManager
from flask_sqlalchemy import SQLAlchemy
from flask_wtf.csrf import CSRFProtect
from sqlalchemy import event

db = SQLAlchemy()
login_manager = LoginManager()
csrf = CSRFProtect()
limiter = Limiter(key_func=get_remote_address, default_limits=[])


def _enable_sqlite_foreign_keys(connection, _record):
    cursor = connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()


def create_app(test_config=None):
    app = Flask(__name__, instance_relative_config=True)
    app.config.from_mapping(
        SECRET_KEY=os.environ.get("SECRET_KEY"),
        SQLALCHEMY_DATABASE_URI=os.environ.get("DATABASE_URL", "sqlite:///unicare.db"),
        SQLALCHEMY_BINDS={
            "audit": os.environ.get("AUDIT_DATABASE_URL", "sqlite:///unicare-audit.db")
        },
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=False,
        PERMANENT_SESSION_LIFETIME=timedelta(minutes=15),
        WTF_CSRF_ENABLED=True,
        ENCRYPTION_KEY=os.environ.get("ENCRYPTION_KEY"),
        MFA_REQUIRED=os.environ.get("MFA_REQUIRED", "").lower() == "true",
        RATELIMIT_STORAGE_URI=os.environ.get("RATELIMIT_STORAGE_URI", "memory://"),
        RATELIMIT_HEADERS_ENABLED=True,
        MAX_CONTENT_LENGTH=1024 * 1024,
    )
    if test_config:
        app.config.update(test_config)
    missing_keys = [
        key for key in ("SECRET_KEY", "ENCRYPTION_KEY") if not app.config.get(key)
    ]
    if missing_keys:
        raise RuntimeError(
            "Configure " + " and ".join(missing_keys) + " before starting UniCare."
        )
    if "audit" not in app.config.get("SQLALCHEMY_BINDS", {}):
        raise RuntimeError("Configure a separate SQLALCHEMY_BINDS['audit'] database.")
    if (
        app.config["SQLALCHEMY_DATABASE_URI"] != "sqlite:///unicare.db"
        and not (test_config and "SQLALCHEMY_BINDS" in test_config)
        and "AUDIT_DATABASE_URL" not in os.environ
    ):
        raise RuntimeError(
            "Set AUDIT_DATABASE_URL when using a non-default application database."
        )
    if os.environ.get("FLASK_ENV") == "production":
        app.config["SESSION_COOKIE_SECURE"] = True

    os.makedirs(app.instance_path, exist_ok=True)
    db.init_app(app)
    login_manager.init_app(app)
    csrf.init_app(app)
    limiter.init_app(app)
    login_manager.login_view = "auth.login"
    login_manager.login_message_category = "warning"

    from app.models import User

    @login_manager.user_loader
    def load_user(user_id):
        user = db.session.get(User, int(user_id))
        if user and session.get("_session_version") == user.session_version:
            return user
        return None

    from app.auth import auth_bp
    from app.cases import cases_bp
    from app.admin import admin_bp
    from app.main import main_bp

    app.register_blueprint(main_bp)
    app.register_blueprint(auth_bp)
    app.register_blueprint(cases_bp)
    app.register_blueprint(admin_bp)

    with app.app_context():
        from app.migrations import (
            migrate_legacy_audit_log,
            upgrade_schema,
            validate_audit_database,
        )

        validate_audit_database(db.engine, db.engines["audit"])
        for engine in db.engines.values():
            if engine.dialect.name == "sqlite":
                event.listen(engine, "connect", _enable_sqlite_foreign_keys)

        upgrade_schema(db.engine)
        db.create_all()
        upgrade_schema(db.engine)
        migrate_legacy_audit_log(db.engine, db.engines["audit"])

    return app
