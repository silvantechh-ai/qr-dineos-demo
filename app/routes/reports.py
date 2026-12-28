
from fastapi import APIRouter,Depends,HTTPException,Form,Request
from datetime import datetime,timezone,timedelta
from collections import Counter
from ..database import db
from ..deps import require_role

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

router=APIRouter(prefix='/api/admin',tags=['reports'],dependencies=[Depends(require_role('admin'))])
@router.get('/reports/sales')
async def sales(days:int=1,start_date:str='',end_date:str=''):
    bstart,bend,opening,closing=await _business_window()
    if start_date and end_date:
        sd=datetime.strptime(start_date,'%Y-%m-%d').replace(tzinfo=IST)
        ed=datetime.strptime(end_date,'%Y-%m-%d').replace(tzinfo=IST)
        oh,om=_parse_hm(opening,(9,0)); ch,cm=_parse_hm(closing,(23,0))
        start=sd.replace(hour=oh,minute=om); end=ed.replace(hour=ch,minute=cm)
        if end<=ed.replace(hour=oh,minute=om): end+=timedelta(days=1)
        label=f'Custom {start_date} to {end_date}'
    elif days==1:
        start,end,label=bstart,bend,'Today (business day)'
    elif days==7:
        start,end,label=bstart-timedelta(days=6),bend,'Last 7 days'
    elif days==30:
        start,end,label=bstart-timedelta(days=29),bend,'Last 30 days'
    else:
        start,end,label=bstart-timedelta(days=max(days-1,0)),bend,f'Last {days} days'
    su,eu=start.astimezone(timezone.utc),end.astimezone(timezone.utc)
    allpaid=[o async for o in db.orders.find({'payment_status':'paid'})]
    def when(o):
        t=o.get('paid_at') or o.get('created_at')
        return t.replace(tzinfo=timezone.utc) if t and t.tzinfo is None else t
    orders=[o for o in allpaid if when(o) and su<=when(o)<eu]
    items=Counter();revenue=Counter()
    for o in orders:
        for i in o.get('items',[]):items[i['name']]+=i['qty'];revenue[i['name']]+=i['line_total']
    return {'days':days,'label':label,'from_ist':start.strftime('%d %b %Y %I:%M %p'),'to_ist':end.strftime('%d %b %Y %I:%M %p'),
    'opening_time':opening,'closing_time':closing,'timezone':'Asia/Kolkata (IST)',
    'total_sales':round(sum(o['grand_total'] for o in orders),2),'paid_orders':len(orders),
    'cod_sales':round(sum(o['grand_total'] for o in orders if o.get('paid_method') in ('cod','upi_counter','card_counter')),2),
    'online_sales':round(sum(o['grand_total'] for o in orders if o.get('paid_method')=='online'),2),
    'pending_orders':await db.orders.count_documents({'payment_status':'pending','order_status':{'$nin':['cancelled','completed']}}),
    'cancelled_orders':await db.orders.count_documents({'created_at':{'$gte':su,'$lt':eu},'order_status':'cancelled'}),
    'top_items':[{'name':k,'qty':v,'revenue':round(revenue[k],2)} for k,v in items.most_common(10)]}
@router.get('/audit-logs')
async def audit_logs():
    out=[]
    async for x in db.audit_logs.find().sort('at',-1).limit(200):
        x=dict(x);x['_id']=str(x['_id']);x['at']=str(x.get('at'));out.append(x)
    # also payment/cancel actions from orders for staff theft tracking
    async for o in db.orders.find({'$or':[{'paid_by':{'$exists':True}},{'cancelled_by':{'$exists':True}}]}).sort('created_at',-1).limit(100):
        out.append({'user':o.get('paid_by') or o.get('cancelled_by'),'action':'payment_paid' if o.get('paid_by') else 'order_cancelled','detail':f"{o['order_no']} Table {o['table_no']} Rs.{o['grand_total']} {o.get('cancel_reason','')}",'at':str(o.get('paid_at') or o['created_at'])})
    return out
@router.get('/coupons')
async def coupons():
    return [{**c,'_id':str(c['_id'])} async for c in db.coupons.find()]
@router.post('/coupons')
async def create_coupon(request:Request,code:str=Form(...),percent:float=Form(...),min_amount:float=Form(0),is_active:bool=Form(True)):
    user=await require_role('admin')(request)
    if not 1<=percent<=90:raise HTTPException(400,'Percent 1-90')
    if min_amount<0:raise HTTPException(400,'Minimum amount cannot be negative')
    code=code.strip().upper()
    if await db.coupons.find_one({'code':code}):raise HTTPException(409,'Coupon exists')
    await db.coupons.insert_one({'code':code,'percent':percent,'min_amount':min_amount,'is_active':is_active,'created_at':datetime.now(timezone.utc)})
    await db.audit_logs.insert_one({'user':user['username'],'role':user['role'],'action':'create_coupon','detail':f'{code} · {percent}%','at':datetime.now(timezone.utc)})
    return {'ok':True}
@router.delete('/coupons/{code}')
async def delete_coupon(request:Request,code:str):
    user=await require_role('admin')(request)
    result=await db.coupons.delete_one({'code':code.upper()})
    if not result.deleted_count: raise HTTPException(404,'Coupon not found')
    await db.audit_logs.insert_one({'user':user['username'],'role':user['role'],'action':'delete_coupon','detail':code.upper(),'at':datetime.now(timezone.utc)})
    return {'ok':True}
