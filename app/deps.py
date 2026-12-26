from fastapi import Request,HTTPException
from .services.session import get_session
async def current_user(request:Request):
    s=await get_session(request.cookies.get('session_id'))
    if not s: raise HTTPException(401,'Session expired. Login again.')
    return s
def require_role(*roles):
    async def dep(request:Request):
        s=await current_user(request)
        if s['role'] not in roles: raise HTTPException(403,'Access denied')
        return s
    return dep
