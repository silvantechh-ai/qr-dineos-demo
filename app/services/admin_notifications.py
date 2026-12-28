from datetime import datetime, timezone

from ..database import db


async def notify_admin(event: str, title: str, message: str, actor: str = "System") -> None:
    """Persist a minimal admin-facing operational or security notification."""
    await db.notifications.insert_one({
        "event": event,
        "title": title[:120],
        "message": message[:500],
        "actor": actor[:80],
        "created_at": datetime.now(timezone.utc),
        "read_by": [],
    })
