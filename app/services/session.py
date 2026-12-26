import json,time
from ..database import redis
from ..config import settings
from ..security import new_token,token_hash
# Strict session: idle + absolute expiry, one active session per user, logout deletes Redis key
async def create_session(user,ip='',ua=''):
    old=await redis.get(f"user_session:{user['_id']}")
    if old: await redis.delete(f"session:{old}")
    token=new_token(); h=token_hash(token); now=int(time.time())
    idle=(settings.ADMIN_IDLE_MINUTES if user['role']=='admin' else settings.KITCHEN_IDLE_MINUTES)*60
    absolute=(settings.ADMIN_ABSOLUTE_HOURS if user['role']=='admin' else settings.KITCHEN_ABSOLUTE_HOURS)*3600
    data={'user_id':str(user['_id']),'username':user['username'],'role':user['role'],'created_at':now,'last_seen':now,'absolute_exp':now+absolute,'ip':ip,'ua':ua}
    await redis.setex(f'session:{h}',idle,json.dumps(data))
    await redis.setex(f"user_session:{user['_id']}",absolute,h)
    return token,idle
async def get_session(token):
    if not token: return None
    h=token_hash(token); raw=await redis.get(f'session:{h}')
    if not raw: return None
    data=json.loads(raw); now=int(time.time())
    if now>data['absolute_exp']:
        await destroy_session(token); return None
    idle=(settings.ADMIN_IDLE_MINUTES if data['role']=='admin' else settings.KITCHEN_IDLE_MINUTES)*60
    data['last_seen']=now
    await redis.setex(f'session:{h}',idle,json.dumps(data))  # sliding idle, absolute never extends
    return data
async def destroy_session(token):
    if not token: return
    h=token_hash(token); raw=await redis.get(f'session:{h}')
    if raw:
        data=json.loads(raw); await redis.delete(f"user_session:{data['user_id']}")
    await redis.delete(f'session:{h}')
