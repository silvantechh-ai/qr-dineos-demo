from __future__ import annotations

import logging
from typing import Any

import httpx

from ..config import settings
from .whatsapp_evolution import send_whatsapp

log = logging.getLogger(__name__)


async def _deliver(number: str, message: str, payload: dict[str, Any]) -> None:
    if not number:
        return
    digits = "".join(ch for ch in number if ch.isdigit())
    normalized = digits if digits.startswith("91") else f"91{digits}"
    if settings.N8N_ORDER_WEBHOOK_URL:
        try:
            async with httpx.AsyncClient(timeout=12) as client:
                response = await client.post(
                    settings.N8N_ORDER_WEBHOOK_URL,
                    json={**payload, "mobile": normalized, "message": message},
                    headers={"x-webhook-secret": settings.N8N_WEBHOOK_SECRET},
                )
                response.raise_for_status()
            return
        except Exception:
            log.exception("n8n order event delivery failed; using direct WhatsApp")
    try:
        await send_whatsapp(normalized, message)
    except Exception:
        log.exception("WhatsApp delivery failed for %s", payload.get("order_no"))


async def notify_order_event(event: str, order: dict[str, Any]) -> None:
    """Send order events to the immediate n8n workflow or Evolution GO fallback."""
    payload = {
        "event": event,
        "order_no": order.get("order_no"),
        "table_no": order.get("table_no"),
        "customer_name": order.get("customer_name", ""),
        "mobile": order.get("mobile", ""),
        "order_status": order.get("order_status", ""),
        "payment_status": order.get("payment_status", ""),
        "payment_method": order.get("payment_method", ""),
        "grand_total": order.get("grand_total", 0),
        "items": [
            {"name": item.get("name"), "qty": item.get("qty"), "note": item.get("note", "")}
            for item in order.get("items", [])
        ],
        "track_url": order.get("track_url") or (settings.PUBLIC_BASE_URL.rstrip("/") + "/order/" + str(order.get("order_no")) + "?token=" + str(order.get("track_token")) if settings.PUBLIC_BASE_URL and order.get("track_token") else ""),
    }

    if event == "new_order":
        message = (
            f"NEW QR DineOS ORDER {payload['order_no']} | Table {payload['table_no']}\n"
            f"Customer: {payload['customer_name']} ({payload['mobile']})\n"
            + "\n".join(f"{x['qty']} x {x['name']}" for x in payload["items"])
            + f"\nTotal: Rs.{payload['grand_total']} | {payload['payment_method'].upper()}\n"
            f"Track: {payload['track_url']}"
        )
        recipients = {x for x in (settings.OWNER_WHATSAPP, settings.KITCHEN_WHATSAPP) if x}
        if payload["mobile"]:
            customer_message=(f"Hi {payload['customer_name']}, your order {payload['order_no']} has been received for Table {payload['table_no']}. "
                f"Total: Rs.{payload['grand_total']}. Track your order here: {payload['track_url']}")
            await _deliver(payload["mobile"],customer_message,payload)
    elif event == "order_status":
        message = (
            f"QR DineOS update: Order {payload['order_no']} is now "
            f"{payload['order_status'].upper()}. Table {payload['table_no']}. "
            f"Track: {payload['track_url']}"
        )
        recipients = {payload["mobile"]} if payload["mobile"] else set()
    else:
        return

    for recipient in recipients:
        await _deliver(recipient, message, payload)
