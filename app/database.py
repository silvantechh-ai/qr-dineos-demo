from motor.motor_asyncio import AsyncIOMotorClient
from redis.asyncio import Redis
from .config import settings

mongo=AsyncIOMotorClient(settings.MONGO_URI, serverSelectionTimeoutMS=10000)
db=mongo[settings.MONGO_DB]
redis=Redis.from_url(settings.REDIS_URL,decode_responses=True)

async def init_db():
    # Authentication and audit history
    await db.users.create_index('username',unique=True)
    await db.users.create_index('email',unique=True,sparse=True)
    await db.audit_logs.create_index([('at',-1)])
    await db.audit_logs.create_index([('created_at',-1)])

    # QR entry, customer tracking and live operational queues
    await db.tables.create_index('table_no',unique=True)
    await db.tables.create_index('qr_token',unique=True,sparse=True)
    await db.orders.create_index('order_no',unique=True)
    await db.orders.create_index('track_token',unique=True,sparse=True)
    await db.orders.create_index([('table_no',1),('order_status',1),('created_at',-1)])
    await db.orders.create_index([('order_status',1),('created_at',-1)])
    await db.orders.create_index([('payment_status',1),('created_at',-1)])

    # Menu browsing and reporting
    await db.menu_items.create_index([('category_id',1),('is_available',1)])
    await db.categories.create_index([('sort_order',1)])
    await db.coupons.create_index('code',unique=True)
    await db.feedback.create_index([('created_at',-1)])
