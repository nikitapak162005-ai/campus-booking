from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import User
from app.routers.common import ERRORS
from app.schemas import LoginIn, RegisterIn, TokenOut, UserOut
from app.security import get_current_user
from app.services import auth

router = APIRouter(tags=["auth"], responses=ERRORS)


@router.post("/auth/register", response_model=UserOut, status_code=201, summary="FR1: register a student account")
def register(body: RegisterIn, db: Session = Depends(get_session)):
    return auth.register(db, body.email, body.password, body.full_name)


@router.post("/auth/login", response_model=TokenOut, summary="FR2: log in, get a JWT (rate-limited)")
def login(body: LoginIn, request: Request, db: Session = Depends(get_session)):
    ip = request.headers.get("x-real-ip") or (request.client.host if request.client else "unknown")
    return auth.login(db, body.email, body.password, ip)


@router.get("/users/me", response_model=UserOut, summary="Current user")
def me(user: User = Depends(get_current_user)):
    return UserOut.model_validate(user)
