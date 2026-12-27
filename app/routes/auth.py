from fastapi import APIRouter,Request,Response,HTTPException,Form
from fastapi.responses import RedirectResponse,JSONResponse
from datetime import datetime,timezone
from ..database import db,redis
from ..security import verify_password,verify_totp,hash_password
from ..deps import current_user
from ..services.session import create_session,destroy_session
from ..config import settings
import httpx,urllib.parse
router=APIRouter(prefix='/api/auth',tags=['auth'])
async def lock_check(username):
    return int(await redis.get(f'login_fail:{username}') or 0)>=5
async def fail(username):
    n=await redis.incr(f'login_fail:{username}'); await redis.expire(f'login_fail:{username}',900); return n
async def finish_login(user,request):
    token,idle=await create_session(user,request.client.host if request.client else '',request.headers.get('user-agent',''))
    await db.audit_logs.insert_one({'user':user['username'],'action':'login','role':user['role'],'at':datetime.now(timezone.utc)})
    resp=JSONResponse({'ok':True,'role':user['role'],'redirect':'/admin' if user['role']=='admin' else '/kitchen'})
    resp.set_cookie(user['role']+'_session',token,max_age=idle,httponly=True,secure=settings.ENV=='production',samesite='lax',path='/')
    return resp
@router.post('/login')
async def login(request:Request,username:str=Form(...),password:str=Form(...),totp_code:str=Form(...),expected_role:str=Form(...)):
    if await lock_check(username): raise HTTPException(429,'Locked 15 minutes. Try later.')
    user=await db.users.find_one({'username':username,'is_active':True})
    # Role separation: kitchen credentials cannot login on admin page and vice versa (admin may access both if needed change here)
    if not user or user['role']!=expected_role or not verify_password(password,user['password_hash']) or not (verify_totp(user['totp_secret'],totp_code) or (settings.DEMO_MODE and totp_code=='000000')):
        await fail(username); raise HTTPException(401,'Invalid username, password or 2FA code')
    await redis.delete(f'login_fail:{username}')
    return await finish_login(user,request)
@router.post('/logout')
async def logout(request:Request,role:str=Form('')):
    name=(role+'_session') if role in ('admin','kitchen','cashier','waiter') else 'session_id'
    await destroy_session(request.cookies.get(name))
    resp=JSONResponse({'ok':True,'message':'Logged out successfully'}); resp.delete_cookie(name,path='/',httponly=True,secure=settings.ENV=='production',samesite='lax'); resp.delete_cookie('session_id',path='/',httponly=True,secure=settings.ENV=='production',samesite='lax'); return resp
@router.get('/google')
async def google_login():
    if not settings.GOOGLE_CLIENT_ID: raise HTTPException(503,'Google login not configured')
    params={'client_id':settings.GOOGLE_CLIENT_ID,'redirect_uri':settings.GOOGLE_REDIRECT_URI,'response_type':'code','scope':'openid email profile','access_type':'online','prompt':'select_account'}
    return RedirectResponse('https://accounts.google.com/o/oauth2/v2/auth?'+urllib.parse.urlencode(params))
@router.get('/google/callback')
async def google_callback(request:Request,code:str):
    async with httpx.AsyncClient() as c:
        tok=(await c.post('https://oauth2.googleapis.com/token',data={'code':code,'client_id':settings.GOOGLE_CLIENT_ID,'client_secret':settings.GOOGLE_CLIENT_SECRET,'redirect_uri':settings.GOOGLE_REDIRECT_URI,'grant_type':'authorization_code'})).json()
        info=(await c.get('https://openidconnect.googleapis.com/v1/userinfo',headers={'Authorization':f"Bearer {tok.get('access_token')}"})).json()
    email=(info.get('email') or '').lower(); whitelist=[e.strip().lower() for e in settings.ADMIN_GOOGLE_WHITELIST.split(',') if e.strip()]
    if email not in whitelist: raise HTTPException(403,'This Google account is not whitelisted for Admin')
    user=await db.users.find_one({'email':email,'role':'admin','is_active':True})
    if not user: raise HTTPException(403,'Admin user not found for this email')
    # Google success still requires 2FA: store short pending token in Redis, frontend posts code to /google/2fa
    import secrets; pending=secrets.token_urlsafe(32)
    await redis.setex(f'google_pending:{pending}',300,user['username'])
    resp=RedirectResponse(f'/admin/login?google_pending={pending}'); return resp
@router.post('/google/2fa')
async def google_2fa(request:Request,pending:str=Form(...),totp_code:str=Form(...)):
    username=await redis.get(f'google_pending:{pending}')
    if not username: raise HTTPException(401,'Google login expired')
    user=await db.users.find_one({'username':username,'role':'admin'})
    if not user or not (verify_totp(user['totp_secret'],totp_code) or (settings.DEMO_MODE and totp_code=='000000')): raise HTTPException(401,'Invalid 2FA code')
    await redis.delete(f'google_pending:{pending}')
    return await finish_login(user,request)

@router.get('/me')
async def me(request:Request,role:str=''):
    user=await current_user(request,(role,) if role in ('admin','kitchen','cashier','waiter') else None)
    u=await db.users.find_one({'username':user['username']},{'password_hash':0,'totp_secret':0}) or {}
    u['_id']=str(u.get('_id','')); u['created_at']=str(u.get('created_at','')); u['last_login']=str(u.get('last_login',''))
    rest=await db.restaurant.find_one({'_id':'main'}) or {}
    rest=dict(rest); rest['_id']='main'; rest['updated_at']=str(rest.get('updated_at',''))
    return {'user':u,'restaurant':rest,'session_role':user['role']}
@router.put('/profile')
async def update_my_profile(request:Request,role:str=Form(...),name:str=Form(''),email:str=Form(''),mobile:str=Form(''),shift:str=Form(''),designation:str=Form(''),address:str=Form('')):
    user=await current_user(request,(role,))
    upd={'name':name.strip(),'email':email.strip().lower(),'mobile':mobile.strip(),'designation':designation.strip(),'address':address.strip()}
    if shift: upd['shift']=shift
    await db.users.update_one({'username':user['username']},{'$set':upd})
    return {'ok':True,'message':'Profile saved successfully'}
@router.post('/change-password')
async def change_password(request:Request,role:str=Form(...),current_password:str=Form(...),new_password:str=Form(...)):
    if role!='admin': raise HTTPException(403,'Only Admin can change passwords')
    user=await current_user(request,('admin',))
    u=await db.users.find_one({'username':user['username']})
    if not u or not verify_password(current_password,u['password_hash']): raise HTTPException(400,'Current password is wrong')
    if len(new_password)<8: raise HTTPException(400,'New password minimum 8 characters')
    await db.users.update_one({'_id':u['_id']},{'$set':{'password_hash':hash_password(new_password)}})
    return {'ok':True,'message':'Password changed successfully'}
