from getpass import getpass
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import create_app, db
from app.models import User


def _prompt_password(username):
    while True:
        password = getpass(f"Set a password for {username} (at least 12 characters): ")
        if len(password) < 12:
            print("Use at least 12 characters.")
            continue
        confirmation = getpass("Confirm password: ")
        if password != confirmation:
            print("Passwords do not match.")
            continue
        return password


app = create_app()

with app.app_context():
    db.create_all()

    accounts = [
        (
            "admin",
            "Demo",
            "Administrator",
            "admin@example.test",
            "administrator",
            None,
            None,
        ),
        ("staff", "Demo", "Staff", "staff@example.test", "staff", None, None),
        (
            "student",
            "Demo",
            "Student",
            "student@example.test",
            "student",
            "DEMO1001",
            "Computer Science",
        ),
    ]

    created_accounts = []
    for username, first_name, surname, email, role, student_id, course in accounts:
        user = User.query.filter_by(username=username).first()
        if not user:
            user = User(
                username=username,
                first_name=first_name,
                surname=surname,
                email=email,
                role=role,
                student_id=student_id,
                course=course,
            )
            user.set_password(_prompt_password(username))
            db.session.add(user)
            created_accounts.append(username)
    db.session.commit()
    if created_accounts:
        print("Created demo accounts: " + ", ".join(created_accounts))
    else:
        print("Demo accounts already exist; no changes were made.")
