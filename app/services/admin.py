"""Module 4 - administration: audit log and usage statistics."""

from datetime import datetime, time, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import AuditLog, Booking, Building, Room, User
from app.rules import CAMPUS_TZ
from app.schemas import AuditOut, StatsOut


def audit_log(db: Session, action: str | None, limit: int) -> list[AuditOut]:
    with db.begin():
        q = select(AuditLog)
        if action:
            q = q.where(AuditLog.action == action)
        return [AuditOut.model_validate(r) for r in db.scalars(q.order_by(AuditLog.id.desc()).limit(limit))]


def stats(db: Session) -> StatsOut:
    now = datetime.now(timezone.utc)
    today = datetime.combine(now.astimezone(CAMPUS_TZ).date(), time.min, tzinfo=CAMPUS_TZ)
    with db.begin():
        busiest = db.execute(
            select(Building.name, Room.name, func.count(Booking.id).label("n"))
            .join(Room, Room.building_id == Building.id).join(Booking, Booking.room_id == Room.id)
            .where(Booking.status == "ACTIVE", Booking.starts_at >= now - timedelta(days=30))
            .group_by(Building.name, Room.name).order_by(func.count(Booking.id).desc()).limit(5)).all()
        return StatsOut(
            users=db.scalar(select(func.count(User.id))),
            rooms_active=db.scalar(select(func.count(Room.id)).where(Room.is_active)),
            bookings_upcoming=db.scalar(select(func.count(Booking.id))
                                        .where(Booking.status == "ACTIVE", Booking.starts_at > now)),
            bookings_created_today=db.scalar(select(func.count(Booking.id)).where(Booking.created_at >= today)),
            busiest_rooms=[{"room": f"{b} {r}", "bookings": n} for b, r, n in busiest],
        )
