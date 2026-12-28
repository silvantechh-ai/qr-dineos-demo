
from fastapi import APIRouter,Request,HTTPException
from fastapi.responses import RedirectResponse
from pydantic import BaseModel,Field
from datetime import datetime,timezone,date,timedelta
import json,re,secrets
from ..database import db,redis
from ..config import settings
from ..services.order_notifications import notify_order_event
from ..services.realtime import publish_order_event
router=APIRouter(tags=['customer'])
class OrderItem(BaseModel):
    menu_item_id:str; qty:int=Field(ge=1,le=20); note:str=''; extras:list[str]=Field(default_factory=list)
class OrderIn(BaseModel):
    customer_name:str=Field(min_length=2,max_length=60)
    mobile:str
    payment_method:str  # cod / online
    items:list[OrderItem]
    note:str=''
    coupon_code:str=''
async def get_table(request:Request):
    token=request.cookies.get('table_token')
    if not token: raise HTTPException(401,'Scan table QR again')
    t=await db.tables.find_one({'qr_token':token})
    if not t or t.get('status')=='disabled': raise HTTPException(404,'Invalid or disabled table QR')
    return t
@router.get('/t/{token}')
async def qr_landing(token:str):
    t=await db.tables.find_one({'qr_token':token})
    if not t or t.get('status')=='disabled': raise HTTPException(404,'Invalid table QR')
    resp=RedirectResponse('/menu')
    # Table cookie only for this dining session, 4 hours, JS cannot change table number
    resp.set_cookie('table_token',token,max_age=4*3600,httponly=True,samesite='lax',path='/')
    return resp
@router.get('/api/customer/table')
async def my_table(request:Request):
    t=await get_table(request); return {'table_no':t['table_no'],'status':t['status']}
@router.get('/api/customer/menu')
async def menu():
    cached=await redis.get('cache:menu')
    if cached: return json.loads(cached)
    cats=[{'_id':str(c['_id']),'name':c['name']} async for c in db.categories.find().sort('sort_order',1)]
    items=[]
    async for x in db.menu_items.find({'is_available':True}):
        items.append({'_id':str(x['_id']),'name':x['name'],'price':x['price'],'category_id':x['category_id'],'description':x.get('description',''),'extras':x.get('extras',[]),'is_veg':x['is_veg'],'image_url':x.get('image_url','')})
    data={'categories':cats,'items':items}
    await redis.setex('cache:menu',300,json.dumps(data))  # 5 min cache
    return data
@router.post('/api/customer/orders')
async def place_order(request:Request,payload:OrderIn):
    t=await get_table(request)
    if payload.payment_method not in ('cod','online'): raise HTTPException(400,'Payment method must be cod or online')
    if not re.fullmatch(r'[6-9]\d{9}',payload.mobile.strip()): raise HTTPException(400,'Enter valid 10-digit mobile number')
    if not payload.items: raise HTTPException(400,'Cart is empty')
    # Rate limit: max 10 orders per table per 10 min (spam protection)
    key=f"order_rate:{t['table_no']}"; n=await redis.incr(key)
    if n==1: await redis.expire(key,600)
    if n>10: raise HTTPException(429,'Too many orders. Call waiter.')
    order_items=[]; subtotal=0
    for it in payload.items:
        from bson import ObjectId
        try: doc=await db.menu_items.find_one({'_id':ObjectId(it.menu_item_id),'is_available':True})
        except: doc=None
        if not doc: raise HTTPException(400,'One item is sold out or invalid. Refresh menu.')
        # Base and extra prices are always read from MongoDB; browser prices are never trusted.
        configured={str(x.get('name')):x for x in doc.get('extras',[]) if isinstance(x,dict)}
        if len(set(it.extras))!=len(it.extras) or any(name not in configured for name in it.extras):
            raise HTTPException(400,'One selected extra is invalid. Refresh the menu.')
        selected_extras=[{'name':name,'price':round(float(configured[name].get('price',0)),2)} for name in it.extras]
        extras_total=sum(x['price'] for x in selected_extras)
        line=round((doc['price']+extras_total)*it.qty,2); subtotal+=line
        order_items.append({'menu_item_id':str(doc['_id']),'name':doc['name'],'price':doc['price'],'extras':selected_extras,'qty':it.qty,'note':it.note[:120],'is_veg':doc['is_veg'],'line_total':line})
    discount=0;coupon=''

    if payload.coupon_code:

        cp=await db.coupons.find_one({'code':payload.coupon_code.strip().upper(),'is_active':True})

        if not cp:raise HTTPException(400,'Invalid coupon')

        if subtotal<cp.get('min_amount',0):raise HTTPException(400,'Coupon minimum not met')

        discount=round(subtotal*cp['percent']/100,2);coupon=cp['code']

    taxable=subtotal-discount
    restaurant=await db.restaurant.find_one({'_id':'main'}) or {}
    gst_rate=float(restaurant.get('gst_percent',5) or 0)
    if not 0<=gst_rate<=100: gst_rate=5
    gst=round(taxable*gst_rate/100,2);total=round(taxable+gst,2)
    # Daily order number: ORD-20261227-1001 style counter in Redis
    counter_key=f"order_counter:{date.today().isoformat()}"
    seq=await redis.incr(counter_key)
    if seq==1: await redis.expire(counter_key,172800)
    order_no=f"ORD-{date.today().strftime('%Y%m%d')}-{1000+seq}"
    track_token=secrets.token_urlsafe(18)
    doc={'order_no':order_no,'table_no':t['table_no'],'table_id':str(t['_id']),'customer_name':payload.customer_name.strip(),'mobile':payload.mobile.strip(),
    'items':order_items,'subtotal':subtotal,'discount':discount,'coupon_code':coupon,'gst':gst,'grand_total':total,'payment_method':payload.payment_method,
    'payment_status':'pending','order_status':'placed','note':payload.note[:200],'track_token':track_token,
    'status_history':[{'status':'placed','at':datetime.now(timezone.utc)}],'created_at':datetime.now(timezone.utc)}
    track_url=f'/order/{order_no}?token={track_token}'
    await db.orders.insert_one(doc)
    from ..services.admin_notifications import notify_admin
    await notify_admin('order.new', 'New customer order', f"{order_no} · Table {t['table_no']} · ₹{total:.2f}", 'Customer')
    await publish_order_event('new_order', doc)
    await db.tables.update_one({'_id':t['_id']},{'$set':{'status':'occupied'}})
    await db.audit_logs.insert_one({'user':f"customer:{payload.mobile.strip()[-4:]}",'role':'customer','action':'order_placed','detail':f"{order_no} · Table {t['table_no']} · Rs.{total}",'at':datetime.now(timezone.utc)})
    await redis.delete('cache:menu')
    notification_order={**doc,'track_url':f"{settings.PUBLIC_BASE_URL.rstrip('/') if settings.PUBLIC_BASE_URL else str(request.base_url).rstrip('/')}{track_url}"}
    await notify_order_event('new_order',notification_order)
    return {'ok':True,'order_no':order_no,'table_no':t['table_no'],'grand_total':total,'payment_method':payload.payment_method,'payment_status':'pending','track_url':track_url}
@router.get('/api/customer/orders/{order_no}')
async def track(order_no:str,token:str):
    o=await db.orders.find_one({'order_no':order_no,'track_token':token})
    if not o: raise HTTPException(404,'Order not found')
    exp=o.get('track_expires_at')
    if exp:
        if exp.tzinfo is None: exp=exp.replace(tzinfo=timezone.utc)
        if exp<datetime.now(timezone.utc): raise HTTPException(410,'Tracking link expired. Thank you for dining with us!')
    return {'customer_name':o.get('customer_name',''),'feedback_done':bool(o.get('feedback')),'order_no':o['order_no'],'table_no':o['table_no'],'items':o['items'],'subtotal':o.get('subtotal',o['grand_total']),'discount':o.get('discount',0),'gst':o.get('gst',0),'grand_total':o['grand_total'],'payment_method':o['payment_method'],'payment_status':o['payment_status'],'order_status':o['order_status'],'created_at':str(o['created_at']),'completed_at':str(o.get('completed_at','')),'status_history':[{'status':h.get('status',''),'at':str(h.get('at',''))} for h in o.get('status_history',[])]}


class FeedbackIn(BaseModel):
    token:str; rating:int=Field(ge=1,le=5); message:str=''
@router.post('/api/customer/orders/{order_no}/feedback')
async def feedback(order_no:str,payload:FeedbackIn):
    o=await db.orders.find_one({'order_no':order_no,'track_token':payload.token})
    if not o: raise HTTPException(404,'Order not found')
    if o.get('feedback'): raise HTTPException(409,'Feedback has already been submitted')
    if o.get('order_status') not in ('served','completed'): raise HTTPException(400,'Feedback is available after the order is served')
    exp=o.get('track_expires_at')
    if exp:
        if exp.tzinfo is None: exp=exp.replace(tzinfo=timezone.utc)
        if exp<datetime.now(timezone.utc): raise HTTPException(410,'Feedback link expired')
    result=await db.orders.update_one({'_id':o['_id'],'feedback':{'$exists':False}},{'$set':{'feedback':{'rating':payload.rating,'message':payload.message[:500],'at':datetime.now(timezone.utc)}}})
    if not result.modified_count: raise HTTPException(409,'Feedback has already been submitted')
    await db.feedback.insert_one({'order_no':o['order_no'],'table_no':o['table_no'],'rating':payload.rating,'comment':payload.message[:500],'source':'customer_tracking','created_at':datetime.now(timezone.utc)})
    return {'ok':True,'message':'Thank you for your feedback!'}
