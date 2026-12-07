import os

from app import create_app

app = create_app()


if __name__ == "__main__":
    if os.environ.get("APP_ENV", os.environ.get("FLASK_ENV", "development")) == "production":
        raise RuntimeError(
            "Do not use Flask's development server in production. "
            "Start the WSGI entrypoint with the configured production server."
        )
    app.run(debug=False)
