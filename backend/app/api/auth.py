import asyncio
from datetime import datetime, timedelta, timezone
from typing import Annotated, Literal

import jwt
from fastapi import APIRouter, Cookie, Depends, HTTPException, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pwdlib import PasswordHash
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.config import settings
from app.db.models import User
from app.db.session import Session

router = APIRouter(prefix="/api/auth", tags=["Authentication"])
passwords = PasswordHash.recommended()
bearer = HTTPBearer(auto_error=False)


class Login(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=200)


class Signup(Login):
    bank: Literal["BCB", "DOEL", "NEON", "OHB", "SKY"]
    password: str = Field(min_length=12, max_length=200)


def public_user(user):
    return {"id": user.id, "email": user.email, "role": user.role, "bank": user.bank, "status": user.status}


async def current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    golden_session: str | None = Cookie(default=None),
):
    token = credentials.credentials if credentials else golden_session
    if not token:
        raise HTTPException(401, "Sign in required")
    try:
        data = jwt.decode(
            token,
            settings().jwt_secret.get_secret_value(),
            algorithms=["HS256"],
            options={"require": ["sub", "exp", "iat"]},
        )
    except jwt.PyJWTError:
        raise HTTPException(401, "Session expired")
    async with Session() as db:
        user = await db.get(User, data["sub"])
        if not user:
            raise HTTPException(401, "User no longer exists")
        return user


async def require_admin(user=Depends(current_user)):
    if user.role != "ADMIN" or user.status != "APPROVED":
        raise HTTPException(403, "Administrator access required")
    return user


async def require_approved_bank(user=Depends(current_user)):
    if user.role != "OFFICER" or user.status != "APPROVED":
        raise HTTPException(403, "Approved bank officer access required")
    return user


@router.post("/login")
async def login(body: Login, response: Response):
    async with Session() as db:
        user = await db.scalar(select(User).where(User.email == body.email.lower().strip()))
    if not user or not await asyncio.to_thread(passwords.verify, body.password, user.password_hash):
        raise HTTPException(401, "Invalid email or password")
    now = datetime.now(timezone.utc)
    token = jwt.encode(
        {"sub": user.id, "iat": now, "exp": now + timedelta(hours=8)},
        settings().jwt_secret.get_secret_value(),
        algorithm="HS256",
    )
    response.set_cookie("golden_session", token, httponly=True, samesite="strict", max_age=28800)
    return {"user": public_user(user)}


@router.post("/logout")
async def logout(response: Response):
    response.delete_cookie("golden_session")
    return {"ok": True}


@router.get("/me")
async def me(user=Depends(current_user)):
    return public_user(user)


@router.post("/signup", status_code=201)
async def signup(body: Signup):
    async with Session.begin() as db:
        user = User(
            email=body.email.lower().strip(),
            password_hash=await asyncio.to_thread(passwords.hash, body.password),
            bank=body.bank,
            role="OFFICER",
            status="PENDING",
        )
        db.add(user)
        try:
            await db.flush()
        except IntegrityError:
            raise HTTPException(409, "An account already exists for this email")
        return public_user(user)


async def seed():
    s = settings()
    async with Session.begin() as db:
        for email, password, role, bank in [
            (s.admin_email, s.admin_password, "ADMIN", None),
            (s.bcb_email, s.bcb_password, "OFFICER", "BCB"),
            (s.neon_email, s.neon_password, "OFFICER", "NEON"),
        ]:
            existing = await db.scalar(select(User).where(User.email == email.lower()))
            if password.get_secret_value() and not existing:
                db.add(
                    User(
                        email=email.lower(),
                        password_hash=await asyncio.to_thread(passwords.hash, password.get_secret_value()),
                        role=role,
                        bank=bank,
                        status="APPROVED",
                    )
                )
            elif (
                password.get_secret_value()
                and existing
                and not await asyncio.to_thread(
                    passwords.verify, password.get_secret_value(), existing.password_hash
                )
            ):
                existing.password_hash = await asyncio.to_thread(passwords.hash, password.get_secret_value())
