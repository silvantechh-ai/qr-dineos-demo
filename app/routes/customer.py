from fastapi import APIRouter,Request,HTTPException
from fastapi.responses import RedirectResponse
from pydantic import BaseModel,Field
from datetime import datetime,timezone,timedelta
from zoneinfo import ZoneInfo
import json,re,secrets
from ..database import db,redis
from ..config import settings
from ..services.order_notifications import notify_order_event
from ..services.realtime import publish_order_event

router=APIRouter(tags=['customer'])
IST=ZoneInfo('Asia/Kolkata')

class OrderItem(BaseModel):
    menu_item_id:str
    qty:int=Field(ge=1,le=20)
    note:str=''
    extras:list[str]=Field(default_factory=list)

class OrderIn(BaseModel):
    customer_name:str=Field(min_length=2,max_length=60)
    mobile:str
    payment_method:str
    items:list[OrderItem]
    note:str=''
    coupon_code:str=''
    client_request_id:str=Field(default='',max_length=80)

async def get_table(request:Request):
    session_id=request.cookies.get('dining_session')
    if not session_id:
        raise HTTPException(401,'Scan the permanent table QR code to start or resume your dining session')
    t=await db.tables.find_one({'active_session_id':session_id,'status':'occupied'})
    if not t:
        raise HTTPException(410,'This dining session has ended. Scan the table QR code to start a fresh session.')
    session=await db.dining_sessions.find_one({'session_id':session_id,'status':'active'})
    if not session:
        raise HTTPException(410,'This dining session has ended. Scan the table QR code again.')
    return t

@router.get('/t/{token}')
async def qr_landing(token:str):
    t=await db.tables.find_one({'qr_token':token})
    if not t or t.get('status')=='disabled':
        raise HTTPException(404,'Invalid or disabled table QR')
    if t.get('status')=='billing':
        raise HTTPException(409,'This table is being settled. Please ask staff for assistance.')
    now=datetime.now(timezone.utc)
    session_id=t.get('active_session_id') if t.get('status')=='occupied' else None
    session=await db.dining_sessions.find_one({'session_id':session_id,'status':'active'}) if session_id else None
    if not session:
        session_id=secrets.token_urlsafe(24)
        await db.dining_sessions.insert_one({
            'session_id':session_id,'table_no':t['table_no'],'table_id':str(t['_id']),
            'status':'active','opened_at':now,'last_seen_at':now
        })
        # Attach pre-existing active orders when migrating a table that predates session tracking.
        await db.orders.update_many(
            {'table_no':t['table_no'],'session_id':{'$exists':False},'order_status':{'$nin':['completed','cancelled']}},
            {'$set':{'session_id':session_id}}
        )
        await db.tables.update_one({'_id':t['_id']},{'$set':{
            'status':'occupied','active_session_id':session_id,'opened_at':now
        }})
    else:
        await db.dining_sessions.update_one({'session_id':session_id},{'$set':{'last_seen_at':now}})
    resp=RedirectResponse('/menu',status_code=307)
    resp.set_cookie('dining_session',session_id,max_age=12*3600,httponly=True,samesite='lax',secure=settings.ENV.lower()=='production',path='/')
    # Retire the legacy QR-token cookie; the permanent QR token is never used as a session credential.
    resp.delete_cookie('table_token',path='/')
    return resp

@router.get('/api/customer/table')
async def my_table(request:Request):
    t=await get_table(request)
    restaurant=await db.restaurant.find_one({'_id':'main'}) or {}
    return {
        'table_no':t['table_no'],'status':t['status'],
        'restaurant':{
            'name':restaurant.get('name') or 'QR DineOS',
            'tagline':restaurant.get('tagline',''),
            'logo_url':restaurant.get('logo_url',''),
            'cover_url':restaurant.get('cover_url',''),
            'phone':restaurant.get('phone',''),
            'gst_percent':float(restaurant.get('gst_percent',5) or 0)
        }
    }

@router.get('/api/customer/menu')
async def menu():
    cached=await redis.get('cache:menu')
    if cached:
        return json.loads(cached)
    cats=[{'_id':str(c['_id']),'name':c['name']} async for c in db.categories.find().sort('sort_order',1)]
    items=[]
    async for x in db.menu_items.find():
        items.append({
            '_id':str(x['_id']),'name':x['name'],'price':x['price'],
            'category_id':x['category_id'],'description':x.get('description',''),
            'extras':x.get('extras',[]),'is_veg':x.get('is_veg',True),
            'image_url':x.get('image_url',''),'is_available':bool(x.get('is_available',True))
        })
    data={'categories':cats,'items':items}
    await redis.setex('cache:menu',60,json.dumps(data))
    return data

@router.post('/api/customer/orders')
async def place_order(request:Request,payload:OrderIn):
    t=await get_table(request)
    session_id=request.cookies.get('dining_session')
    if payload.client_request_id:
        existing=await db.orders.find_one({'session_id':session_id,'client_request_id':payload.client_request_id})
        if existing:
            return {'ok':True,'order_no':existing['order_no'],'table_no':existing['table_no'],'grand_total':existing['grand_total'],'payment_method':existing['payment_method'],'payment_status':existing['payment_status'],'track_url':f"/order/{existing['order_no']}?token={existing['track_token']}",'customer_name':existing.get('customer_name',''),'items':existing.get('items',[]),'subtotal':existing.get('subtotal',existing['grand_total']),'discount':existing.get('discount',0),'gst':existing.get('gst',0),'note':existing.get('note','')}
    if payload.payment_method not in ('cod','online'):
        raise HTTPException(400,'Payment method must be cod or online')
    if not re.fullmatch(r'[6-9]\d{9}',payload.mobile.strip()):
        raise HTTPException(400,'Enter valid 10-digit mobile number')
    if not payload.items:
        raise HTTPException(400,'Cart is empty')
    key=f"order_rate:{session_id}"
    n=await redis.incr(key)
    if n==1: await redis.expire(key,600)
    if n>10: raise HTTPException(429,'Too many orders. Please call the waiter.')
    order_items=[]
    subtotal=0.0
    from bson import ObjectId
    for it in payload.items:
        try:
            item=await db.menu_items.find_one({'_id':ObjectId(it.menu_item_id),'is_available':True})
        except Exception:
            item=None
        if not item:
            raise HTTPException(400,'One item is sold out or invalid. Refresh the menu.')
        configured={str(x.get('name')):x for x in item.get('extras',[]) if isinstance(x,dict)}
        if len(set(it.extras))!=len(it.extras) or any(name not in configured for name in it.extras):
            raise HTTPException(400,'One selected extra is invalid. Refresh the menu.')
        selected_extras=[{'name':name,'price':round(float(configured[name].get('price',0)),2)} for name in it.extras]
        extras_total=sum(x['price'] for x in selected_extras)
        line=round((float(item['price'])+extras_total)*it.qty,2)
        subtotal+=line
        order_items.append({
            'menu_item_id':str(item['_id']),'name':item['name'],'price':float(item['price']),
            'extras':selected_extras,'qty':it.qty,'note':it.note[:120],
            'is_veg':item.get('is_veg',True),'line_total':line
        })
    discount=0.0
    coupon=''
    if payload.coupon_code:
        cp=await db.coupons.find_one({'code':payload.coupon_code.strip().upper(),'is_active':True})
        if not cp:
            raise HTTPException(400,'Invalid coupon')
        if subtotal<float(cp.get('min_amount',0)):
            raise HTTPException(400,'Coupon minimum not met')
        discount=round(subtotal*float(cp['percent'])/100,2)
        coupon=cp['code']
    taxable=max(0,subtotal-discount)
    restaurant=await db.restaurant.find_one({'_id':'main'}) or {}
    gst_rate=float(restaurant.get('gst_percent',5) or 0)
    if not 0<=gst_rate<=100:
        gst_rate=5
    gst=round(taxable*gst_rate/100,2)
    total=round(taxable+gst,2)
    order_date=datetime.now(IST).date()
    counter_key=f"order_counter:{order_date.isoformat()}"
    seq=await redis.incr(counter_key)
    if seq==1:
        await redis.expire(counter_key,172800)
    order_no=f"ORD-{order_date.strftime('%Y%m%d')}-{1000+seq}"
    track_token=secrets.token_urlsafe(24)
    now=datetime.now(timezone.utc)
    doc={
        'order_no':order_no,'table_no':t['table_no'],'table_id':str(t['_id']),
        'session_id':session_id,'client_request_id':payload.client_request_id or None,'customer_name':payload.customer_name.strip(),
        'mobile':payload.mobile.strip(),'items':order_items,'subtotal':round(subtotal,2),
        'discount':discount,'coupon_code':coupon,'gst':gst,'grand_total':total,
        'payment_method':payload.payment_method,'payment_status':'pending',
        'order_status':'placed','note':payload.note[:200],'track_token':track_token,
        'status_history':[{'status':'placed','at':now}],
        'created_at':now
    }
    track_url=f'/order/{order_no}?token={track_token}'
    await db.orders.insert_one(doc)
    # The order is persisted before ancillary notifications. A notification outage must not
    # turn a successfully-created order into an ambiguous checkout failure for the guest.
    from ..services.admin_notifications import notify_admin,notify_kitchen
    try: await notify_admin('order.new','New customer order',f"{order_no} · Table {t['table_no']} · ₹{total:.2f}",'Customer')
    except Exception: pass
    try: await notify_kitchen('order.new','New kitchen ticket',f"{order_no} · Table {t['table_no']} · {sum(x['qty'] for x in order_items)} item(s)")
    except Exception: pass
    try: await publish_order_event('new_order',doc)
    except Exception: pass
    try: await db.dining_sessions.update_one({'session_id':session_id},{'$set':{'last_order_at':now,'last_seen_at':now}})
    except Exception: pass
    try:
        await db.audit_logs.insert_one({'user':f"customer:{payload.mobile.strip()[-4:]}",'role':'customer','action':'order_placed','detail':f"{order_no} · Table {t['table_no']} · Rs.{total}",'at':now})
    except Exception: pass
    try: await redis.delete('cache:menu')
    except Exception: pass
    notification_order={**doc,'track_url':f"{settings.PUBLIC_BASE_URL.rstrip('/') if settings.PUBLIC_BASE_URL else str(request.base_url).rstrip('/')}{track_url}"}
    try: await notify_order_event('new_order',notification_order)
    except Exception: pass
    return {
        'ok':True,'order_no':order_no,'table_no':t['table_no'],
        'grand_total':total,'payment_method':payload.payment_method,
        'payment_status':'pending','track_url':track_url,
        'customer_name':doc['customer_name'],'items':order_items,
        'subtotal':doc['subtotal'],'discount':discount,'gst':gst,
        'note':doc['note']
    }

@router.get('/api/customer/orders/{order_no}')
async def track(order_no:str,token:str):
    o=await db.orders.find_one({'order_no':order_no,'track_token':token})
    if not o:
        raise HTTPException(404,'Order not found')
    exp=o.get('track_expires_at')
    if exp:
        if exp.tzinfo is None:
            exp=exp.replace(tzinfo=timezone.utc)
        if exp<datetime.now(timezone.utc):
            raise HTTPException(410,'Tracking link expired. Thank you for dining with us!')
    return {
        'customer_name':o.get('customer_name',''),'feedback_done':bool(o.get('feedback')),
        'order_no':o['order_no'],'table_no':o['table_no'],'items':o['items'],
        'subtotal':o.get('subtotal',o['grand_total']),'discount':o.get('discount',0),
        'gst':o.get('gst',0),'grand_total':o['grand_total'],
        'payment_method':o['payment_method'],'payment_status':o['payment_status'],
        'order_status':o['order_status'],'created_at':str(o['created_at']),
        'completed_at':str(o.get('completed_at','')),
        'status_history':[{'status':h.get('status',''),'at':str(h.get('at',''))} for h in o.get('status_history',[])],
        'table_completed':o.get('order_status')=='completed'
    }

class FeedbackIn(BaseModel):
    token:str
    rating:int=Field(ge=1,le=5)
    message:str=''

@router.post('/api/customer/orders/{order_no}/feedback')
async def feedback(order_no:str,payload:FeedbackIn):
    o=await db.orders.find_one({'order_no':order_no,'track_token':payload.token})
    if not o:
        raise HTTPException(404,'Order not found')
    if o.get('feedback'):
        raise HTTPException(409,'Feedback has already been submitted')
    if o.get('order_status') not in ('served','completed'):
        raise HTTPException(400,'Feedback is available after the order is served')
    exp=o.get('feedback_expires_at') or o.get('track_expires_at')
    if exp:
        if exp.tzinfo is None:
            exp=exp.replace(tzinfo=timezone.utc)
        if exp<datetime.now(timezone.utc):
            raise HTTPException(410,'Feedback link expired')
    now=datetime.now(timezone.utc)
    result=await db.orders.update_one(
        {'_id':o['_id'],'feedback':{'$exists':False}},
        {'$set':{'feedback':{'rating':payload.rating,'message':payload.message[:500],'at':now},'feedback_expires_at':now}}
    )
    if not result.modified_count:
        raise HTTPException(409,'Feedback has already been submitted')
    await db.feedback.insert_one({
        'order_no':o['order_no'],'table_no':o['table_no'],
        'rating':payload.rating,'comment':payload.message[:500],
        'source':'customer_tracking','created_at':now
    })
    return {'ok':True,'message':'Thank you for your feedback!'}
