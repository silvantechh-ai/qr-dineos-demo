from __future__ import annotations

import json
import logging
from typing import Any

from ..database import redis

log = logging.getLogger(__name__)
CHANNEL = "qr_dineos:order_events"


async def publish_order_event(event: str, order: dict[str, Any]) -> None:
    """Publish a minimal, non-sensitive order event for authenticated live dashboards."""
    payload = {
        "event": event,
        "order_no": order.get("order_no", ""),
        "table_no": order.get("table_no", ""),
        "order_status": order.get("order_status", ""),
        "created_at": str(order.get("created_at", "")),
    }
    try:
        await redis.publish(CHANNEL, json.dumps(payload))
    except Exception:
        # MongoDB remains the source of truth; a transient live-event failure must
        # never undo or fail an already-persisted customer order.
        log.exception("Could not publish QR DineOS live order event")
