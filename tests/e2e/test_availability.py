from concurrent.futures import ThreadPoolExecutor
from math import ceil
from statistics import median
from time import perf_counter
from urllib.request import Request, urlopen

import pytest

from app import db
from app.models import SupportCase, User


@pytest.mark.availability
def test_authenticated_case_dashboard_remains_available_under_bounded_load(
    live_app, live_server
):
    request_count = 25
    worker_count = 5
    case_count = 50

    with live_app.app_context():
        student = User.query.filter_by(username="e2e-student").one()
        administrator = User.query.filter_by(username="e2e-admin").one()
        administrator_id = administrator.id
        administrator_session_version = administrator.session_version
        db.session.add_all(
            SupportCase(
                student_id=student.id,
                category="Academic",
                description=f"Synthetic availability test case {index} details.",
                status="New",
            )
            for index in range(case_count)
        )
        db.session.commit()

    with live_app.test_client() as client:
        with client.session_transaction() as session:
            session["_user_id"] = str(administrator_id)
            session["_fresh"] = True
            session["_session_version"] = administrator_session_version
        cookie = client.get_cookie(live_app.config["SESSION_COOKIE_NAME"]).value

    def request_homepage(_):
        started = perf_counter()
        request = Request(
            f"{live_server}/dashboard",
            headers={"Cookie": f"{live_app.config['SESSION_COOKIE_NAME']}={cookie}"},
        )
        with urlopen(request, timeout=5) as response:
            body = response.read()
            assert f"{case_count} cases found.".encode() in body
            return response.status, perf_counter() - started

    with ThreadPoolExecutor(max_workers=worker_count) as executor:
        results = list(executor.map(request_homepage, range(request_count)))

    statuses = [status for status, _ in results]
    latencies = sorted(duration for _, duration in results)
    p95_index = ceil(0.95 * len(latencies)) - 1
    print(
        "Bounded local availability: "
        f"requests={request_count}, workers={worker_count}, cases={case_count}, "
        f"status={statuses[0]}, p50={median(latencies) * 1000:.1f}ms, "
        f"p95={latencies[p95_index] * 1000:.1f}ms, "
        f"max={latencies[-1] * 1000:.1f}ms"
    )
    assert statuses == [200] * request_count
