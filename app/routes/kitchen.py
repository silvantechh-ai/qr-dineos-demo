from fastapi import APIRouter,Depends,HTTPException,Form,Request
from bson import ObjectId
from datetime import datetime,timezone,timedelta
from ..database import db,redis
from ..deps import require_role
from ..services.order_notifications import notify_order_event
from ..services.realtime import publish_order_event

from zoneinfo import ZoneInfo
IST=ZoneInfo('Asia/Kolkata')
def _parse_hm(v,default):
    try:
        h,m=str(v).split(':')[:2]; return int(h),int(m)
    except Exception: return default
async def _business_window():
    rest=await db.restaurant.find_one({'_id':'main'}) or {}
    oh,om=_parse_hm(rest.get('opening_time','09:00'),(9,0))
    ch,cm=_parse_hm(rest.get('closing_time','23:00'),(23,0))
    now=datetime.now(IST)
    start=now.replace(hour=oh,minute=om,second=0,microsecond=0)
    if now<start: start-=timedelta(days=1)
    end=start.replace(hour=ch,minute=cm)
    if end<=start: end+=timedelta(days=1)
    return start,end,rest.get('opening_time','09:00'),rest.get('closing_time','23:00')

router=APIRouter(prefix='/api/kitchen',tags=['kitchen'],dependencies=[Depends(require_role('kitchen','admin'))])
# Kitchen sees ONLY cooking data: no bill total, no customer mobile, no payment info
def safe(o):
    return {'_id':str(o['_id']),'order_no':o['order_no'],'table_no':o['table_no'],
    'items':[{'name':i['name'],'qty':i['qty'],'extras':i.get('extras',[]),'note':i.get('note',''),'is_veg':i['is_veg']} for i in o['items']],
    'note':o.get('note',''),'order_status':o['order_status'],'created_at':o['created_at'].isoformat() if hasattr(o['created_at'],'isoformat') else str(o['created_at'])}
@router.get('/profile')
async def profile(request:Request):
    user=await require_role('kitchen','admin')(request)
    profile=await db.users.find_one({'username':user['username']},{'password_hash':0,'totp_secret':0}) or {}
    return {'username':user.get('username','kitchen'),'role':user.get('role','kitchen'),'name':profile.get('name',user.get('username','Kitchen Staff')),
    'email':profile.get('email',''),'mobile':profile.get('mobile',''),'shift':profile.get('shift','Day Shift'),'designation':profile.get('designation','Kitchen Staff'),'address':profile.get('address',''),'status':'On Duty'}
@router.put('/profile')
async def update_profile(request:Request,name:str=Form(''),email:str=Form(''),mobile:str=Form(''),designation:str=Form('Kitchen Staff'),shift:str=Form('Day Shift'),address:str=Form('')):
    user=await require_role('kitchen')(request)
    await db.users.update_one({'username':user['username']},{'$set':{'name':name.strip(),'email':email.strip().lower(),'mobile':mobile.strip(),'designation':designation.strip(),'shift':shift.strip(),'address':address.strip()}})
    await db.audit_logs.insert_one({'user':user['username'],'role':'kitchen','action':'update_kitchen_profile','detail':'Kitchen staff profile updated','at':datetime.now(timezone.utc)})
    return {'ok':True}

@router.get('/orders')
async def active_orders():
    cur=db.orders.find({'order_status':{'$in':['placed','preparing','ready','served']}}).sort('created_at',1)
    return [safe(o) async for o in cur]
ALLOWED={'placed':['preparing','cancelled'],'preparing':['ready'],'ready':['served'],'served':[],'cancelled':[]}
@router.patch('/orders/{id}/status')
async def update_status(request:Request,id:str,status:str=Form(...)):
    try: oid=ObjectId(id)
    except: raise HTTPException(400,'Invalid order id')
    o=await db.orders.find_one({'_id':oid})
    if not o: raise HTTPException(404,'Order not found')
    if status not in ALLOWED.get(o['order_status'],[]):
        raise HTTPException(400,f"Cannot move {o['order_status']} -> {status}")
    user=await require_role('kitchen')(request)
    now=datetime.now(timezone.utc)
    await db.orders.update_one({'_id':oid},{'$set':{'order_status':status,**({'served_at':now} if status=='served' else {})},'$push':{'status_history':{'status':status,'by':user['username'],'at':now}}})
    from ..services.admin_notifications import notify_admin
    await notify_admin('order.status', 'Kitchen order update', f"{o['order_no']} · Table {o['table_no']} is now {status}.", user['username'])
    await db.audit_logs.insert_one({'user':user['username'],'role':user['role'],'action':'kitchen_order_status','detail':f"{o['order_no']} · Table {o['table_no']} · {o['order_status']} → {status}",'at':now})
    await notify_order_event('order_status',{**o,'order_status':status})
    await publish_order_event('order_status',{**o,'order_status':status})
    return {'ok':True,'order_no':o['order_no'],'table_no':o['table_no'],'status':status}
@router.get('/menu')
async def kitchen_menu():
    return [{'_id':str(x['_id']),'name':x['name'],'is_available':x['is_available'],'is_veg':x.get('is_veg',True),
    'image_url':x.get('image_url',''),'category_id':x.get('category_id',''),'extras':x.get('extras',[])} async for x in db.menu_items.find().sort('name',1)]
@router.patch('/menu/{id}/availability')
async def sold_out(request:Request,id:str,is_available:bool=Form(...)):
    try: oid=ObjectId(id)
    except: raise HTTPException(400,'Invalid id')
    user=await require_role('kitchen','admin')(request)
    result=await db.menu_items.update_one({'_id':oid},{'$set':{'is_available':is_available}})
    if not result.matched_count: raise HTTPException(404,'Menu item not found')
    await redis.delete('cache:menu')
    await db.audit_logs.insert_one({'user':user['username'],'role':user['role'],'action':'kitchen_menu_availability','detail':f'{id} · {is_available}','at':datetime.now(timezone.utc)})
    return {'ok':True}
@router.get('/summary')
async def summary():
    start,end,opening,closing=await _business_window()
    su,eu=start.astimezone(timezone.utc),end.astimezone(timezone.utc)
    q={'order_status':'served','$or':[{'served_at':{'$gte':su,'$lt':eu}},{'served_at':{'$exists':False},'created_at':{'$gte':su,'$lt':eu}}]}
    served=[o async for o in db.orders.find(q)]
    return {'placed':await db.orders.count_documents({'order_status':'placed'}),
    'preparing':await db.orders.count_documents({'order_status':'preparing'}),
    'ready':await db.orders.count_documents({'order_status':'ready'}),
    'served_today':len(served),'served_items':sum(i.get('qty',0) for o in served for i in o.get('items',[])),
    'business_date':str(start.date()),'opening_time':opening,'closing_time':closing,'timezone':'Asia/Kolkata (IST)'}
