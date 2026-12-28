from fastapi import APIRouter,Depends,HTTPException,Form,Request
from bson import ObjectId
from datetime import datetime,timezone,timedelta
import hmac,hashlib,httpx
from ..database import db
from ..deps import require_role
from ..config import settings
from ..services.automation import trigger_feedback
from ..services.realtime import publish_order_event
from ..services.admin_notifications import notify_admin

admin=APIRouter(prefix='/api/admin/billing',tags=['billing'],dependencies=[Depends(require_role('admin','cashier'))])
pay=APIRouter(tags=['payment'])

def clean(o):
    o=dict(o)
    o['_id']=str(o['_id'])
    o.pop('track_token',None)
    o['created_at']=str(o.get('created_at',''))
    return o

def _session_query(table):
    session_id=table.get('active_session_id')
    if session_id:
        return {'table_no':table['table_no'],'session_id':session_id,'order_status':{'$nin':['completed','cancelled']}}
    return {'table_no':table['table_no'],'order_status':{'$nin':['completed','cancelled']}}

@admin.get('/tables')
async def billing_tables():
    out=[]
    async for t in db.tables.find().sort('table_no',1):
        query=_session_query(t)
        orders=[o async for o in db.orders.find(query)]
        total=sum(float(o.get('grand_total',0)) for o in orders)
        pending=sum(float(o.get('grand_total',0)) for o in orders if o.get('payment_status')!='paid')
        out.append({
            '_id':str(t['_id']),'table_no':t['table_no'],'status':t['status'],
            'orders':len(orders),'bill_total':round(total,2),
            'pending_amount':round(pending,2),
            'payment_status':'paid' if orders and pending==0 else 'pending' if orders else 'no_bill',
            'methods':list(set(o.get('payment_method','cod') for o in orders))
        })
    return out

@admin.get('/tables/{table_no}')
async def table_bill(table_no:int):
    table=await db.tables.find_one({'table_no':table_no})
    if not table:
        raise HTTPException(404,'Table not found')
    orders=[clean(o) async for o in db.orders.find(_session_query(table)).sort('created_at',1)]
    return {
        'table_no':table_no,'orders':orders,
        'bill_total':round(sum(float(o.get('grand_total',0)) for o in orders),2),
        'pending_amount':round(sum(float(o.get('grand_total',0)) for o in orders if o.get('payment_status')!='paid'),2)
    }

@admin.patch('/orders/{id}/mark-paid')
async def mark_paid(request:Request,id:str,method:str=Form('cod')):
    if method not in ('cod','upi_counter','card_counter'):
        raise HTTPException(400,'Invalid method')
    try:
        oid=ObjectId(id)
    except Exception:
        raise HTTPException(400,'Invalid order id')
    user=await require_role('admin','cashier')(request)
    existing=await db.orders.find_one({'_id':oid})
    if not existing or existing.get('payment_status')!='pending' or existing.get('order_status')=='cancelled':
        raise HTTPException(400,'Order is not pending or cannot be settled')
    if existing.get('payment_method')=='online':
        raise HTTPException(400,'Online payments must be verified by Razorpay and cannot be marked paid manually')
    now=datetime.now(timezone.utc)
    r=await db.orders.update_one(
        {'_id':oid,'payment_status':'pending','order_status':{'$nin':['cancelled']},'payment_method':{'$ne':'online'}},
        {'$set':{'payment_status':'paid','paid_method':method,'paid_by':user['username'],'paid_at':now}}
    )
    if not r.modified_count:
        raise HTTPException(400,'Order is not pending or cannot be settled')
    order=await db.orders.find_one({'_id':oid})
    await db.audit_logs.insert_one({'user':user['username'],'role':user['role'],'action':'payment_marked_paid','detail':f"{order['order_no']} · Table {order['table_no']} · {method}",'at':now})
    await notify_admin('payment.paid','Payment received',f"{order['order_no']} · Table {order['table_no']} · {method}",user['username'])
    return {'ok':True}

@admin.patch('/tables/{table_no}/mark-all-paid')
async def mark_all(request:Request,table_no:int,method:str=Form('cod')):
    if method not in ('cod','upi_counter','card_counter'):
        raise HTTPException(400,'Invalid method')
    table=await db.tables.find_one({'table_no':table_no})
    if not table:
        raise HTTPException(404,'Table not found')
    user=await require_role('admin','cashier')(request)
    online_pending=await db.orders.count_documents({**_session_query(table),'payment_status':'pending','payment_method':'online'})
    if online_pending:
        raise HTTPException(400,'Online payment is still pending. Razorpay must verify it before the full table can be marked paid.')
    now=datetime.now(timezone.utc)
    r=await db.orders.update_many(
        {**_session_query(table),'payment_status':'pending','payment_method':{'$ne':'online'}},
        {'$set':{'payment_status':'paid','paid_method':method,'paid_by':user['username'],'paid_at':now}}
    )
    await db.audit_logs.insert_one({'user':user['username'],'role':user['role'],'action':'table_marked_all_paid','detail':f"Table {table_no} · {r.modified_count} order(s) · {method}",'at':now})
    await notify_admin('payment.paid','Table settlement recorded',f"Table {table_no} · {r.modified_count} order(s) · {method}",user['username'])
    return {'ok':True,'updated':r.modified_count}

@admin.post('/tables/{table_no}/close')
async def close_table(request:Request,table_no:int):
    user=await require_role('admin','cashier')(request)
    table=await db.tables.find_one({'table_no':table_no})
    if not table:
        raise HTTPException(404,'Table not found')
    query=_session_query(table)
    pending=await db.orders.count_documents({**query,'payment_status':'pending'})
    if pending:
        raise HTTPException(400,f'{pending} order(s) still have pending payment. Collect payment first.')
    unserved=await db.orders.count_documents({**query,'order_status':{'$ne':'served'}})
    if unserved:
        raise HTTPException(400,f'{unserved} order(s) are not served yet. Complete kitchen service before closing the table.')
    now=datetime.now(timezone.utc)
    closing_orders=[o async for o in db.orders.find(query)]
    await db.orders.update_many(
        query,
        {'$set':{'order_status':'completed','completed_at':now,'track_expires_at':now+timedelta(hours=24)},
         '$push':{'status_history':{'status':'completed','by':user['username'],'at':now}}}
    )
    session_id=table.get('active_session_id')
    if session_id:
        await db.dining_sessions.update_one(
            {'session_id':session_id,'status':'active'},
            {'$set':{'status':'closed','closed_at':now,'closed_by':user['username']}}
        )
    # Permanent printed QR token is deliberately preserved. Only the active dining session is ended.
    await db.tables.update_one(
        {'_id':table['_id'],'active_session_id':session_id} if session_id else {'_id':table['_id']},
        {'$set':{'status':'free','closed_at':now},'$unset':{'active_session_id':'','opened_at':''}}
    )
    await db.audit_logs.insert_one({
        'user':user['username'],'action':'table_closed','role':user['role'],
        'detail':f"Table {table_no} settled; dining session closed; permanent QR retained",
        'at':now
    })
    await notify_admin('table.closed','Table closed',f"Table {table_no} is settled and available for the next guest.",user['username'])
    for order in closing_orders:
        try:
            await trigger_feedback(order)
        except Exception:
            pass
        await publish_order_event('order_status',{**order,'order_status':'completed','completed_at':now})
    return {'ok':True,'message':f'Table {table_no} closed. Permanent QR is unchanged and the next scan starts a fresh session.'}

@admin.patch('/orders/{id}/cancel')
async def cancel(request:Request,id:str,reason:str=Form(...)):
    try:
        oid=ObjectId(id)
    except Exception:
        raise HTTPException(400,'Invalid order id')
    user=await require_role('admin','cashier')(request)
    o=await db.orders.find_one({'_id':oid})
    if not o or o.get('payment_status')=='paid':
        raise HTTPException(400,'Paid order cannot cancel. Refund required.')
    now=datetime.now(timezone.utc)
    await db.orders.update_one(
        {'_id':oid,'order_status':{'$nin':['completed','cancelled']}},
        {'$set':{'order_status':'cancelled','cancel_reason':reason,'cancelled_by':user['username']},
         '$push':{'status_history':{'status':'cancelled','by':user['username'],'at':now}}}
    )
    await db.audit_logs.insert_one({'user':user['username'],'role':user['role'],'action':'order_cancelled','detail':f"{o['order_no']} · Table {o['table_no']} · {reason[:160]}",'at':now})
    return {'ok':True}

@pay.post('/api/customer/payment/{order_no}/create')
async def create_pay(order_no:str,token:str):
    if not settings.RAZORPAY_KEY_ID or not settings.RAZORPAY_KEY_SECRET:
        raise HTTPException(503,'Razorpay is not configured.')
    o=await db.orders.find_one({'order_no':order_no,'track_token':token,'payment_status':'pending'})
    if not o:
        raise HTTPException(404,'Pending order not found')
    if o.get('razorpay_order_id'):
        return {'key_id':settings.RAZORPAY_KEY_ID,'razorpay_order_id':o['razorpay_order_id'],'amount':int(o['grand_total']*100),'currency':'INR','order_no':order_no,'table_no':o['table_no']}
    async with httpx.AsyncClient(auth=(settings.RAZORPAY_KEY_ID,settings.RAZORPAY_KEY_SECRET),timeout=20) as c:
        r=await c.post('https://api.razorpay.com/v1/orders',json={'amount':int(o['grand_total']*100),'currency':'INR','receipt':order_no})
        if r.status_code>=400:
            raise HTTPException(502,'Razorpay could not create the payment order')
        data=r.json()
    await db.orders.update_one({'_id':o['_id'],'payment_status':'pending'},{'$set':{'razorpay_order_id':data['id'],'payment_method':'online'}})
    return {'key_id':settings.RAZORPAY_KEY_ID,'razorpay_order_id':data['id'],'amount':data['amount'],'currency':data.get('currency','INR'),'order_no':order_no,'table_no':o['table_no']}

@pay.post('/api/customer/payment/verify')
async def verify(request:Request,razorpay_order_id:str=Form(...),razorpay_payment_id:str=Form(...),razorpay_signature:str=Form(...)):
    if not settings.RAZORPAY_KEY_SECRET:
        raise HTTPException(503,'Razorpay verification is not configured')
    exp=hmac.new(settings.RAZORPAY_KEY_SECRET.encode(),f'{razorpay_order_id}|{razorpay_payment_id}'.encode(),hashlib.sha256).hexdigest()
    if not hmac.compare_digest(exp,razorpay_signature):
        raise HTTPException(400,'Invalid Razorpay signature')
    order=await db.orders.find_one({'razorpay_order_id':razorpay_order_id})
    if not order:
        raise HTTPException(404,'Payment order not found')
    if order.get('payment_status')=='paid':
        return {'ok':True,'already_paid':True}
    now=datetime.now(timezone.utc)
    result=await db.orders.update_one(
        {'_id':order['_id'],'razorpay_order_id':razorpay_order_id,'payment_status':'pending'},
        {'$set':{'payment_status':'paid','paid_method':'online','razorpay_payment_id':razorpay_payment_id,'paid_at':now,'paid_by':'razorpay'}}
    )
    if result.modified_count:
        await db.audit_logs.insert_one({'user':'razorpay','role':'system','action':'payment_marked_paid','detail':f"{order['order_no']} · Table {order['table_no']} · online",'at':now})
        await notify_admin('payment.paid','Online payment received',f"{order['order_no']} · Table {order['table_no']}",'Razorpay')
    return {'ok':True}

@pay.post('/api/webhook/razorpay')
async def webhook(request:Request):
    body=await request.body()
    sig=request.headers.get('x-razorpay-signature','')
    if not settings.RAZORPAY_WEBHOOK_SECRET or not hmac.compare_digest(hmac.new(settings.RAZORPAY_WEBHOOK_SECRET.encode(),body,hashlib.sha256).hexdigest(),sig):
        raise HTTPException(400,'Invalid webhook')
    data=await request.json()
    if data.get('event')=='payment.captured':
        payment=data['payload']['payment']['entity']
        order=await db.orders.find_one({'razorpay_order_id':payment['order_id']})
        if order and order.get('payment_status')!='paid':
            now=datetime.now(timezone.utc)
            await db.orders.update_one({'_id':order['_id'],'payment_status':'pending'},{'$set':{
                'payment_status':'paid','paid_method':'online','razorpay_payment_id':payment['id'],
                'paid_at':now,'paid_by':'razorpay'
            }})
            await db.audit_logs.insert_one({'user':'razorpay','role':'system','action':'payment_marked_paid','detail':f"{order['order_no']} · Table {order['table_no']} · online webhook",'at':now})
            await notify_admin('payment.paid','Online payment received',f"{order['order_no']} · Table {order['table_no']}",'Razorpay')
    return {'ok':True}
