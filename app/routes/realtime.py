import asyncio
from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from ..database import redis
from ..services.session import get_session
from ..services.realtime import CHANNEL

router = APIRouter()

@router.websocket("/api/realtime/orders")
async def order_events(websocket: WebSocket):
    token = websocket.cookies.get("admin_session") or websocket.cookies.get("kitchen_session")
    session = await get_session(token)
    if not session or session.get("role") not in ("admin", "kitchen"):
        await websocket.close(code=4401)
        return

    await websocket.accept()
    pubsub = redis.pubsub()
    try:
        await pubsub.subscribe(CHANNEL)
        last_check = asyncio.get_running_loop().time()
        while True:
            now = asyncio.get_running_loop().time()
            if now - last_check >= 30:
                session = await get_session(token)
                if not session or session.get("role") not in ("admin", "kitchen"):
                    await websocket.close(code=4401)
                    break
                last_check = now
            message = await pubsub.get_message(ignore_subscribe_messages=True, timeout=1.0)
            if message and message.get("data"):
                import json
                payload = message["data"]
                if isinstance(payload, bytes):
                    payload = payload.decode("utf-8")
                await websocket.send_text(payload)
            elif now - last_check < 1:
                await websocket.send_json({"event": "heartbeat"})
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        try:
            await pubsub.unsubscribe(CHANNEL)
            await pubsub.aclose()
        except Exception:
            pass
