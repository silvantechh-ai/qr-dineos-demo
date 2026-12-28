from fastapi import APIRouter, Depends, HTTPException, Form, Request
from bson import ObjectId
from datetime import datetime, timezone, timedelta
from zoneinfo import ZoneInfo

from ..database import db, redis
from ..deps import require_role

IST = ZoneInfo('Asia/Kolkata')


def _parse_hm(value, default):
    try:
        hour, minute = str(value).split(':')[:2]
        return int(hour), int(minute)
    except Exception:
        return default


async def _business_window():
    restaurant = await db.restaurant.find_one({'_id': 'main'}) or {}
    oh, om = _parse_hm(restaurant.get('opening_time', '09:00'), (9, 0))
    ch, cm = _parse_hm(restaurant.get('closing_time', '23:00'), (23, 0))
    now = datetime.now(IST)
    start = now.replace(hour=oh, minute=om, second=0, microsecond=0)
    if now < start:
        start -= timedelta(days=1)
    end = start.replace(hour=ch, minute=cm)
    if end <= start:
        end += timedelta(days=1)
    return start, end, restaurant.get('opening_time', '09:00'), restaurant.get('closing_time', '23:00')


router = APIRouter(
    prefix='/api/kitchen',
    tags=['kitchen'],
    dependencies=[Depends(require_role('kitchen', 'admin'))],
)


def safe(order):
    # Deliberately exclude customer phone, payment data and bill totals.
    return {
        '_id': str(order['_id']),
        'order_no': order['order_no'],
        'table_no': order['table_no'],
        'items': [
            {'name': item['name'], 'qty': item['qty'], 'note': item.get('note', ''), 'is_veg': item.get('is_veg', True)}
            for item in order.get('items', [])
        ],
        'note': order.get('note', ''),
        'order_status': order['order_status'],
        'created_at': order['created_at'].isoformat() if hasattr(order.get('created_at'), 'isoformat') else str(order.get('created_at', '')),
    }


async def write_kitchen_audit(user, action, detail=''):
    await db.audit_logs.insert_one({
        'user': user['username'],
        'role': user.get('role', 'kitchen'),
        'action': action,
        'detail': detail,
        'at': datetime.now(timezone.utc),
    })


@router.get('/profile')
async def profile(request: Request):
    user = await require_role('kitchen', 'admin')(request)
    stored = await db.users.find_one(
        {'username': user['username']},
        {'password_hash': 0, 'totp_secret': 0},
    ) or {}
    return {
        'username': user.get('username', 'kitchen'),
        'role': user.get('role', 'kitchen'),
        'name': stored.get('name', user.get('username', 'Kitchen Staff')),
        'email': stored.get('email', ''),
        'mobile': stored.get('mobile', ''),
        'shift': stored.get('shift', 'Day Shift'),
        'designation': stored.get('designation', 'Kitchen Staff'),
        'address': stored.get('address', ''),
        'status': 'On Duty',
    }


@router.get('/orders')
async def active_orders():
    cursor = db.orders.find({
        'order_status': {'$in': ['placed', 'preparing', 'ready', 'served']},
    }).sort('created_at', 1)
    return [safe(order) async for order in cursor]


ALLOWED = {
    'placed': ['preparing', 'cancelled'],
    'preparing': ['ready'],
    'ready': ['served'],
    'served': [],
    'cancelled': [],
}


@router.patch('/orders/{id}/status')
async def update_status(request: Request, id: str, status: str = Form(...)):
    try:
        order_id = ObjectId(id)
    except Exception:
        raise HTTPException(400, 'Invalid order id')
    order = await db.orders.find_one({'_id': order_id})
    if not order:
        raise HTTPException(404, 'Order not found')
    if status not in ALLOWED.get(order['order_status'], []):
        raise HTTPException(409, f"Cannot move {order['order_status']} -> {status}")

    user = await require_role('kitchen')(request)
    now = datetime.now(timezone.utc)
    fields = {'order_status': status, 'updated_at': now}
    if status == 'served':
        fields['served_at'] = now
    result = await db.orders.update_one(
        {'_id': order_id, 'order_status': order['order_status']},
        {'$set': fields, '$push': {'status_history': {'status': status, 'by': user['username'], 'at': now}}},
    )
    if not result.modified_count:
        raise HTTPException(409, 'Order changed in another session. Refresh the kitchen board.')
    await write_kitchen_audit(user, 'kitchen_order_status_changed', f"{order['order_no']} table {order['table_no']}: {status}")
    return {'ok': True, 'order_no': order['order_no'], 'table_no': order['table_no'], 'status': status}


@router.get('/menu')
async def kitchen_menu():
    return [{
        '_id': str(item['_id']),
        'name': item['name'],
        'is_available': item.get('is_available', True),
        'is_veg': item.get('is_veg', True),
        'image_url': item.get('image_url', ''),
        'category_id': item.get('category_id', ''),
    } async for item in db.menu_items.find().sort('name', 1)]


@router.patch('/menu/{id}/availability')
async def sold_out(request: Request, id: str, is_available: bool = Form(...)):
    try:
        item_id = ObjectId(id)
    except Exception:
        raise HTTPException(400, 'Invalid menu item id')
    user = await require_role('kitchen', 'admin')(request)
    result = await db.menu_items.update_one(
        {'_id': item_id},
        {'$set': {'is_available': is_available, 'updated_at': datetime.now(timezone.utc)}},
    )
    if not result.matched_count:
        raise HTTPException(404, 'Menu item not found')
    await redis.delete('cache:menu')
    await write_kitchen_audit(user, 'kitchen_menu_availability_changed', f'{id}; available={is_available}')
    return {'ok': True, 'is_available': is_available}


@router.get('/summary')
async def summary():
    start, end, opening, closing = await _business_window()
    start_utc, end_utc = start.astimezone(timezone.utc), end.astimezone(timezone.utc)
    query = {
        'order_status': 'served',
        '$or': [
            {'served_at': {'$gte': start_utc, '$lt': end_utc}},
            {'served_at': {'$exists': False}, 'created_at': {'$gte': start_utc, '$lt': end_utc}},
        ],
    }
    served = [order async for order in db.orders.find(query)]
    return {
        'placed': await db.orders.count_documents({'order_status': 'placed'}),
        'preparing': await db.orders.count_documents({'order_status': 'preparing'}),
        'ready': await db.orders.count_documents({'order_status': 'ready'}),
        'served_today': len(served),
        'served_items': sum(item.get('qty', 0) for order in served for item in order.get('items', [])),
        'business_date': str(start.date()),
        'opening_time': opening,
        'closing_time': closing,
        'timezone': 'Asia/Kolkata (IST)',
    }
