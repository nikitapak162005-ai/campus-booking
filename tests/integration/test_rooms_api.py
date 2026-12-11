from tests.integration.conftest import book, booking_body, room_by_name, slot


def names(response):
    return sorted(r["name"] for r in response.json())


def test_search_by_capacity_and_equipment(client, student):
    r = client.get("/api/v1/rooms", params={"min_capacity": 20, "equipment": ["projector"]}, headers=student)
    assert r.status_code == 200
    assert names(r) == ["101", "Aula", "B201"]
    r = client.get("/api/v1/rooms", params={"equipment": ["projector", "pc"]}, headers=student)
    assert names(r) == ["B201"]


def test_search_by_building(client, student):
    buildings = {b["name"]: b["id"] for b in client.get("/api/v1/buildings", headers=student).json()}
    r = client.get("/api/v1/rooms", params={"building_id": buildings["IT Block"]}, headers=student)
    assert names(r) == ["B201", "B202", "Meeting Room"]


def test_room_list_is_cached(client, student):
    first = client.get("/api/v1/rooms", headers=student)
    second = client.get("/api/v1/rooms", headers=student)
    assert first.headers["X-Cache"] == "MISS" and second.headers["X-Cache"] == "HIT"
    assert first.json() == second.json()


def test_free_time_filter_hides_booked_rooms(client, student):
    room = room_by_name("101")
    assert book(client, student, booking_body(room, hour=10, minutes=60)).status_code == 201
    start, end = slot(hour=10, minute=30, minutes=60)
    r = client.get("/api/v1/rooms", params={"free_from": start, "free_to": end}, headers=student)
    assert "101" not in names(r) and "102" in names(r)
    start, end = slot(hour=11, minutes=60)  # right after the booking: free again
    r = client.get("/api/v1/rooms", params={"free_from": start, "free_to": end}, headers=student)
    assert "101" in names(r)


def test_free_filter_needs_both_ends(client, student):
    start, _ = slot()
    r = client.get("/api/v1/rooms", params={"free_from": start}, headers=student)
    assert r.status_code == 400


def test_schedule_shows_busy_slots_only(client, student, other_student, room_id):
    book(client, student, booking_body(room_id, hour=10, minutes=90))
    start, _ = slot()
    r = client.get(f"/api/v1/rooms/{room_id}/schedule", params={"date": start[:10]}, headers=other_student)
    assert r.status_code == 200
    busy = r.json()["busy"]
    assert len(busy) == 1 and set(busy[0]) == {"starts_at", "ends_at"}  # no titles or names of other students


def test_unknown_room_404(client, student):
    assert client.get("/api/v1/rooms/9999", headers=student).status_code == 404


def test_admin_creates_room_and_cache_is_invalidated(client, admin, student):
    client.get("/api/v1/rooms", headers=student)  # fill the cache
    building = client.get("/api/v1/buildings", headers=admin).json()[0]["id"]
    r = client.post("/api/v1/rooms", json={"building_id": building, "name": "Lab 7", "capacity": 16,
                                           "equipment": ["PC", " projector "]}, headers=admin)
    assert r.status_code == 201 and r.json()["equipment"] == ["pc", "projector"]
    after = client.get("/api/v1/rooms", headers=student)
    assert after.headers["X-Cache"] == "MISS" and "Lab 7" in names(after)


def test_duplicate_room_name_in_building(client, admin):
    building = client.get("/api/v1/buildings", headers=admin).json()
    main = next(b["id"] for b in building if b["name"] == "Main Building")
    r = client.post("/api/v1/rooms", json={"building_id": main, "name": "101", "capacity": 10}, headers=admin)
    assert r.status_code == 409


def test_student_cannot_manage_rooms(client, student):
    r = client.post("/api/v1/rooms", json={"building_id": 1, "name": "X", "capacity": 10}, headers=student)
    assert r.status_code == 403
    assert client.patch("/api/v1/rooms/1", json={"capacity": 5}, headers=student).status_code == 403


def test_admin_updates_capacity_and_equipment(client, admin, room_id):
    r = client.patch(f"/api/v1/rooms/{room_id}", json={"capacity": 40, "equipment": ["tv screen"]}, headers=admin)
    assert r.status_code == 200 and r.json()["capacity"] == 40 and r.json()["equipment"] == ["tv screen"]


def test_taking_room_out_of_service_cancels_upcoming_bookings(client, admin, student, room_id):
    booking = book(client, student, booking_body(room_id)).json()
    r = client.patch(f"/api/v1/rooms/{room_id}", json={"is_active": False}, headers=admin)
    assert r.status_code == 200 and r.headers["X-Bookings-Cancelled"] == "1"
    assert client.get(f"/api/v1/bookings/{booking['id']}", headers=student).json()["status"] == "CANCELLED"
    assert "101" not in names(client.get("/api/v1/rooms", headers=student))
    assert book(client, student, booking_body(room_id, days=2)).status_code == 404
