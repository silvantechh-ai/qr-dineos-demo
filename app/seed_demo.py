
import asyncio,secrets
from .database import db,init_db,redis
from .security import hash_password,new_totp_secret
async def main():
    await init_db()
    for username,email,role,pw in [('admin','admin@demo.local','admin','demo1234'),('kitchen','kitchen@demo.local','kitchen','kitchen1234'),('cashier','cashier@demo.local','cashier','cashier1234')]:
        await db.users.update_one({'username':username},{'$set':{'username':username,'email':email,'role':role,'password_hash':hash_password(pw),'totp_secret':new_totp_secret(),'is_active':True}},upsert=True)
    cats={}
    for i,name in enumerate(['Starters','Main Course','Biryani','Breads','Beverages','Desserts']):
        await db.categories.update_one({'name':name},{'$set':{'name':name,'sort_order':i}},upsert=True)
        cats[name]=str((await db.categories.find_one({'name':name}))['_id'])
    items=[('Paneer Tikka',249,'Starters',True),('Chicken 65',299,'Starters',False),('Butter Chicken',349,'Main Course',False),('Paneer Butter Masala',289,'Main Course',True),('Dal Tadka',219,'Main Course',True),('Chicken Dum Biryani',329,'Biryani',False),('Veg Biryani',249,'Biryani',True),('Butter Naan',59,'Breads',True),('Garlic Naan',79,'Breads',True),('Sweet Lassi',99,'Beverages',True),('Cold Coffee',149,'Beverages',True),('Gulab Jamun (2 pc)',99,'Desserts',True)]
    for name,price,cat,veg in items:
        await db.menu_items.update_one({'name':name},{'$set':{'name':name,'price':price,'category_id':cats[cat],'description':'Demo item - fresh and tasty','is_veg':veg,'is_available':True,'image_url':''}},upsert=True)
    for n in range(1,11):
        old=await db.tables.find_one({'table_no':n})
        await db.tables.update_one({'table_no':n},{'$set':{'table_no':n,'status':old.get('status','free') if old else 'free','qr_token':old['qr_token'] if old else secrets.token_urlsafe(24)}},upsert=True)
    await db.coupons.update_one({'code':'FIRST10'},{'$set':{'code':'FIRST10','percent':10,'min_amount':299,'is_active':True}},upsert=True)
    await redis.delete('cache:menu')
    print('Demo ready: admin/demo1234, kitchen/kitchen1234, cashier/cashier1234, 2FA 000000 (DEMO_MODE=true only)')
    print('10 tables, 12 menu items, coupon FIRST10 created')
if __name__=='__main__':asyncio.run(main())
