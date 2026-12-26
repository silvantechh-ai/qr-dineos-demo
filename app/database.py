from motor.motor_asyncio import AsyncIOMotorClient
from redis.asyncio import Redis
from .config import settings
mongo=AsyncIOMotorClient(settings.MONGO_URI)
db=mongo[settings.MONGO_DB]
redis=Redis.from_url(settings.REDIS_URL,decode_responses=True)
async def init_db():
    await db.users.create_index('username',unique=True)
    await db.users.create_index('email',unique=True,sparse=True)
    await db.audit_logs.create_index('created_at')
