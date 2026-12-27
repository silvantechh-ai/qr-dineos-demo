from fastapi import APIRouter,Depends,HTTPException,Form,Request
from bson import ObjectId
from datetime import datetime,timezone
from ..database import db,redis
from ..deps import require_role
router=APIRouter(prefix='/api/kitchen',tags=['kitchen'],dependencies=[Depends(require_role('kitchen'))])
# Kitchen sees ONLY cooking data: no bill total, no customer mobile, no payment info
def safe(o):
    return {'_id':str(o['_id']),'order_no':o['order_no'],'table_no':o['table_no'],
    'items':[{'name':i['name'],'qty':i['qty'],'note':i.get('note',''),'is_veg':i['is_veg']} for i in o['items']],
    'note':o.get('note',''),'order_status':o['order_status'],'created_at':o['created_at'].isoformat() if hasattr(o['created_at'],'isoformat') else str(o['created_at'])}
@router.get('/profile')
async def profile(request:Request):
    user=await require_role('kitchen')(request)
    return {'username':user.get('username','kitchen'),'role':'Kitchen','name':user.get('name',user.get('username','Kitchen Staff')),
    'email':user.get('email',''),'mobile':user.get('mobile',''),'shift':user.get('shift','Day Shift'),'status':'On Duty'}
@router.get('/orders')
async def active_orders():
    cur=db.orders.find({'order_status':{'$in':['placed','preparing','ready']}}).sort('created_at',1)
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
    await db.orders.update_one({'_id':oid},{'$set':{'order_status':status},'$push':{'status_history':{'status':status,'by':user['username'],'at':datetime.now(timezone.utc)}}})
    return {'ok':True,'order_no':o['order_no'],'table_no':o['table_no'],'status':status}
@router.get('/menu')
async def kitchen_menu():
    return [{'_id':str(x['_id']),'name':x['name'],'is_available':x['is_available'],'is_veg':x.get('is_veg',True),
    'image_url':x.get('image_url',''),'category_id':x.get('category_id','')} async for x in db.menu_items.find().sort('name',1)]
@router.patch('/menu/{id}/availability')
async def sold_out(id:str,is_available:bool=Form(...)):
    try: oid=ObjectId(id)
    except: raise HTTPException(400,'Invalid id')
    await db.menu_items.update_one({'_id':oid},{'$set':{'is_available':is_available}})
    await redis.delete('cache:menu')
    return {'ok':True}
@router.get('/summary')
async def summary():
    today=datetime.now(timezone.utc).replace(hour=0,minute=0,second=0,microsecond=0)
    return {'placed':await db.orders.count_documents({'order_status':'placed'}),
    'preparing':await db.orders.count_documents({'order_status':'preparing'}),
    'ready':await db.orders.count_documents({'order_status':'ready'}),
    'served_today':await db.orders.count_documents({'order_status':'served','created_at':{'$gte':today}})}
