"""Demo data. Safe to run many times: it only inserts what is missing.

    python -m app.seed
"""

from sqlalchemy import select

from app import db
from app.config import get_settings
from app.models import Building, Equipment, Room, RoomEquipment, User
from app.security import hash_password

BUILDINGS = [
    ("Main Building", "Campus, block A"),
    ("IT Block", "Campus, block B"),
]
ROOMS = [  # building, name, capacity, equipment
    ("Main Building", "101", 30, ["projector", "whiteboard"]),
    ("Main Building", "102", 30, ["whiteboard"]),
    ("Main Building", "Aula", 200, ["projector", "microphone", "sound system"]),
    ("IT Block", "B201", 24, ["projector", "pc", "whiteboard"]),
    ("IT Block", "B202", 24, ["pc"]),
    ("IT Block", "Meeting Room", 8, ["tv screen", "whiteboard"]),
]
STUDENTS = [
    ("aigerim@campus.example.com", "Aigerim Seitkali"),
    ("daniyar@campus.example.com", "Daniyar Omarov"),
]
STUDENT_PASSWORD = "Student#2026"


def seed() -> None:
    s = get_settings()
    with db.SessionLocal() as session, session.begin():
        if not session.scalar(select(User.id).where(User.email == s.admin_email)):
            session.add(User(email=s.admin_email, password_hash=hash_password(s.admin_password),
                             full_name="Campus Administrator", role="admin"))
        for email, name in STUDENTS:
            if not session.scalar(select(User.id).where(User.email == email)):
                session.add(User(email=email, password_hash=hash_password(STUDENT_PASSWORD), full_name=name))

        buildings = {}
        for name, address in BUILDINGS:
            b = session.scalar(select(Building).where(Building.name == name))
            if b is None:
                b = Building(name=name, address=address)
                session.add(b)
                session.flush()
            buildings[name] = b

        for building, name, capacity, equipment in ROOMS:
            room = session.scalar(select(Room).where(Room.building_id == buildings[building].id, Room.name == name))
            if room is not None:
                continue
            room = Room(building_id=buildings[building].id, name=name, capacity=capacity)
            session.add(room)
            session.flush()
            for item_name in equipment:
                item = session.scalar(select(Equipment).where(Equipment.name == item_name))
                if item is None:
                    item = Equipment(name=item_name)
                    session.add(item)
                    session.flush()
                session.add(RoomEquipment(room_id=room.id, equipment_id=item.id))
    print("seed: done")


if __name__ == "__main__":
    seed()
