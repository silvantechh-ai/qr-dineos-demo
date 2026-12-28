from fastapi import APIRouter, Depends, HTTPException, Form, Request
from bson import ObjectId
from datetime import datetime, timezone, timedelta
import hmac
import hashlib
import httpx
import secrets

from ..database import db
from ..deps import require_role
from ..config import settings

admin = APIRouter(
    prefix='/api/admin/billing',
    tags=['billing'],
    dependencies=[Depends(require_role('admin', 'cashier'))],
)
pay = APIRouter(tags=['payment'])


def parse_oid(value: str) -> ObjectId:
    try:
        return ObjectId(value)
    except Exception:
        raise HTTPException(400, 'Invalid order or table id')


def clean(order):
    order = dict(order)
    order['_id'] = str(order['_id'])
    order.pop('track_token', None)
    order['created_at'] = str(order.get('created_at', ''))
    return order


async def audit(user, action: str, detail: str = ''):
    now = datetime.now(timezone.utc)
    await db.audit_logs.insert_one({
        'user': user['username'],
        'role': user.get('role', ''),
        'action': action,
        'detail': detail,
        'at': now,
    })


@admin.get('/tables')
async def billing_tables():
    out = []
    async for table in db.tables.find().sort('table_no', 1):
        orders = [order async for order in db.orders.find({
            'table_no': table['table_no'],
            'order_status': {'$nin': ['completed', 'cancelled']},
        })]
        total = sum(order.get('grand_total', 0) for order in orders)
        pending = sum(order.get('grand_total', 0) for order in orders if order.get('payment_status') != 'paid')
        out.append({
            '_id': str(table['_id']),
            'table_no': table['table_no'],
            'status': table.get('status', 'free'),
            'orders': len(orders),
            'bill_total': round(total, 2),
            'pending_amount': round(pending, 2),
            'payment_status': 'paid' if orders and pending == 0 else 'pending' if orders else 'no_bill',
            'methods': list({order.get('payment_method', '') for order in orders}),
        })
    return out


@admin.get('/tables/{table_no}')
async def table_bill(table_no: int):
    orders = [clean(order) async for order in db.orders.find({
        'table_no': table_no,
        'order_status': {'$nin': ['completed', 'cancelled']},
    }).sort('created_at', 1)]
    return {
        'table_no': table_no,
        'orders': orders,
        'bill_total': round(sum(order.get('grand_total', 0) for order in orders), 2),
        'pending_amount': round(sum(order.get('grand_total', 0) for order in orders if order.get('payment_status') != 'paid'), 2),
    }


@admin.patch('/orders/{id}/mark-paid')
async def mark_paid(request: Request, id: str, method: str = Form('cod')):
    if method not in ('cod', 'upi_counter', 'card_counter'):
        raise HTTPException(400, 'Invalid payment method')
    user = await require_role('admin', 'cashier')(request)
    now = datetime.now(timezone.utc)
    result = await db.orders.update_one(
        {'_id': parse_oid(id), 'payment_status': 'pending', 'order_status': {'$nin': ['cancelled', 'completed']}},
        {'$set': {'payment_status': 'paid', 'paid_method': method, 'paid_by': user['username'], 'paid_at': now},
         '$push': {'payment_history': {'method': method, 'by': user['username'], 'at': now}}},
    )
    if not result.modified_count:
        raise HTTPException(409, 'Order is not pending or is already closed')
    await audit(user, 'payment_marked_paid', f'Order {id}; method={method}')
    return {'ok': True}


@admin.patch('/tables/{table_no}/mark-all-paid')
async def mark_all(request: Request, table_no: int, method: str = Form('cod')):
    if method not in ('cod', 'upi_counter', 'card_counter'):
        raise HTTPException(400, 'Invalid payment method')
    user = await require_role('admin', 'cashier')(request)
    now = datetime.now(timezone.utc)
    result = await db.orders.update_many(
        {'table_no': table_no, 'payment_status': 'pending', 'order_status': {'$nin': ['completed', 'cancelled']}},
        {'$set': {'payment_status': 'paid', 'paid_method': method, 'paid_by': user['username'], 'paid_at': now},
         '$push': {'payment_history': {'method': method, 'by': user['username'], 'at': now}}},
    )
    await audit(user, 'table_marked_all_paid', f'Table {table_no}; count={result.modified_count}; method={method}')
    return {'ok': True, 'updated': result.modified_count}


@admin.post('/tables/{table_no}/close')
async def close_table(request: Request, table_no: int):
    user = await require_role('admin', 'cashier')(request)
    table = await db.tables.find_one({'table_no': table_no})
    if not table:
        raise HTTPException(404, 'Table not found')
    active_query = {'table_no': table_no, 'order_status': {'$nin': ['completed', 'cancelled']}}
    pending = await db.orders.count_documents({**active_query, 'payment_status': 'pending'})
    if pending:
        raise HTTPException(409, f'{pending} order(s) still have payment pending. Collect payment first.')

    now = datetime.now(timezone.utc)
    # Keep the completed tracking page available for 24 hours so customers can
    # see the final state and submit feedback. Rotating the QR immediately
    # invalidates the old table-entry link/cookie for any new orders.
    tracking_expires = now + timedelta(hours=24)
    result = await db.orders.update_many(
        active_query,
        {'$set': {'order_status': 'completed', 'completed_at': now, 'track_expires_at': tracking_expires},
         '$push': {'status_history': {'status': 'completed', 'by': user['username'], 'at': now}}},
    )
    new_token = secrets.token_urlsafe(32)
    await db.tables.update_one(
        {'_id': table['_id']},
        {'$set': {'status': 'free', 'closed_at': now, 'qr_token': new_token}},
    )
    await audit(user, 'table_closed', f'Table {table_no}; completed_orders={result.modified_count}; old QR token rotated; tracking valid until {tracking_expires.isoformat()}')
    return {
        'ok': True,
        'message': f'Table {table_no} closed. Previous QR entry is invalid; completed order tracking remains available for 24 hours.',
        'tracking_expires_at': tracking_expires.isoformat(),
    }


@admin.patch('/orders/{id}/cancel')
async def cancel(request: Request, id: str, reason: str = Form(...)):
    user = await require_role('admin', 'cashier')(request)
    order_id = parse_oid(id)
    order = await db.orders.find_one({'_id': order_id})
    if not order:
        raise HTTPException(404, 'Order not found')
    if order.get('payment_status') == 'paid':
        raise HTTPException(409, 'Paid order cannot be cancelled until a refund is recorded.')
    if order.get('order_status') in ('completed', 'cancelled'):
        raise HTTPException(409, 'Order is already closed')
    now = datetime.now(timezone.utc)
    await db.orders.update_one(
        {'_id': order_id, 'payment_status': 'pending', 'order_status': {'$nin': ['completed', 'cancelled']}},
        {'$set': {'order_status': 'cancelled', 'cancel_reason': reason.strip()[:300], 'cancelled_by': user['username'], 'cancelled_at': now},
         '$push': {'status_history': {'status': 'cancelled', 'by': user['username'], 'at': now}}},
    )
    await audit(user, 'order_cancelled', f"{order.get('order_no', id)}; reason={reason.strip()[:200]}")
    return {'ok': True}


@pay.post('/api/customer/payment/{order_no}/create')
async def create_pay(order_no: str, token: str):
    if not settings.RAZORPAY_KEY_ID or not settings.RAZORPAY_KEY_SECRET:
        raise HTTPException(503, 'Online payment is not configured')
    order = await db.orders.find_one({'order_no': order_no, 'track_token': token, 'payment_status': 'pending'})
    if not order:
        raise HTTPException(404, 'Pending order not found')
    async with httpx.AsyncClient(auth=(settings.RAZORPAY_KEY_ID, settings.RAZORPAY_KEY_SECRET), timeout=20) as client:
        response = await client.post(
            'https://api.razorpay.com/v1/orders',
            json={'amount': int(round(order['grand_total'] * 100)), 'currency': 'INR', 'receipt': order_no},
        )
        if response.status_code >= 400:
            raise HTTPException(502, 'Payment provider could not create the payment order')
        data = response.json()
    await db.orders.update_one(
        {'_id': order['_id'], 'payment_status': 'pending'},
        {'$set': {'razorpay_order_id': data['id'], 'payment_method': 'online'}},
    )
    return {
        'key_id': settings.RAZORPAY_KEY_ID,
        'razorpay_order_id': data['id'],
        'amount': data['amount'],
        'order_no': order_no,
        'table_no': order['table_no'],
    }


@pay.post('/api/customer/payment/verify')
async def verify(razorpay_order_id: str = Form(...), razorpay_payment_id: str = Form(...), razorpay_signature: str = Form(...)):
    if not settings.RAZORPAY_KEY_SECRET:
        raise HTTPException(503, 'Online payment verification is not configured')
    expected = hmac.new(
        settings.RAZORPAY_KEY_SECRET.encode(),
        f'{razorpay_order_id}|{razorpay_payment_id}'.encode(),
        hashlib.sha256,
    ).hexdigest()
    if not hmac.compare_digest(expected, razorpay_signature):
        raise HTTPException(400, 'Invalid payment signature')

    order = await db.orders.find_one({'razorpay_order_id': razorpay_order_id, 'payment_status': 'pending'})
    if not order:
        raise HTTPException(404, 'Matching pending payment order not found')
    now = datetime.now(timezone.utc)
    result = await db.orders.update_one(
        {'_id': order['_id'], 'razorpay_order_id': razorpay_order_id, 'payment_status': 'pending'},
        {'$set': {'payment_status': 'paid', 'paid_method': 'online', 'razorpay_payment_id': razorpay_payment_id, 'paid_at': now},
         '$push': {'payment_history': {'method': 'online', 'provider_payment_id': razorpay_payment_id, 'at': now}}},
    )
    if not result.modified_count:
        raise HTTPException(409, 'Payment was already processed or order state changed')
    await db.audit_logs.insert_one({
        'user': 'razorpay',
        'role': 'system',
        'action': 'online_payment_verified',
        'detail': f"{order['order_no']}; payment_id={razorpay_payment_id}",
        'at': now,
    })
    return {'ok': True, 'order_no': order['order_no'], 'payment_status': 'paid'}


@pay.post('/api/webhook/razorpay')
async def webhook(request: Request):
    body = await request.body()
    signature = request.headers.get('x-razorpay-signature', '')
    if not settings.RAZORPAY_WEBHOOK_SECRET:
        raise HTTPException(503, 'Payment webhook is not configured')
    expected = hmac.new(settings.RAZORPAY_WEBHOOK_SECRET.encode(), body, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, signature):
        raise HTTPException(400, 'Invalid webhook signature')

    data = await request.json()
    if data.get('event') == 'payment.captured':
        payment = data.get('payload', {}).get('payment', {}).get('entity', {})
        provider_order_id = payment.get('order_id')
        payment_id = payment.get('id')
        if provider_order_id and payment_id:
            now = datetime.now(timezone.utc)
            order = await db.orders.find_one({'razorpay_order_id': provider_order_id, 'payment_status': 'pending'})
            if order:
                await db.orders.update_one(
                    {'_id': order['_id'], 'payment_status': 'pending'},
                    {'$set': {'payment_status': 'paid', 'paid_method': 'online', 'razorpay_payment_id': payment_id, 'paid_at': now},
                     '$push': {'payment_history': {'method': 'online', 'provider_payment_id': payment_id, 'source': 'webhook', 'at': now}}},
                )
                await db.audit_logs.insert_one({
                    'user': 'razorpay',
                    'role': 'system',
                    'action': 'online_payment_webhook_captured',
                    'detail': f"{order['order_no']}; payment_id={payment_id}",
                    'at': now,
                })
    return {'ok': True}
