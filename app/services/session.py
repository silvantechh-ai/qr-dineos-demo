import json
import time

from ..config import settings
from ..database import redis
from ..security import new_token, token_hash


def _role_timeouts(role: str) -> tuple[int, int]:
    """Return (idle seconds, absolute seconds) for the exact authenticated role."""
    values = {
        "admin": (settings.ADMIN_IDLE_MINUTES, settings.ADMIN_ABSOLUTE_HOURS),
        "kitchen": (settings.KITCHEN_IDLE_MINUTES, settings.KITCHEN_ABSOLUTE_HOURS),
        "cashier": (settings.CASHIER_IDLE_MINUTES, settings.CASHIER_ABSOLUTE_HOURS),
        "waiter": (settings.WAITER_IDLE_MINUTES, settings.WAITER_ABSOLUTE_HOURS),
    }
    idle_minutes, absolute_hours = values.get(
        role, (settings.ADMIN_IDLE_MINUTES, settings.ADMIN_ABSOLUTE_HOURS)
    )
    return max(1, int(idle_minutes)) * 60, max(1, int(absolute_hours)) * 3600


async def create_session(user, ip="", ua=""):
    old = await redis.get(f"user_session:{user['_id']}")
    if old:
        await redis.delete(f"session:{old}")

    token = new_token()
    hashed = token_hash(token)
    now = int(time.time())
    idle_seconds, absolute_seconds = _role_timeouts(user["role"])
    data = {
        "user_id": str(user["_id"]),
        "username": user["username"],
        "role": user["role"],
        "created_at": now,
        "last_seen": now,
        "absolute_exp": now + absolute_seconds,
        "ip": ip,
        "ua": ua,
    }
    await redis.setex(f"session:{hashed}", idle_seconds, json.dumps(data))
    await redis.setex(f"user_session:{user['_id']}", absolute_seconds, hashed)
    return token, idle_seconds


async def get_session(token):
    if not token:
        return None
    hashed = token_hash(token)
    raw = await redis.get(f"session:{hashed}")
    if not raw:
        return None

    data = json.loads(raw)
    now = int(time.time())
    if now >= int(data.get("absolute_exp", 0)):
        await destroy_session(token)
        return None

    idle_seconds, _ = _role_timeouts(data.get("role", ""))
    data["last_seen"] = now
    await redis.setex(f"session:{hashed}", idle_seconds, json.dumps(data))
    return data


async def destroy_session(token):
    if not token:
        return
    hashed = token_hash(token)
    raw = await redis.get(f"session:{hashed}")
    if raw:
        data = json.loads(raw)
        await redis.delete(f"user_session:{data['user_id']}")
    await redis.delete(f"session:{hashed}")
