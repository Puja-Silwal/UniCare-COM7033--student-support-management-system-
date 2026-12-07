import os
import logging
from datetime import timedelta
from urllib.parse import urlsplit

from flask import Flask, render_template, request, session, url_for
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
        ENVIRONMENT=os.environ.get(
            "APP_ENV", os.environ.get("FLASK_ENV", "development")
        ).lower(),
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
        LOG_LEVEL=os.environ.get("LOG_LEVEL", "INFO"),
        MAX_CONTENT_LENGTH=1024 * 1024,
        MAIL_SERVER=os.environ.get("MAIL_SERVER"),
        MAIL_PORT=int(os.environ.get("MAIL_PORT", "587")),
        MAIL_USERNAME=os.environ.get("MAIL_USERNAME"),
        MAIL_PASSWORD=os.environ.get("MAIL_PASSWORD"),
        MAIL_USE_TLS=os.environ.get("MAIL_USE_TLS", "true").lower() == "true",
        MAIL_DEFAULT_SENDER=os.environ.get("MAIL_DEFAULT_SENDER"),
        PASSWORD_RESET_BASE_URL=os.environ.get(
            "PASSWORD_RESET_BASE_URL", "http://127.0.0.1:5000"
        ).rstrip("/"),
    )
    if test_config:
        app.config.update(test_config)
    app.config["ENVIRONMENT"] = app.config.get("ENVIRONMENT", "development").lower()
    production = app.config["ENVIRONMENT"] == "production"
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
    if production:
        missing_production = [
            key
            for key in (
                "DATABASE_URL",
                "AUDIT_DATABASE_URL",
                "RATELIMIT_STORAGE_URI",
            )
            if not os.environ.get(key)
        ]
        if missing_production:
            raise RuntimeError(
                "Production requires environment settings: "
                + ", ".join(missing_production)
            )
        if app.config["SQLALCHEMY_DATABASE_URI"].endswith(":memory:") or app.config[
            "SQLALCHEMY_BINDS"
        ]["audit"].endswith(":memory:"):
            raise RuntimeError("Production databases must use persistent storage.")
        if app.config["RATELIMIT_STORAGE_URI"].startswith("memory"):
            raise RuntimeError(
                "Production requires a persistent shared rate-limit storage backend."
            )
        for key in ("SECRET_KEY", "ENCRYPTION_KEY"):
            if len(app.config[key]) < 32:
                raise RuntimeError(
                    f"Production {key} must contain at least 32 characters."
                )
        app.config["SESSION_COOKIE_SECURE"] = True
        reset_base_url = app.config.get("PASSWORD_RESET_BASE_URL", "")
        parsed_reset_base_url = urlsplit(reset_base_url)
        if (
            parsed_reset_base_url.scheme != "https"
            or not parsed_reset_base_url.netloc
            or parsed_reset_base_url.username
            or parsed_reset_base_url.password
        ):
            raise RuntimeError(
                "Configure PASSWORD_RESET_BASE_URL with the public HTTPS address."
            )
        if not app.config.get("MAIL_USE_TLS"):
            raise RuntimeError("Enable MAIL_USE_TLS for password reset email.")
        if not app.config.get("MAIL_SERVER") or not app.config.get(
            "MAIL_DEFAULT_SENDER"
        ):
            raise RuntimeError("Configure SMTP email delivery for password resets.")
        if bool(app.config.get("MAIL_USERNAME")) != bool(
            app.config.get("MAIL_PASSWORD")
        ):
            raise RuntimeError("Configure both MAIL_USERNAME and MAIL_PASSWORD.")

        log_level = app.config.get("LOG_LEVEL", "INFO").upper()
        if log_level not in {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}:
            raise RuntimeError("LOG_LEVEL must be a standard Python logging level.")
        logging.basicConfig(level=getattr(logging, log_level))
        app.logger.setLevel(log_level)

    os.makedirs(app.instance_path, exist_ok=True)
    db.init_app(app)
    login_manager.init_app(app)
    csrf.init_app(app)
    limiter.init_app(app)
    login_manager.login_view = "auth.login"
    login_manager.login_message_category = "warning"

    @app.after_request
    def add_security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault(
            "Permissions-Policy",
            "camera=(), microphone=(), geolocation=()",
        )
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; "
            "base-uri 'self'; object-src 'none'; frame-ancestors 'none'; "
            "form-action 'self'; img-src 'self' data:; "
            "script-src 'self'; style-src 'self' 'unsafe-inline'",
        )
        if production and request.is_secure:
            response.headers.setdefault(
                "Strict-Transport-Security",
                "max-age=31536000; includeSubDomains",
            )
        return response

    @app.errorhandler(400)
    def bad_request(error):
        return render_template(
            "errors/error.html",
            status_code=400,
            title="We could not process that request",
            message="Check the information you entered and try again.",
            primary_url=url_for("main.index"),
            primary_label="Return to the home page",
        ), 400

    @app.errorhandler(401)
    def unauthorized(error):
        return render_template(
            "errors/error.html",
            status_code=401,
            title="Please sign in to continue",
            message="Your session may have expired, or this page requires an account.",
            primary_url=url_for("auth.login"),
            primary_label="Sign in",
            secondary_url=url_for("main.index"),
            secondary_label="Return to the home page",
        ), 401

    @app.errorhandler(403)
    def forbidden(error):
        return render_template(
            "errors/error.html",
            status_code=403,
            title="You do not have permission to view this page",
            message="Use an account with the required access, or return to a page available to you.",
            primary_url=url_for("main.index"),
            primary_label="Return to the home page",
        ), 403

    @app.errorhandler(404)
    def not_found(error):
        return render_template(
            "errors/error.html",
            status_code=404,
            title="We could not find that page",
            message="The link may be out of date, or the record may no longer be available.",
            primary_url=url_for("main.index"),
            primary_label="Return to the home page",
        ), 404

    @app.errorhandler(405)
    def method_not_allowed(error):
        return render_template(
            "errors/error.html",
            status_code=405,
            title="That action is not available here",
            message="Use the controls on this page to continue, or return to the home page.",
            primary_url=url_for("main.index"),
            primary_label="Return to the home page",
        ), 405

    @app.errorhandler(429)
    def too_many_requests(error):
        return render_template(
            "errors/error.html",
            status_code=429,
            title="Please wait before trying again",
            message="Too many requests were made in a short time. Wait a moment and try again.",
            primary_url=url_for("main.index"),
            primary_label="Return to the home page",
        ), 429

    @app.errorhandler(500)
    def internal_server_error(error):
        db.session.rollback()
        return render_template(
            "errors/error.html",
            status_code=500,
            title="Something went wrong",
            message="The service could not complete that request. Please try again shortly.",
            primary_url=url_for("main.index"),
            primary_label="Return to the home page",
        ), 500

    from app.models import User

    @login_manager.user_loader
    def load_user(user_id):
        user = db.session.get(User, int(user_id))
        if (
            user
            and user.is_active
            and user.is_approved
            and session.get("_session_version") == user.session_version
        ):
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

        for engine in db.engines.values():
            if engine.dialect.name == "sqlite":
                event.listen(engine, "connect", _enable_sqlite_foreign_keys)

        validate_audit_database(db.engine, db.engines["audit"])

        upgrade_schema(db.engine)
        db.create_all()
        upgrade_schema(db.engine)
        migrate_legacy_audit_log(db.engine, db.engines["audit"])

    return app
