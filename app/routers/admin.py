from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import User
from app.routers.common import ERRORS
from app.schemas import AuditOut, StatsOut
from app.security import require_admin
from app.services import admin

router = APIRouter(prefix="/admin", tags=["admin"], responses=ERRORS)


@router.get("/audit-log", response_model=list[AuditOut], summary="FR11 (admin): audit trail of all changes")
def audit_log(action: str | None = Query(None, max_length=64), limit: int = Query(100, ge=1, le=500),
              _: User = Depends(require_admin), db: Session = Depends(get_session)):
    return admin.audit_log(db, action, limit)


@router.get("/stats", response_model=StatsOut, summary="FR12 (admin): usage statistics")
def stats(_: User = Depends(require_admin), db: Session = Depends(get_session)):
    return admin.stats(db)
