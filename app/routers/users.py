from fastapi import APIRouter, UploadFile, File, HTTPException, Depends
import os
import re
from datetime import datetime
from pydantic import BaseModel
from typing import Optional
import cloudinary
import cloudinary.uploader
import os
from app.services.database import db
from app.services.security import current_user, require_self, oid
from app.services.blocks import blocked_ids
from app.services.security import rate_limit
from app.routers.auth import pwd_context
from app.services.uploads import read_limited

router = APIRouter()

cloudinary.config(
    cloud_name="ctvrnmud",
    api_key="594445623538713",
    api_secret=os.getenv("CLOUDINARY_SECRET", ""),
)


def public(user: dict) -> dict:
    return {
        "_id": str(user["_id"]),
        "name": user.get("name", ""),
        "avatar": user.get("avatar", ""),
        "status_text": user.get("status_text", ""),
    }


class UpdateProfile(BaseModel):
    name: Optional[str] = None
    status_text: Optional[str] = None


@router.get("/profile/{user_id}")
async def get_profile(user_id: str, me: str = Depends(current_user)):
    user = await db.users.find_one({"_id": oid(user_id)})
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    return public(user)


@router.patch("/profile/{user_id}")
async def update_profile(user_id: str, req: UpdateProfile, me: str = Depends(current_user)):
    require_self(user_id, me)
    update = {}
    if req.name:
        update["name"] = req.name
    if req.status_text:
        update["status_text"] = req.status_text
    if update:
        await db.users.update_one({"_id": oid(user_id)}, {"$set": update})
    return {"status": "updated"}


@router.post("/avatar/{user_id}")
async def upload_avatar(user_id: str, file: UploadFile = File(...), me: str = Depends(current_user)):
    require_self(user_id, me)
    contents = await read_limited(file, 5 * 1024 * 1024)
    result = cloudinary.uploader.upload(
        contents,
        folder="talknepal/avatars",
        public_id=f"avatar_{user_id}",
        overwrite=True,
        transformation=[{"width": 300, "height": 300, "crop": "fill", "gravity": "face"}]
    )
    avatar_url = result["secure_url"]
    await db.users.update_one({"_id": oid(user_id)}, {"$set": {"avatar": avatar_url}})
    return {"avatar_url": avatar_url}


@router.get("/search")
async def search_users(name: str = "", me: str = Depends(current_user)):
    if not name or len(name) < 2:
        return {"users": []}
    users = await db.users.find(
        {"name": {"$regex": re.escape(name[:50]), "$options": "i"}, "is_verified": True}
    ).limit(20).to_list(length=20)
    hidden = await blocked_ids(me)
    return {"users": [public(u) for u in users if str(u["_id"]) not in hidden and str(u["_id"]) != me]}


@router.get("/contacts/{user_id}")
async def get_contacts(user_id: str, me: str = Depends(current_user)):
    require_self(user_id, me)
    user = await db.users.find_one({"_id": oid(user_id)})
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    result = []
    hidden = set(user.get("blocked", []))
    for cid in user.get("contacts", []):
        if cid in hidden:
            continue
        c = await db.users.find_one({"_id": oid(cid)})
        if c:
            result.append(public(c))
    return {"contacts": result}


@router.post("/contacts/{user_id}/add/{contact_id}")
async def add_contact(user_id: str, contact_id: str, me: str = Depends(current_user)):
    require_self(user_id, me)
    if not await db.users.find_one({"_id": oid(contact_id)}):
        raise HTTPException(status_code=404, detail="User not found")
    await db.users.update_one(
        {"_id": oid(user_id)},
        {"$addToSet": {"contacts": contact_id}}
    )
    return {"status": "contact added"}


class Report(BaseModel):
    reason: str
    status_id: Optional[str] = None


class DeleteAccount(BaseModel):
    password: str


@router.get("/blocked")
async def list_blocked(me: str = Depends(current_user)):
    user = await db.users.find_one({"_id": oid(me)})
    result = []
    for bid in user.get("blocked", []):
        u = await db.users.find_one({"_id": oid(bid)})
        if u:
            result.append(public(u))
    return {"users": result}


@router.post("/block/{user_id}")
async def block_user(user_id: str, me: str = Depends(current_user)):
    if user_id == me or not await db.users.find_one({"_id": oid(user_id)}):
        raise HTTPException(status_code=400, detail="Cannot block this user")
    await db.users.update_one({"_id": oid(me)}, {"$addToSet": {"blocked": user_id}})
    return {"status": "blocked"}


@router.delete("/block/{user_id}")
async def unblock_user(user_id: str, me: str = Depends(current_user)):
    await db.users.update_one({"_id": oid(me)}, {"$pull": {"blocked": user_id}})
    return {"status": "unblocked"}


@router.post("/report/{user_id}")
async def report_user(user_id: str, req: Report, me: str = Depends(current_user)):
    rate_limit(f"report:{me}", 10, 3600)
    oid(user_id)
    await db.reports.insert_one({
        "reporter": me,
        "reported_user": user_id,
        "status_id": req.status_id,
        "reason": req.reason[:500],
        "created_at": datetime.utcnow(),
        "reviewed": False,
    })
    return {"status": "reported"}


def remove_file(url):
    if url and url.startswith(("/static/media/", "/static/status/")):
        path = os.path.join("static", url.split("/")[2], os.path.basename(url))
        if os.path.exists(path):
            os.remove(path)


@router.delete("/me")
async def delete_account(req: DeleteAccount, me: str = Depends(current_user)):
    rate_limit(f"delete:{me}", 5, 600)
    user = await db.users.find_one({"_id": oid(me)})
    if not pwd_context.verify(req.password, user["password"]):
        raise HTTPException(status_code=403, detail="Wrong password")

    async for m in db.messages.find({"from_user": me}):
        remove_file(m.get("media_url"))
    async for s in db.statuses.find({"user_id": me}):
        remove_file(s.get("media_url"))
    if user.get("avatar"):
        try:
            cloudinary.uploader.destroy(f"talknepal/avatars/avatar_{me}", invalidate=True)
        except Exception as e:
            print(f"avatar delete failed for {me}: {e}")

    await db.messages.delete_many({"$or": [{"from_user": me}, {"to_user": me}]})
    await db.statuses.delete_many({"user_id": me})
    await db.statuses.update_many({}, {"$pull": {"views": me}})
    await db.call_logs.delete_many({"$or": [{"caller_id": me}, {"receiver_id": me}]})
    await db.users.update_many({}, {"$pull": {"contacts": me, "blocked": me}})
    await db.users.delete_one({"_id": oid(me)})
    return {"status": "account deleted"}
