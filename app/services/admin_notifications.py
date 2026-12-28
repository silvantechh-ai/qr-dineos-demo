import logging
from datetime import datetime, timezone

from ..database import db

logger = logging.getLogger(__name__)


async def notify_admin(event: str, title: str, message: str, actor: str = "System") -> None:
    """Persist a minimal admin-facing notification without breaking the primary workflow."""
    try:
        await db.notifications.insert_one({
            "event": event,
            "title": title[:120],
            "message": message[:500],
            "actor": actor[:80],
            "created_at": datetime.now(timezone.utc),
            "read_by": [],
        })
    except Exception:
        # Notification delivery is secondary: never fail login, order placement,
        # or a kitchen status transition because the inbox is temporarily unavailable.
        logger.exception("Unable to persist admin notification (event=%s)", event)


async def notify_kitchen(event: str, title: str, message: str, actor: str = "Customer") -> None:
    """Persist a kitchen-only ticket alert; failure must never block order placement."""
    try:
        await db.kitchen_notifications.insert_one({
            "event": event,
            "title": title[:120],
            "message": message[:500],
            "actor": actor[:80],
            "created_at": datetime.now(timezone.utc),
            "read_by": [],
        })
    except Exception:
        logger.exception("Unable to persist kitchen notification (event=%s)", event)
