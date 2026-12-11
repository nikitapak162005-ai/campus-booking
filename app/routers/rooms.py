from datetime import date, datetime

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session

from app.db import get_session
from app.errors import DomainError
from app.models import User
from app.routers.common import ERRORS
from app.schemas import BuildingOut, RoomCreateIn, RoomOut, RoomUpdateIn, ScheduleOut
from app.security import get_current_user, require_admin
from app.services import rooms

router = APIRouter(tags=["rooms"], responses=ERRORS)


@router.get("/buildings", response_model=list[BuildingOut], summary="List campus buildings")
def buildings(_: User = Depends(get_current_user), db: Session = Depends(get_session)):
    return rooms.list_buildings(db)


@router.get("/rooms", response_model=list[RoomOut],
            summary="FR3: search rooms by building, capacity, equipment and free time (cached catalogue)")
def search(response: Response,
           building_id: int | None = Query(None, gt=0),
           min_capacity: int | None = Query(None, ge=1, le=1000),
           equipment: list[str] = Query([], max_length=10, description="e.g. equipment=projector&equipment=pc"),
           free_from: datetime | None = Query(None, description="with free_to: only rooms free in this window"),
           free_to: datetime | None = None,
           _: User = Depends(get_current_user), db: Session = Depends(get_session)):
    if (free_from is None) != (free_to is None):
        raise DomainError("give both free_from and free_to, or neither")
    if free_from and free_to and free_to <= free_from:
        raise DomainError("free_to must be after free_from")
    result, from_cache = rooms.search_rooms(db, building_id, min_capacity, equipment, free_from, free_to)
    response.headers["X-Cache"] = "HIT" if from_cache else "MISS"
    return result


@router.get("/rooms/{room_id}", response_model=RoomOut, summary="Room details")
def get_room(room_id: int, _: User = Depends(get_current_user), db: Session = Depends(get_session)):
    return rooms.get_room(db, room_id)


@router.get("/rooms/{room_id}/schedule", response_model=ScheduleOut, summary="FR4: busy time slots of a room on a day")
def schedule(room_id: int, day: date = Query(..., alias="date"), _: User = Depends(get_current_user),
             db: Session = Depends(get_session)):
    return rooms.schedule(db, room_id, day)


@router.post("/rooms", response_model=RoomOut, status_code=201, summary="FR8 (admin): add a room")
def create_room(body: RoomCreateIn, admin: User = Depends(require_admin), db: Session = Depends(get_session)):
    return rooms.create_room(db, admin, body)


@router.patch("/rooms/{room_id}", response_model=RoomOut,
              summary="FR9 (admin): change capacity/equipment or take a room out of service")
def update_room(room_id: int, body: RoomUpdateIn, response: Response, admin: User = Depends(require_admin),
                db: Session = Depends(get_session)):
    room, cancelled = rooms.update_room(db, admin, room_id, body)
    response.headers["X-Bookings-Cancelled"] = str(cancelled)
    return room
