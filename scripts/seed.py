import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import create_app, db
from app.models import User


app = create_app()

with app.app_context():
    db.create_all()

    accounts = [
        ("admin", "System Administrator", "admin@unicare.local", "administrator",
         "UniCareAdmin123!", None, None),
        ("staff", "Alex Morgan", "staff@unicare.local", "staff",
         "UniCareStaff123!", None, None),
        ("student", "Puja Silwal", "puja.silwal@leedstrinity.ac.uk", "student",
         "UniCareStudent123!", "U100001", "Computer Science"),
    ]

    for username, name, email, role, password, student_id, course in accounts:
        user = User.query.filter_by(username=username).first()
        if not user:
            user = User(username=username, full_name=name, email=email, role=role,
                        student_id=student_id, course=course)
            user.set_password(password)
            db.session.add(user)
        else:
            user.full_name = name
            user.email = email
            if student_id is not None:
                user.student_id = student_id
            if course is not None:
                user.course = course
    db.session.commit()
    print("Seed accounts created:")
    print("  administrator: admin / UniCareAdmin123!")
    print("  staff: staff / UniCareStaff123!")
    print("  student: student / UniCareStudent123!")
    print("  Change these passwords after first use.")
