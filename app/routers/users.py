from fastapi import APIRouter, UploadFile, File, HTTPException
from pydantic import BaseModel
from typing import Optional
import cloudinary
import cloudinary.uploader
import os
from app.services.database import db
from bson import ObjectId

router = APIRouter()

cloudinary.config(
    cloud_name="ctvrnmud",
    api_key="594445623538713",
    api_secret=os.getenv("CLOUDINARY_SECRET", ""),
)


class UpdateProfile(BaseModel):
    name: Optional[str] = None
    status_text: Optional[str] = None


@router.get("/profile/{user_id}")
async def get_profile(user_id: str):
    user = await db.users.find_one({"_id": ObjectId(user_id)})
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    user["_id"] = str(user["_id"])
    user.pop("password", None)
    user.pop("phone", None)
    return user


@router.patch("/profile/{user_id}")
async def update_profile(user_id: str, req: UpdateProfile):
    update = {}
    if req.name:
        update["name"] = req.name
    if req.status_text:
        update["status_text"] = req.status_text
    await db.users.update_one({"_id": ObjectId(user_id)}, {"$set": update})
    return {"status": "updated"}


@router.post("/avatar/{user_id}")
async def upload_avatar(user_id: str, file: UploadFile = File(...)):
    contents = await file.read()
    result = cloudinary.uploader.upload(
        contents,
        folder="talknepal/avatars",
        public_id=f"avatar_{user_id}",
        overwrite=True,
        transformation=[{"width": 300, "height": 300, "crop": "fill", "gravity": "face"}]
    )
    avatar_url = result["secure_url"]
    await db.users.update_one({"_id": ObjectId(user_id)}, {"$set": {"avatar": avatar_url}})
    return {"avatar_url": avatar_url}


@router.get("/search")
async def search_users(name: str = ""):
    if not name or len(name) < 2:
        return {"users": []}
    users = await db.users.find(
        {"name": {"$regex": name, "$options": "i"}}
    ).limit(20).to_list(length=20)
    for u in users:
        u["_id"] = str(u["_id"])
        u.pop("password", None)
        u.pop("phone", None)
    return {"users": users}


@router.get("/contacts/{user_id}")
async def get_contacts(user_id: str):
    user = await db.users.find_one({"_id": ObjectId(user_id)})
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    contacts = user.get("contacts", [])
    result = []
    for cid in contacts:
        c = await db.users.find_one({"_id": ObjectId(cid)})
        if c:
            c["_id"] = str(c["_id"])
            c.pop("password", None)
            c.pop("phone", None)
            result.append(c)
    return {"contacts": result}


@router.post("/contacts/{user_id}/add/{contact_id}")
async def add_contact(user_id: str, contact_id: str):
    await db.users.update_one(
        {"_id": ObjectId(user_id)},
        {"$addToSet": {"contacts": contact_id}}
    )
    return {"status": "contact added"}