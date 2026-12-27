from fastapi import Request,HTTPException
from .services.session import get_session
COOKIE={'admin':'admin_session','kitchen':'kitchen_session','cashier':'cashier_session','waiter':'waiter_session'}
async def current_user(request:Request,roles=None):
    names=[COOKIE[r] for r in roles] if roles else list(COOKIE.values())
    for name in names:
        token=request.cookies.get(name)
        if token:
            s=await get_session(token)
            if s and (not roles or s['role'] in roles): return s
    s=await get_session(request.cookies.get('session_id'))
    if s and (not roles or s['role'] in roles): return s
    raise HTTPException(401,'Session expired. Login again.')
def require_role(*roles):
    async def dep(request:Request):
        s=await current_user(request,roles)
        if s['role'] not in roles: raise HTTPException(403,'Access denied')
        return s
    return dep
