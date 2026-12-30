import os
import time
from datetime import datetime, timedelta, timezone

from bson import ObjectId
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jose import JWTError, jwt

from app.services import database

SECRET_KEY = os.getenv("SECRET_KEY", "")
if len(SECRET_KEY) < 32 or "change" in SECRET_KEY.lower():
    raise RuntimeError("Set SECRET_KEY to a random value of at least 32 characters")

ALGORITHM = "HS256"
TOKEN_DAYS = 30
_bearer = HTTPBearer(auto_error=False)
_hits: dict = {}


def create_token(user_id: str, version: int = 0) -> str:
    expire = datetime.now(timezone.utc) + timedelta(days=TOKEN_DAYS)
    return jwt.encode({"sub": user_id, "v": version, "exp": expire}, SECRET_KEY, algorithm=ALGORITHM)


async def read_token(token: str):
    """User id if the token is valid, the account exists and the token was not revoked."""
    try:
        data = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
    except (JWTError, AttributeError):
        return None
    user_id = data.get("sub")
    if not user_id or not ObjectId.is_valid(user_id):
        return None
    user = await database.db.users.find_one({"_id": ObjectId(user_id)})
    if not user or user.get("token_version", 0) != data.get("v", 0):
        return None
    return user_id


async def current_user(cred: HTTPAuthorizationCredentials = Depends(_bearer)) -> str:
    user_id = await read_token(cred.credentials) if cred else None
    if not user_id:
        raise HTTPException(status_code=401, detail="Please login again")
    return user_id


def require_self(claimed: str, me: str):
    if claimed != me:
        raise HTTPException(status_code=403, detail="Not allowed")


def oid(value: str) -> ObjectId:
    if not ObjectId.is_valid(value):
        raise HTTPException(status_code=400, detail="Invalid id")
    return ObjectId(value)


def rate_limit(key: str, limit: int, seconds: int):
    now = time.time()
    recent = [t for t in _hits.get(key, []) if now - t < seconds]
    if len(recent) >= limit:
        raise HTTPException(status_code=429, detail="Too many attempts, try later")
    recent.append(now)
    _hits[key] = recent
