import os
import uuid

from fastapi import HTTPException, UploadFile

MAX_BYTES = 16 * 1024 * 1024
IMAGE_EXT = {"jpg", "jpeg", "png", "gif", "webp"}
VIDEO_EXT = {"mp4", "mov", "webm", "avi"}
CHAT_EXT = IMAGE_EXT | VIDEO_EXT | {"pdf", "doc", "docx", "txt", "m4a", "mp3", "ogg", "wav", "aac"}


async def read_limited(file: UploadFile, max_bytes: int = MAX_BYTES) -> bytes:
    data = await file.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise HTTPException(status_code=400, detail="File too large")
    return data


async def save_upload(file: UploadFile, folder: str, allowed: set):
    ext = (file.filename or "").rsplit(".", 1)[-1].lower()
    if ext not in allowed:
        raise HTTPException(status_code=400, detail="File type not allowed")
    data = await read_limited(file)
    name = f"{uuid.uuid4()}.{ext}"
    with open(os.path.join(folder, name), "wb") as out:
        out.write(data)
    return name, ext
