from __future__ import annotations

import logging
from typing import Any

import httpx

from ..config import settings
from .whatsapp_evolution import send_whatsapp

log = logging.getLogger(__name__)


async def notify_order_event(event: str, order: dict[str, Any]) -> None:
    """Dispatch order events to n8n and configured WhatsApp recipients.

    Notification failures are logged and never roll back a successfully persisted order.
    """
    safe_order = {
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
        "track_url": order.get("track_url", ""),
    }

    webhook_ok = False
    if settings.N8N_WEBHOOK_URL:
        try:
            async with httpx.AsyncClient(timeout=12) as client:
                response = await client.post(
                    settings.N8N_WEBHOOK_URL,
                    json=safe_order,
                    headers={"x-webhook-secret": settings.N8N_WEBHOOK_SECRET},
                )
                response.raise_for_status()
                webhook_ok = True
        except Exception:
            log.exception("n8n order notification failed for %s", safe_order["order_no"])

    if event == "new_order":
        message = (
            f"NEW QR DineOS ORDER {safe_order['order_no']} | Table {safe_order['table_no']}\n"
            f"Customer: {safe_order['customer_name']} ({safe_order['mobile']})\n"
            + "\n".join(f"{x['qty']} x {x['name']}" for x in safe_order["items"])
            + f"\nTotal: Rs.{safe_order['grand_total']} | {safe_order['payment_method'].upper()}"
        )
        recipients = {x for x in (settings.OWNER_WHATSAPP, settings.KITCHEN_WHATSAPP) if x}
    elif event == "order_status":
        message = (
            f"QR DineOS update: Order {safe_order['order_no']} is now "
            f"{safe_order['order_status'].upper()}. Table {safe_order['table_no']}."
        )
        recipients = {safe_order["mobile"]} if safe_order["mobile"] else set()
    elif event == "table_closed":
        message = (
            f"Thank you for dining with us, {safe_order['customer_name']}! "
            f"Order {safe_order['order_no']} is completed. We would appreciate your feedback."
        )
        recipients = {safe_order["mobile"]} if safe_order["mobile"] else set()
    else:
        return

    # n8n is the primary orchestrator; direct Evolution delivery is a fallback.
    # When no webhook is configured, Evolution is used directly.
    if webhook_ok:
        return
    for recipient in recipients:
        try:
            number = recipient if recipient.startswith("91") else f"91{recipient}"
            await send_whatsapp(number, message)
        except Exception:
            log.exception("WhatsApp notification failed for %s", safe_order["order_no"])
