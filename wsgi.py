"""Production WSGI entrypoint for UniCare.

Run this module with a production WSGI server such as Gunicorn; do not run
the Flask development server for a deployed application.
"""

from app import create_app


app = create_app()
