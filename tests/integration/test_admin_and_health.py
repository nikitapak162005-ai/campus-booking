from tests.integration.conftest import book, booking_body


def test_audit_log_records_changes(client, admin, student, room_id):
    b = book(client, student, booking_body(room_id)).json()
    client.post(f"/api/v1/bookings/{b['id']}/cancel", headers=student)
    log = client.get("/api/v1/admin/audit-log", headers=admin).json()
    actions = [e["action"] for e in log]
    assert actions[:2] == ["booking.cancel", "booking.create"]
    only = client.get("/api/v1/admin/audit-log", params={"action": "booking.create"}, headers=admin).json()
    assert {e["action"] for e in only} == {"booking.create"}


def test_stats(client, admin, student, room_id):
    book(client, student, booking_body(room_id))
    s = client.get("/api/v1/admin/stats", headers=admin).json()
    assert s["users"] == 3 and s["rooms_active"] == 6
    assert s["bookings_upcoming"] == 1 and s["bookings_created_today"] == 1
    assert s["busiest_rooms"] == [{"room": "Main Building 101", "bookings": 1}]


def test_admin_endpoints_forbidden_for_students(client, student):
    assert client.get("/api/v1/admin/stats", headers=student).status_code == 403
    assert client.get("/api/v1/admin/audit-log", headers=student).status_code == 403


def test_health_endpoints(client):
    live = client.get("/health/live")
    assert live.status_code == 200 and "X-Instance" in live.headers
    ready = client.get("/health/ready")
    assert ready.status_code == 200 and ready.json()["database"] == "ok"
