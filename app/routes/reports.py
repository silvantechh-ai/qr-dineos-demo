
from fastapi import APIRouter,Depends,HTTPException,Form
from datetime import datetime,timezone,timedelta
from collections import Counter
from ..database import db
from ..deps import require_role
router=APIRouter(prefix='/api/admin',tags=['reports'],dependencies=[Depends(require_role('admin'))])
@router.get('/reports/sales')
async def sales(days:int=7):
    start=datetime.now(timezone.utc)-timedelta(days=days)
    orders=[o async for o in db.orders.find({'created_at':{'$gte':start},'payment_status':'paid'})]
    items=Counter();revenue=Counter()
    for o in orders:
        for i in o['items']:items[i['name']]+=i['qty'];revenue[i['name']]+=i['line_total']
    return {'days':days,'total_sales':round(sum(o['grand_total'] for o in orders),2),'paid_orders':len(orders),
    'cod_sales':round(sum(o['grand_total'] for o in orders if o.get('paid_method') in ('cod','upi_counter','card_counter')),2),
    'online_sales':round(sum(o['grand_total'] for o in orders if o.get('paid_method')=='online'),2),
    'cancelled_orders':await db.orders.count_documents({'created_at':{'$gte':start},'order_status':'cancelled'}),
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
async def create_coupon(code:str=Form(...),percent:float=Form(...),min_amount:float=Form(0),is_active:bool=Form(True)):
    if not 1<=percent<=90:raise HTTPException(400,'Percent 1-90')
    code=code.strip().upper()
    if await db.coupons.find_one({'code':code}):raise HTTPException(409,'Coupon exists')
    await db.coupons.insert_one({'code':code,'percent':percent,'min_amount':min_amount,'is_active':is_active});return {'ok':True}
@router.delete('/coupons/{code}')
async def delete_coupon(code:str):await db.coupons.delete_one({'code':code.upper()});return {'ok':True}
