
from fastapi import APIRouter,Depends,HTTPException,Form,Request
from bson import ObjectId
from datetime import datetime,timezone
import hmac,hashlib,httpx,secrets
from datetime import timedelta
from ..database import db
from ..deps import require_role
from ..config import settings
from ..services.automation import trigger_feedback
admin=APIRouter(prefix='/api/admin/billing',tags=['billing'],dependencies=[Depends(require_role('admin','cashier'))])
pay=APIRouter(tags=['payment'])
def clean(o):
    o=dict(o);o['_id']=str(o['_id']);o.pop('track_token',None);o['created_at']=str(o['created_at']);return o
@admin.get('/tables')
async def billing_tables():
    out=[]
    async for t in db.tables.find().sort('table_no',1):
        orders=[o async for o in db.orders.find({'table_no':t['table_no'],'order_status':{'$nin':['completed','cancelled']}})]
        total=sum(o['grand_total'] for o in orders);pending=sum(o['grand_total'] for o in orders if o['payment_status']!='paid')
        out.append({'_id':str(t['_id']),'table_no':t['table_no'],'status':t['status'],'orders':len(orders),'bill_total':round(total,2),'pending_amount':round(pending,2),'payment_status':'paid' if orders and pending==0 else 'pending' if orders else 'no_bill','methods':list(set(o['payment_method'] for o in orders))})
    return out
@admin.get('/tables/{table_no}')
async def table_bill(table_no:int):
    orders=[clean(o) async for o in db.orders.find({'table_no':table_no,'order_status':{'$nin':['completed','cancelled']}}).sort('created_at',1)]
    return {'table_no':table_no,'orders':orders,'bill_total':round(sum(o['grand_total'] for o in orders),2),'pending_amount':round(sum(o['grand_total'] for o in orders if o['payment_status']!='paid'),2)}
@admin.patch('/orders/{id}/mark-paid')
async def mark_paid(request:Request,id:str,method:str=Form('cod')):
    if method not in ('cod','upi_counter','card_counter'):raise HTTPException(400,'Invalid method')
    user=await require_role('admin','cashier')(request)
    now=datetime.now(timezone.utc)
    r=await db.orders.update_one({'_id':ObjectId(id),'payment_status':'pending'},{'$set':{'payment_status':'paid','paid_method':method,'paid_by':user['username'],'paid_at':now}})
    if not r.modified_count:raise HTTPException(400,'Order not pending')
    order=await db.orders.find_one({'_id':ObjectId(id)})
    await db.audit_logs.insert_one({'user':user['username'],'role':user['role'],'action':'payment_marked_paid','detail':f"{order['order_no']} · Table {order['table_no']} · {method}",'at':now})
    return {'ok':True}
@admin.patch('/tables/{table_no}/mark-all-paid')
async def mark_all(request:Request,table_no:int,method:str=Form('cod')):
    if method not in ('cod','upi_counter','card_counter'): raise HTTPException(400,'Invalid method')
    user=await require_role('admin','cashier')(request)
    now=datetime.now(timezone.utc)
    r=await db.orders.update_many({'table_no':table_no,'payment_status':'pending','order_status':{'$nin':['completed','cancelled']}},{'$set':{'payment_status':'paid','paid_method':method,'paid_by':user['username'],'paid_at':now}})
    await db.audit_logs.insert_one({'user':user['username'],'role':user['role'],'action':'table_marked_all_paid','detail':f'Table {table_no} · {r.modified_count} order(s) · {method}','at':now})
    return {'ok':True,'updated':r.modified_count}
@admin.post('/tables/{table_no}/close')
async def close_table(request:Request,table_no:int):
    user=await require_role('admin','cashier')(request)
    pending=await db.orders.count_documents({'table_no':table_no,'payment_status':'pending','order_status':{'$nin':['completed','cancelled']}})
    if pending:raise HTTPException(400,f'{pending} order(s) payment pending. Collect payment first.')
    now=datetime.now(timezone.utc)
    closing_orders=[o async for o in db.orders.find({'table_no':table_no,'order_status':{'$nin':['completed','cancelled']}})]
    await db.orders.update_many({'table_no':table_no,'order_status':{'$nin':['completed','cancelled']}},{'$set':{'order_status':'completed','completed_at':now,'track_expires_at':now+timedelta(hours=24)},'$push':{'status_history':{'status':'completed','by':user['username'],'at':now}}})
    # Rotate QR token on close so the old QR and any stale table cookie are invalid.
    await db.tables.update_one({'table_no':table_no},{'$set':{'status':'free','closed_at':now,'qr_token':secrets.token_urlsafe(24)}})
    await db.audit_logs.insert_one({'user':user['username'],'action':'table_closed','role':user['role'],'detail':f'Table {table_no} settled; QR token rotated and tracking expired','at':now})
    for order in closing_orders:
        try: await trigger_feedback(order)
        except Exception: pass
    return {'ok':True,'message':f'Table {table_no} closed, QR session expired, table is fresh and free'}
@admin.patch('/orders/{id}/cancel')
async def cancel(request:Request,id:str,reason:str=Form(...)):
    user=await require_role('admin','cashier')(request);o=await db.orders.find_one({'_id':ObjectId(id)})
    if not o or o['payment_status']=='paid':raise HTTPException(400,'Paid order cannot cancel. Refund required.')
    now=datetime.now(timezone.utc)
    await db.orders.update_one({'_id':ObjectId(id)},{'$set':{'order_status':'cancelled','cancel_reason':reason,'cancelled_by':user['username']},'$push':{'status_history':{'status':'cancelled','by':user['username'],'at':now}}})
    await db.audit_logs.insert_one({'user':user['username'],'role':user['role'],'action':'order_cancelled','detail':f"{o['order_no']} · Table {o['table_no']} · {reason[:160]}",'at':now})
    return {'ok':True}
@pay.post('/api/customer/payment/{order_no}/create')
async def create_pay(order_no:str,token:str):
    if not settings.RAZORPAY_KEY_ID:raise HTTPException(503,'Razorpay not configured in .env')
    o=await db.orders.find_one({'order_no':order_no,'track_token':token,'payment_status':'pending'})
    if not o:raise HTTPException(404,'Pending order not found')
    async with httpx.AsyncClient(auth=(settings.RAZORPAY_KEY_ID,settings.RAZORPAY_KEY_SECRET),timeout=20) as c:
        r=await c.post('https://api.razorpay.com/v1/orders',json={'amount':int(o['grand_total']*100),'currency':'INR','receipt':order_no})
        if r.status_code>=400:raise HTTPException(502,'Razorpay failed')
        d=r.json()
    await db.orders.update_one({'_id':o['_id']},{'$set':{'razorpay_order_id':d['id'],'payment_method':'online'}})
    return {'key_id':settings.RAZORPAY_KEY_ID,'razorpay_order_id':d['id'],'amount':d['amount'],'order_no':order_no,'table_no':o['table_no']}
@pay.post('/api/customer/payment/verify')
async def verify(razorpay_order_id:str=Form(...),razorpay_payment_id:str=Form(...),razorpay_signature:str=Form(...)):
    exp=hmac.new(settings.RAZORPAY_KEY_SECRET.encode(),f'{razorpay_order_id}|{razorpay_payment_id}'.encode(),hashlib.sha256).hexdigest()
    if not hmac.compare_digest(exp,razorpay_signature):raise HTTPException(400,'Invalid signature')
    await db.orders.update_one({'razorpay_order_id':razorpay_order_id},{'$set':{'payment_status':'paid','paid_method':'online','razorpay_payment_id':razorpay_payment_id,'paid_at':datetime.now(timezone.utc)}});return {'ok':True}
@pay.post('/api/webhook/razorpay')
async def webhook(request:Request):
    body=await request.body();sig=request.headers.get('x-razorpay-signature','')
    exp=hmac.new(settings.RAZORPAY_WEBHOOK_SECRET.encode(),body,hashlib.sha256).hexdigest()
    if not settings.RAZORPAY_WEBHOOK_SECRET or not hmac.compare_digest(exp,sig):raise HTTPException(400,'Invalid webhook')
    data=await request.json()
    if data.get('event')=='payment.captured':
        p=data['payload']['payment']['entity'];await db.orders.update_one({'razorpay_order_id':p['order_id']},{'$set':{'payment_status':'paid','paid_method':'online','razorpay_payment_id':p['id'],'paid_at':datetime.now(timezone.utc)}})
    return {'ok':True}
