
from fastapi import APIRouter,Request,HTTPException,Depends
from pydantic import BaseModel,Field
from datetime import datetime,timezone,timedelta
from ..database import db
from ..config import settings
from ..deps import require_role
from ..services.automation import alert_owner
from ..services.email_resend import send_email
router=APIRouter(tags=['automation'])
class FeedbackIn(BaseModel):
    mobile:str; rating:int=Field(ge=1,le=5); comment:str=''; order_no:str=''
def check_secret(request:Request):
    if request.headers.get('x-webhook-secret')!=settings.N8N_WEBHOOK_SECRET:
        raise HTTPException(401,'Invalid webhook secret')
@router.post('/api/webhook/n8n/feedback')
async def feedback_webhook(request:Request,payload:FeedbackIn):
    check_secret(request)
    mobile=payload.mobile[-10:]
    order=None
    if payload.order_no:
        order=await db.orders.find_one({'order_no':payload.order_no})
    if not order:
        order=await db.orders.find_one({'mobile':mobile,'order_status':'completed'},sort=[('created_at',-1)])
    doc={'mobile':mobile,'rating':payload.rating,'comment':payload.comment[:500],
    'order_no':order['order_no'] if order else payload.order_no,
    'table_no':order['table_no'] if order else None,'source':'whatsapp_evolution_n8n',
    'created_at':datetime.now(timezone.utc)}
    await db.feedback.insert_one(doc)
    if payload.rating<=2:
        await alert_owner(f"Bad rating {payload.rating}/5 from {mobile}, Table {doc['table_no']}, Order {doc['order_no']}. Comment: {payload.comment}",'Bad Feedback Alert - QR DineOS')
    return {'ok':True,'reply':'Thank you for your feedback!' if payload.rating>=4 else 'Sorry for the experience. Our manager will contact you.'}
@router.get('/api/admin/feedback',dependencies=[Depends(require_role('admin'))])
async def list_feedback():
    out=[]
    async for f in db.feedback.find().sort('created_at',-1).limit(200):
        f=dict(f);f['_id']=str(f['_id']);f['created_at']=str(f['created_at']);out.append(f)
    avg=round(sum(x['rating'] for x in out)/len(out),2) if out else 0
    return {'average_rating':avg,'total':len(out),'feedback':out}
async def daily_data():
    start=datetime.now(timezone.utc).replace(hour=0,minute=0,second=0,microsecond=0)
    orders=[o async for o in db.orders.find({'created_at':{'$gte':start},'payment_status':'paid'})]
    return {'date':str(start.date()),'paid_orders':len(orders),'total_sales':round(sum(o['grand_total'] for o in orders),2),
    'cod_sales':round(sum(o['grand_total'] for o in orders if o.get('paid_method') in ('cod','upi_counter','card_counter')),2),
    'online_sales':round(sum(o['grand_total'] for o in orders if o.get('paid_method')=='online'),2),
    'pending_orders':await db.orders.count_documents({'payment_status':'pending','order_status':{'$nin':['completed','cancelled']}})}
@router.get('/api/reports/daily')
async def daily_report(request:Request):
    # n8n cron calls with secret, admin can also call with session via separate route below
    check_secret(request);return await daily_data()
@router.post('/api/admin/reports/email-daily',dependencies=[Depends(require_role('admin'))])
async def email_daily():
    d=await daily_data()
    html=f"<h2>Daily Sales Report {d['date']}</h2><p>Total Sales: Rs.{d['total_sales']}</p><p>COD/Counter: Rs.{d['cod_sales']}</p><p>Online: Rs.{d['online_sales']}</p><p>Paid Orders: {d['paid_orders']}</p><p>Pending Orders: {d['pending_orders']}</p>"
    if settings.OWNER_EMAIL: await send_email(settings.OWNER_EMAIL,f"Daily Report {d['date']} - QR DineOS",html)
    return {'ok':True,'report':d}
