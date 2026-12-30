from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from passlib.context import CryptContext
from datetime import datetime
import secrets, time
from app.services.database import db
from app.services.security import create_token, rate_limit

router = APIRouter()
pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
OTP_SECONDS = 300

otp_store: dict = {}


def send_otp(phone: str, purpose: str):
    rate_limit(f"otp:{phone}", 3, 600)
    code = str(secrets.randbelow(900000) + 100000)
    otp_store[(phone, purpose)] = {"code": code, "expires": time.time() + OTP_SECONDS, "tries": 0}
    # TODO: replace with SMS (Sparrow SMS) before publishing; codes must not be logged
    print(f"[OTP {purpose}] {phone} -> {code}")


def check_otp(phone: str, purpose: str, code: str):
    entry = otp_store.get((phone, purpose))
    if not entry or time.time() > entry["expires"] or entry["tries"] >= 5:
        raise HTTPException(status_code=400, detail="OTP expired, request a new one")
    entry["tries"] += 1
    if not secrets.compare_digest(entry["code"], code.strip()):
        raise HTTPException(status_code=400, detail="Invalid OTP")
    del otp_store[(phone, purpose)]


class SignupRequest(BaseModel):
    name: str
    phone: str
    password: str = Field(min_length=6, max_length=72)


class LoginRequest(BaseModel):
    phone: str
    password: str


class OTPVerify(BaseModel):
    phone: str
    otp: str


@router.post("/signup")
async def signup(req: SignupRequest):
    existing = await db.users.find_one({"phone": req.phone})
    if existing and existing.get("is_verified"):
        raise HTTPException(status_code=400, detail="Phone already registered")

    send_otp(req.phone, "signup")
    fields = {"name": req.name, "password": pwd_context.hash(req.password)}
    if existing:
        await db.users.update_one({"_id": existing["_id"]}, {"$set": fields})
        return {"message": "OTP sent", "user_id": str(existing["_id"])}

    user = {
        **fields,
        "phone": req.phone,
        "avatar": "",
        "status_text": "Hey there! I am using TalkNepal",
        "created_at": datetime.utcnow(),
        "is_verified": False,
    }
    result = await db.users.insert_one(user)
    return {"message": "OTP sent", "user_id": str(result.inserted_id)}


@router.post("/verify-otp")
async def verify_otp(req: OTPVerify):
    user = await db.users.find_one({"phone": req.phone})
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    check_otp(req.phone, "signup", req.otp)
    await db.users.update_one({"phone": req.phone}, {"$set": {"is_verified": True}})
    token = create_token(str(user["_id"]), user.get("token_version", 0))
    return {"token": token, "user_id": str(user["_id"]), "name": user["name"]}


@router.post("/login")
async def login(req: LoginRequest):
    rate_limit(f"login:{req.phone}", 10, 600)
    user = await db.users.find_one({"phone": req.phone})
    if not user or not pwd_context.verify(req.password, user["password"]):
        raise HTTPException(status_code=401, detail="Wrong phone or password")

    if not user.get("is_verified"):
        raise HTTPException(status_code=403, detail="Phone not verified!")

    token = create_token(str(user["_id"]), user.get("token_version", 0))
    return {
        "token": token,
        "user_id": str(user["_id"]),
        "name": user["name"],
        "avatar": user.get("avatar", ""),
    }


@router.post("/resend-otp")
async def resend_otp(phone: str):
    user = await db.users.find_one({"phone": phone})
    if not user or user.get("is_verified"):
        raise HTTPException(status_code=400, detail="Nothing to verify")
    send_otp(phone, "signup")
    return {"message": "OTP resent"}


class ForgotPasswordRequest(BaseModel):
    phone: str


class ResetPasswordRequest(BaseModel):
    phone: str
    otp: str
    new_password: str = Field(min_length=6, max_length=72)


@router.post("/forgot-password")
async def forgot_password(req: ForgotPasswordRequest):
    user = await db.users.find_one({"phone": req.phone})
    if not user:
        raise HTTPException(status_code=404, detail="Phone number registered xaina!")
    send_otp(req.phone, "reset")
    return {"message": "OTP sent!"}


@router.post("/reset-password")
async def reset_password(req: ResetPasswordRequest):
    check_otp(req.phone, "reset", req.otp)
    await db.users.update_one(
        {"phone": req.phone},
        {
            "$set": {"password": pwd_context.hash(req.new_password), "is_verified": True},
            "$inc": {"token_version": 1},  # logs out every old session
        }
    )
    return {"message": "Password reset completed!"}
