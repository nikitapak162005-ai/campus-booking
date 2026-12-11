"""Module 2 - room catalogue: buildings, rooms, equipment, room schedule.

Room data changes rarely and is read on every search, so the list of active rooms is
cached in Redis for 30 s (cache-aside). Admin changes invalidate the cache immediately.
Availability ("free between 10:00 and 12:00") is NOT cached - it is always read from PostgreSQL.
"""

from datetime import date, datetime, time, timedelta

from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app import cache
from app.config import get_settings
from app.errors import Conflict, NotFound
from app.models import Booking, Building, Equipment, Room, RoomEquipment, User
from app.rules import CAMPUS_TZ
from app.schemas import BuildingOut, BusySlot, RoomCreateIn, RoomOut, RoomUpdateIn, ScheduleOut
from app.services.audit import audit


def room_out(room: Room) -> RoomOut:
    return RoomOut(id=room.id, building_id=room.building_id, building=room.building.name, name=room.name,
                   capacity=room.capacity, is_active=room.is_active, equipment=[e.name for e in room.equipment])


def list_buildings(db: Session) -> list[BuildingOut]:
    with db.begin():
        return [BuildingOut.model_validate(b) for b in db.scalars(select(Building).order_by(Building.name))]


def _active_rooms(db: Session) -> tuple[list[dict], bool]:
    """All active rooms, from Redis if cached. Returns (rooms, served_from_cache)."""
    cached = cache.get_json("active")
    if cached is not None:
        return cached, True
    with db.begin():
        rooms = db.scalars(select(Room).where(Room.is_active)
                           .options(selectinload(Room.building), selectinload(Room.equipment))
                           .order_by(Room.building_id, Room.name)).all()
        data = [room_out(r).model_dump() for r in rooms]
    cache.set_json("active", data, get_settings().rooms_cache_ttl_s)
    return data, False


def search_rooms(db: Session, building_id: int | None, min_capacity: int | None, equipment: list[str],
                 free_from: datetime | None, free_to: datetime | None) -> tuple[list[RoomOut], bool]:
    rooms, from_cache = _active_rooms(db)
    wanted = {e.lower() for e in equipment}
    rooms = [r for r in rooms
             if (building_id is None or r["building_id"] == building_id)
             and (min_capacity is None or r["capacity"] >= min_capacity)
             and wanted <= {e.lower() for e in r["equipment"]}]
    if free_from and free_to:
        with db.begin():
            busy = set(db.scalars(select(Booking.room_id).where(
                Booking.status == "ACTIVE", Booking.starts_at < free_to, Booking.ends_at > free_from)))
        rooms = [r for r in rooms if r["id"] not in busy]
    return [RoomOut(**r) for r in rooms], from_cache


def get_room(db: Session, room_id: int) -> RoomOut:
    with db.begin():
        room = db.get(Room, room_id)
        if room is None:
            raise NotFound("room not found")
        return room_out(room)


def schedule(db: Session, room_id: int, day: date) -> ScheduleOut:
    start = datetime.combine(day, time.min, tzinfo=CAMPUS_TZ)
    end = start + timedelta(days=1)
    with db.begin():
        if db.get(Room, room_id) is None:
            raise NotFound("room not found")
        rows = db.execute(select(Booking.starts_at, Booking.ends_at)
                          .where(Booking.room_id == room_id, Booking.status == "ACTIVE",
                                 Booking.starts_at < end, Booking.ends_at > start)
                          .order_by(Booking.starts_at)).all()
    return ScheduleOut(room_id=room_id, date=day, busy=[BusySlot(starts_at=s, ends_at=e) for s, e in rows])


# ---------------------------------------------------------------- admin operations


def _set_equipment(db: Session, room: Room, names: list[str]) -> None:
    db.execute(delete(RoomEquipment).where(RoomEquipment.room_id == room.id))
    for name in sorted({n.strip().lower() for n in names if n.strip()}):
        item = db.scalar(select(Equipment).where(Equipment.name == name))
        if item is None:
            item = Equipment(name=name)
            db.add(item)
            db.flush()
        db.add(RoomEquipment(room_id=room.id, equipment_id=item.id))
    db.flush()
    db.expire(room, ["equipment"])


def create_room(db: Session, admin: User, data: RoomCreateIn) -> RoomOut:
    try:
        with db.begin():
            if db.get(Building, data.building_id) is None:
                raise NotFound("building not found")
            room = Room(building_id=data.building_id, name=data.name, capacity=data.capacity)
            db.add(room)
            db.flush()
            _set_equipment(db, room, data.equipment)
            audit(db, admin.id, "room.create", room.id, name=data.name)
            out = room_out(room)
    except IntegrityError as e:
        raise Conflict("a room with this name already exists in the building") from e
    cache.invalidate_rooms()
    return out


def update_room(db: Session, admin: User, room_id: int, data: RoomUpdateIn) -> tuple[RoomOut, int]:
    """Returns (room, number of upcoming bookings cancelled because the room was deactivated)."""
    cancelled = 0
    with db.begin():
        room = db.scalar(select(Room).where(Room.id == room_id).with_for_update())
        if room is None:
            raise NotFound("room not found")
        if data.capacity is not None:
            room.capacity = data.capacity
        if data.equipment is not None:
            _set_equipment(db, room, data.equipment)
        if data.is_active is False and room.is_active:
            now = datetime.now(CAMPUS_TZ)
            cancelled = db.execute(update(Booking)
                                   .where(Booking.room_id == room.id, Booking.status == "ACTIVE",
                                          Booking.starts_at > now)
                                   .values(status="CANCELLED", cancelled_at=now)).rowcount
        if data.is_active is not None:
            room.is_active = data.is_active
        audit(db, admin.id, "room.update", room.id, **data.model_dump(exclude_none=True), bookings_cancelled=cancelled)
        db.flush()
        out = room_out(room)
    cache.invalidate_rooms()
    return out, cancelled
