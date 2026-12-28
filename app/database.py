from motor.motor_asyncio import AsyncIOMotorClient
from redis.asyncio import Redis
from .config import settings

mongo = AsyncIOMotorClient(
    settings.MONGO_URI,
    serverSelectionTimeoutMS=5000,
    tz_aware=True,
)
db = mongo[settings.MONGO_DB]
redis = Redis.from_url(settings.REDIS_URL, decode_responses=True)


async def init_db():
    # Identity and lookup indexes.
    await db.users.create_index('username', unique=True)
    await db.users.create_index('email', unique=True, sparse=True)

    # Audit documents use "at" as their canonical event timestamp.
    await db.audit_logs.create_index([('at', -1)])

    # Common operational queries: live queue, table billing, and customer tracking.
    await db.orders.create_index([('order_status', 1), ('created_at', -1)])
    await db.orders.create_index([('table_no', 1), ('order_status', 1)])
    await db.orders.create_index([('order_no', 1)])
    await db.orders.create_index([('track_token', 1)])
    await db.orders.create_index([('razorpay_order_id', 1)])

    # Menu filtering and QR/table lookup.
    await db.menu_items.create_index([('category_id', 1), ('is_available', 1)])
    await db.tables.create_index([('table_no', 1)])
    await db.tables.create_index([('qr_token', 1)])
