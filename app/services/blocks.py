from bson import ObjectId

from app.services import database


async def blocked_ids(user_id: str) -> set:
    """Everyone this user blocked, plus everyone who blocked this user."""
    me = await database.db.users.find_one({"_id": ObjectId(user_id)})
    result = set((me or {}).get("blocked", []))
    async for u in database.db.users.find({"blocked": user_id}):
        result.add(str(u["_id"]))
    return result
