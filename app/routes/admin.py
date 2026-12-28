
from fastapi import APIRouter,Depends,HTTPException,UploadFile,File,Form,Request
from fastapi.responses import StreamingResponse
from bson import ObjectId
from datetime import datetime,timezone
import io,secrets,qrcode,base64,json
from ..database import db,redis
from ..deps import require_role
from ..security import hash_password,new_totp_secret,totp_uri
router=APIRouter(prefix='/api/admin',tags=['admin'],dependencies=[Depends(require_role('admin'))])
def oid(x):
    try: return ObjectId(x)
    except: raise HTTPException(400,'Invalid id')
def clean(d):
    if not d: return d
    d=dict(d); d['_id']=str(d['_id']); return d
async def audit(user,action,detail=''):
    await db.audit_logs.insert_one({'user':user['username'],'action':action,'detail':detail,'at':datetime.now(timezone.utc)})
def parse_extras(raw):
    try: items=json.loads(raw or '[]')
    except Exception: raise HTTPException(400,'Extras must be valid JSON')
    if not isinstance(items,list) or len(items)>20: raise HTTPException(400,'Extras must be a list with at most 20 entries')
    normalized=[]
    for item in items:
        if not isinstance(item,dict) or not str(item.get('name','')).strip() or len(str(item.get('name','')))>60:
            raise HTTPException(400,'Each extra needs a name (maximum 60 characters)')
        try: price=float(item.get('price',-1))
        except (TypeError,ValueError): raise HTTPException(400,'Extra prices must be numeric')
        if price<0 or price>100000: raise HTTPException(400,'Extra price is out of range')
        normalized.append({'name':str(item['name']).strip(),'price':round(price,2)})
    if len({x['name'].casefold() for x in normalized})!=len(normalized): raise HTTPException(400,'Extra names must be unique per item')
    return normalized
# Dashboard stats
@router.get('/dashboard')
async def dashboard():
    # All dashboard figures are calculated from persisted MongoDB records.
    kitchen_status = {
        'new': await db.orders.count_documents({'order_status': 'placed'}),
        'preparing': await db.orders.count_documents({'order_status': 'preparing'}),
        'ready': await db.orders.count_documents({'order_status': 'ready'}),
    }
    return {
        'categories': await db.categories.count_documents({}),
        'menu_items': await db.menu_items.count_documents({}),
        'tables': await db.tables.count_documents({}),
        'staff': await db.users.count_documents({}),
        'available_items': await db.menu_items.count_documents({'is_available': True}),
        'occupied_tables': await db.tables.count_documents({'status': 'occupied'}),
        'total_orders': await db.orders.count_documents({}),
        'pending_orders': await db.orders.count_documents({'order_status': {'$in': ['placed', 'preparing', 'ready']}}),
        'customers': len(await db.orders.distinct('mobile')),
        'kitchen_status': kitchen_status,
    }
# Categories CRUD
@router.get('/categories')
async def list_categories(): return [clean(x) async for x in db.categories.find().sort('sort_order',1)]
@router.post('/categories')
async def create_category(request:Request,name:str=Form(...),sort_order:int=Form(0)):
    user=await require_role('admin')(request)
    if await db.categories.find_one({'name':name}): raise HTTPException(409,'Category exists')
    r=await db.categories.insert_one({'name':name.strip(),'sort_order':sort_order,'created_at':datetime.now(timezone.utc)})
    await redis.delete('cache:menu'); await audit(user,'create_category',name); return {'id':str(r.inserted_id)}
@router.put('/categories/{id}')
async def update_category(request:Request,id:str,name:str=Form(...),sort_order:int=Form(0)):
    user=await require_role('admin')(request)
    result=await db.categories.update_one({'_id':oid(id)},{'$set':{'name':name.strip(),'sort_order':sort_order}})
    if not result.matched_count: raise HTTPException(404,'Category not found')
    await redis.delete('cache:menu'); await audit(user,'update_category',name); return {'ok':True}
@router.delete('/categories/{id}')
async def delete_category(request:Request,id:str):
    user=await require_role('admin')(request)
    if await db.menu_items.count_documents({'category_id':id}): raise HTTPException(409,'Category has menu items')
    result=await db.categories.delete_one({'_id':oid(id)})
    if not result.deleted_count: raise HTTPException(404,'Category not found')
    await redis.delete('cache:menu'); await audit(user,'delete_category',id); return {'ok':True}
# Menu CRUD + validated image upload (jpg/png/webp, max 2MB, stored as data check only; save file to static/uploads)
@router.get('/menu')
async def list_menu(): return [clean(x) async for x in db.menu_items.find().sort('name',1)]
@router.post('/menu')
async def create_menu(request:Request,name:str=Form(...),price:float=Form(...),category_id:str=Form(...),description:str=Form(''),extras:str=Form('[]'),is_veg:bool=Form(True),is_available:bool=Form(True),image:UploadFile|None=File(None)):
    user=await require_role('admin')(request)
    if price<0: raise HTTPException(400,'Invalid price')
    if not await db.categories.find_one({'_id':oid(category_id)}): raise HTTPException(400,'Select a valid category')
    image_url=''
    if image and image.filename:
        if image.content_type not in ('image/jpeg','image/png','image/webp'): raise HTTPException(400,'Only JPG/PNG/WEBP allowed')
        data=await image.read()
        if len(data)>2*1024*1024: raise HTTPException(400,'Image max 2MB')
        image_url='data:'+image.content_type+';base64,'+base64.b64encode(data).decode()
    extra_list=parse_extras(extras)
    doc={'name':name.strip(),'price':price,'category_id':category_id,'description':description,'extras':extra_list,'is_veg':is_veg,'is_available':is_available,'image_url':image_url,'created_at':datetime.now(timezone.utc)}
    r=await db.menu_items.insert_one(doc); await redis.delete('cache:menu'); await audit(user,'create_menu_item',name); return {'id':str(r.inserted_id),'image_url':image_url}
@router.patch('/menu/{id}/availability')
async def toggle_menu(request:Request,id:str,is_available:bool=Form(...)):
    user=await require_role('admin')(request)
    result=await db.menu_items.update_one({'_id':oid(id)},{'$set':{'is_available':is_available}})
    if not result.matched_count: raise HTTPException(404,'Menu item not found')
    await redis.delete('cache:menu'); await audit(user,'toggle_menu_availability',f'{id} · {is_available}'); return {'ok':True}
@router.put('/menu/{id}')
async def update_menu(request:Request,id:str,name:str=Form(...),price:float=Form(...),category_id:str=Form(...),description:str=Form(''),extras:str=Form('[]'),is_veg:bool=Form(True),is_available:bool=Form(True),image:UploadFile|None=File(None)):
    user=await require_role('admin')(request)
    if price<0: raise HTTPException(400,'Invalid price')
    if not await db.categories.find_one({'_id':oid(category_id)}): raise HTTPException(400,'Select a valid category')
    extra_list=parse_extras(extras)
    upd={'name':name,'price':price,'category_id':category_id,'description':description,'extras':extra_list,'is_veg':is_veg,'is_available':is_available}
    if image and image.filename:
        if image.content_type not in ('image/jpeg','image/png','image/webp'): raise HTTPException(400,'Only JPG/PNG/WEBP allowed')
        data=await image.read()
        if len(data)>2*1024*1024: raise HTTPException(400,'Image max 2MB')
        upd['image_url']='data:'+image.content_type+';base64,'+base64.b64encode(data).decode()
    result=await db.menu_items.update_one({'_id':oid(id)},{'$set':upd})
    if not result.matched_count: raise HTTPException(404,'Menu item not found')
    await redis.delete('cache:menu'); await audit(user,'update_menu_item',name); return {'ok':True}
@router.delete('/menu/{id}')
async def delete_menu(request:Request,id:str):
    user=await require_role('admin')(request)
    result=await db.menu_items.delete_one({'_id':oid(id)})
    if not result.deleted_count: raise HTTPException(404,'Menu item not found')
    await redis.delete('cache:menu'); await audit(user,'delete_menu_item',id); return {'ok':True}
# Tables + QR
@router.get('/tables')
async def list_tables(): return [clean(x) async for x in db.tables.find().sort('table_no',1)]
@router.post('/tables/generate')
async def generate_tables(request:Request,count:int=Form(...)):
    user=await require_role('admin')(request)
    if not 1<=count<=200: raise HTTPException(400,'Count 1-200')
    created=0
    for n in range(1,count+1):
        if not await db.tables.find_one({'table_no':n}):
            await db.tables.insert_one({'table_no':n,'qr_token':secrets.token_urlsafe(16),'status':'free','created_at':datetime.now(timezone.utc)}); created+=1
    await audit(user,'generate_tables',f'Created {created} table(s)')
    return {'created':created}
@router.post('/tables/{id}/regenerate-qr')
async def regen_qr(request:Request,id:str):
    # Printed table QR codes are permanent. Use the table disable/enable controls
    # for access management; do not invalidate physical QR labels during billing close.
    await require_role('admin')(request)
    table=await db.tables.find_one({'_id':oid(id)})
    if not table: raise HTTPException(404,'Table not found')
    raise HTTPException(409,'Permanent table QR codes cannot be regenerated. Disable the table if access must be blocked.')
@router.patch('/tables/{id}/status')
async def table_status(request:Request,id:str,status:str=Form(...)):
    user=await require_role('admin')(request)
    if status not in ('free','occupied','billing','disabled'): raise HTTPException(400,'Invalid status')
    table=await db.tables.find_one({'_id':oid(id)})
    if not table: raise HTTPException(404,'Table not found')
    if status=='free' and table.get('active_session_id'): raise HTTPException(409,'Close and settle this table from Billing before marking it free')
    table=await db.tables.find_one({'_id':oid(id)})
    if not table: raise HTTPException(404,'Table not found')
    if status=='free' and table.get('active_session_id'): raise HTTPException(409,'Close and settle this table from Billing before marking it free')
    result=await db.tables.update_one({'_id':oid(id)},{'$set':{'status':status}})
    if not result.matched_count: raise HTTPException(404,'Table not found')
    await audit(user,'update_table_status',f'{id} · {status}'); return {'ok':True}
@router.get('/tables/{id}/qr.png')
async def table_qr(id:str,request:Request):
    t=await db.tables.find_one({'_id':oid(id)})
    if not t: raise HTTPException(404,'Table not found')
    url=f"{str(request.base_url).rstrip('/')}/t/{t['qr_token']}"
    img=qrcode.make(url); buf=io.BytesIO(); img.save(buf,format='PNG'); buf.seek(0)
    return StreamingResponse(buf,media_type='image/png',headers={'Content-Disposition':f"attachment; filename=table-{t['table_no']}-qr.png"})
# Staff management (admin creates kitchen/cashier/waiter, returns 2FA secret once)
@router.get('/staff')
async def list_staff(): return [clean(x) async for x in db.users.find({},{'password_hash':0,'totp_secret':0})]
@router.post('/staff')
async def create_staff(request:Request,username:str=Form(...),email:str=Form(...),password:str=Form(...),role:str=Form(...)):
    user=await require_role('admin')(request)
    if role not in ('kitchen','cashier','waiter','admin'): raise HTTPException(400,'Invalid role')
    if await db.users.find_one({'$or':[{'username':username},{'email':email.lower()}]}): raise HTTPException(409,'Username/email exists')
    secret=new_totp_secret()
    await db.users.insert_one({'username':username,'email':email.lower(),'role':role,'password_hash':hash_password(password),'totp_secret':secret,'is_active':True,'created_at':datetime.now(timezone.utc)})
    await audit(user,'create_staff',f'{username} · {role}')
    return {'ok':True,'totp_secret':secret,'totp_uri':totp_uri(secret,username),'note':'Show this 2FA secret to staff once only'}
@router.patch('/staff/{id}/active')
async def staff_active(request:Request,id:str,is_active:bool=Form(...)):
    user=await require_role('admin')(request)
    result=await db.users.update_one({'_id':oid(id)},{'$set':{'is_active':is_active}})
    if not result.matched_count: raise HTTPException(404,'Staff member not found')
    await audit(user,'update_staff_active',f'{id} · {is_active}'); return {'ok':True}
@router.post('/staff/{id}/reset-2fa')
async def reset_2fa(request:Request,id:str):
    user=await require_role('admin')(request)
    u=await db.users.find_one({'_id':oid(id)})
    if not u: raise HTTPException(404,'Staff member not found')
    secret=new_totp_secret()
    await db.users.update_one({'_id':oid(id)},{'$set':{'totp_secret':secret}})
    await audit(user,'reset_staff_2fa',u['username'])
    return {'totp_secret':secret,'totp_uri':totp_uri(secret,u['username'])}


# Strict Admin + Restaurant Profile
@router.get('/profile')
async def get_profile(request:Request):
    user=await require_role('admin')(request)
    me=await db.users.find_one({'username':user['username']},{'password_hash':0,'totp_secret':0}) or {}
    rest=await db.restaurant.find_one({'_id':'main'}) or {'name':'QR DineOS Demo Restaurant','tagline':'Fresh and Hot','phone':'','whatsapp':'','email':'','address':'','gstin':'','fssai':'','opening_time':'09:00','closing_time':'23:00','gst_percent':5,'currency':'INR','upi_id':'','logo_url':''}
    rest=dict(rest); rest['_id']='main'
    return {'admin':clean(me),'restaurant':rest}
@router.put('/profile')
async def update_profile(request:Request,name:str=Form(''),email:str=Form(''),mobile:str=Form(''),designation:str=Form(''),address:str=Form(''),shift:str=Form('')):
    user=await require_role('admin')(request)
    await db.users.update_one({'username':user['username']},{'$set':{'name':name.strip(),'email':email.strip().lower(),'mobile':mobile.strip(),'designation':designation.strip(),'address':address.strip(),'shift':shift.strip()}})
    await audit(user,'update_admin_profile'); return {'ok':True}
@router.put('/restaurant')
async def update_restaurant(request:Request,name:str=Form(...),tagline:str=Form(''),phone:str=Form(''),whatsapp:str=Form(''),email:str=Form(''),address:str=Form(''),gstin:str=Form(''),fssai:str=Form(''),opening_time:str=Form('09:00'),closing_time:str=Form('23:00'),gst_percent:float=Form(5),upi_id:str=Form(''),website:str=Form(''),city:str=Form(''),state:str=Form(''),pincode:str=Form(''),cuisine:str=Form(''),cover_url:str=Form(''),instagram:str=Form(''),facebook:str=Form(''),delivery_charge:float=Form(0),packing_charge:float=Form(0),min_order:float=Form(0),logo:UploadFile|None=File(None)):
    user=await require_role('admin')(request)
    doc={'name':name.strip(),'tagline':tagline,'phone':phone,'whatsapp':whatsapp,'email':email,'address':address,'gstin':gstin,'fssai':fssai,'opening_time':opening_time,'closing_time':closing_time,'gst_percent':gst_percent,'currency':'INR','upi_id':upi_id,'website':website,'city':city,'state':state,'pincode':pincode,'cuisine':cuisine,'cover_url':cover_url,'instagram':instagram,'facebook':facebook,'delivery_charge':delivery_charge,'packing_charge':packing_charge,'min_order':min_order,'updated_at':datetime.now(timezone.utc)}
    if logo and logo.filename:
        if logo.content_type not in ('image/jpeg','image/png','image/webp'): raise HTTPException(400,'Logo JPG/PNG/WEBP only')
        data=await logo.read()
        if len(data)>1024*1024: raise HTTPException(400,'Logo max 1MB')
        doc['logo_url']='data:'+logo.content_type+';base64,'+base64.b64encode(data).decode()
    await db.restaurant.update_one({'_id':'main'},{'$set':doc},{'upsert':True})
    await audit(user,'update_restaurant_profile',name); return {'ok':True}
@router.put('/staff/{id}')
async def update_staff(request:Request,id:str,name:str=Form(''),email:str=Form(...),mobile:str=Form(''),role:str=Form(...),shift:str=Form('Day Shift'),is_active:bool=Form(True),password:str=Form('')):
    user=await require_role('admin')(request)
    if role not in ('kitchen','cashier','waiter','admin'): raise HTTPException(400,'Invalid role')
    upd={'name':name,'email':email.lower(),'mobile':mobile,'role':role,'shift':shift,'is_active':is_active}
    if password:
        if len(password)<8: raise HTTPException(400,'Staff password minimum 8 characters')
        upd['password_hash']=hash_password(password)
    result=await db.users.update_one({'_id':oid(id)},{'$set':upd})
    if not result.matched_count: raise HTTPException(404,'Staff member not found')
    await audit(user,'update_staff',f'{id} · {role}')
    return {'ok':True,'message':'Staff updated'+(' and password reset' if password else '')}
@router.delete('/staff/{id}')
async def delete_staff(request:Request,id:str):
    user=await require_role('admin')(request)
    target=await db.users.find_one({'_id':oid(id)})
    if target and target['username']==user['username']: raise HTTPException(400,'You cannot delete your own admin account')
    result=await db.users.delete_one({'_id':oid(id)})
    if not result.deleted_count: raise HTTPException(404,'Staff member not found')
    await audit(user,'delete_staff',target['username'] if target else id); return {'ok':True}
@router.get('/orders/live')
async def live_orders():
    out=[]
    async for o in db.orders.find({'order_status':{'$nin':['completed','cancelled']}}).sort('created_at',-1):
        x=clean(o); x.pop('track_token',None); x['created_at']=str(o['created_at']); out.append(x)
    return out


# Admin notification inbox
@router.get('/notifications')
async def list_notifications(request:Request):
    user=await require_role('admin')(request)
    rows=[]
    async for item in db.notifications.find().sort('created_at',-1).limit(60):
        item['_id']=str(item['_id'])
        item['is_read']=user['username'] in item.get('read_by',[])
        item.pop('read_by',None)
        item['created_at']=str(item.get('created_at',''))
        rows.append(item)
    return {'items':rows,'unread':sum(1 for item in rows if not item['is_read'])}

@router.post('/notifications/{id}/read')
async def mark_notification_read(request:Request,id:str):
    user=await require_role('admin')(request)
    result=await db.notifications.update_one({'_id':oid(id)},{'$addToSet':{'read_by':user['username']}})
    if not result.matched_count: raise HTTPException(404,'Notification not found')
    return {'ok':True}

@router.post('/notifications/read-all')
async def mark_all_notifications_read(request:Request):
    user=await require_role('admin')(request)
    await db.notifications.update_many({}, {'$addToSet':{'read_by':user['username']}})
    return {'ok':True}
