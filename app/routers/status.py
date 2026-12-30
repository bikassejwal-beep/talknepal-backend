from fastapi import APIRouter, UploadFile, File, Depends, HTTPException
from pydantic import BaseModel
from datetime import datetime, timedelta
from typing import Optional
import os
from app.services.database import db
from app.services.security import current_user, require_self, oid
from app.services.blocks import blocked_ids
from app.services.uploads import save_upload, IMAGE_EXT, VIDEO_EXT

router = APIRouter()
UPLOAD_DIR = "static/status"
os.makedirs(UPLOAD_DIR, exist_ok=True)


class TextStatus(BaseModel):
    user_id: str
    text: str
    bg_color: str = "#6c63ff"
    font_style: str = "normal"


@router.post("/text")
async def post_text_status(req: TextStatus, me: str = Depends(current_user)):
    require_self(req.user_id, me)
    status = {
        "user_id": req.user_id,
        "type": "text",
        "content": req.text,
        "bg_color": req.bg_color,
        "font_style": req.font_style,
        "views": [],
        "created_at": datetime.utcnow(),
        "expires_at": datetime.utcnow() + timedelta(hours=24),
    }
    result = await db.statuses.insert_one(status)
    return {"status_id": str(result.inserted_id)}


@router.post("/media")
async def post_media_status(user_id: str, file: UploadFile = File(...), caption: Optional[str] = "", me: str = Depends(current_user)):
    require_self(user_id, me)
    filename, ext = await save_upload(file, UPLOAD_DIR, IMAGE_EXT | VIDEO_EXT)
    media_type = "video" if ext in VIDEO_EXT else "image"

    status = {
        "user_id": user_id,
        "type": media_type,
        "media_url": f"/static/status/{filename}",
        "caption": caption,
        "views": [],
        "created_at": datetime.utcnow(),
        "expires_at": datetime.utcnow() + timedelta(hours=24),
    }
    result = await db.statuses.insert_one(status)
    return {"status_id": str(result.inserted_id)}


async def visible_authors(me: str) -> list:
    user = await db.users.find_one({"_id": oid(me)})
    blocked = await blocked_ids(me)
    return [me] + [c for c in (user or {}).get("contacts", []) if c not in blocked]


@router.get("/feed/{user_id}")
async def get_status_feed(user_id: str, me: str = Depends(current_user)):
    require_self(user_id, me)
    statuses = await db.statuses.find({
        "user_id": {"$in": await visible_authors(me)},
        "expires_at": {"$gt": datetime.utcnow()},
    }).sort("created_at", -1).to_list(length=200)

    for s in statuses:
        s["_id"] = str(s["_id"])
        s["created_at"] = s["created_at"].isoformat()
        s["expires_at"] = s["expires_at"].isoformat()
        views = s.pop("views", [])
        s["view_count"] = len(views)
        s["viewed_by_me"] = me in views

    return {"statuses": statuses}


@router.post("/view/{status_id}")
async def view_status(status_id: str, viewer_id: str, me: str = Depends(current_user)):
    require_self(viewer_id, me)
    result = await db.statuses.update_one(
        {"_id": oid(status_id), "user_id": {"$in": await visible_authors(me)}},
        {"$addToSet": {"views": me}}
    )
    if not result.matched_count:
        raise HTTPException(status_code=404, detail="Status not found")
    return {"status": "viewed"}


@router.delete("/{status_id}")
async def delete_status(status_id: str, me: str = Depends(current_user)):
    result = await db.statuses.delete_one({"_id": oid(status_id), "user_id": me})
    if not result.deleted_count:
        raise HTTPException(status_code=404, detail="Status not found")
    return {"status": "deleted"}
