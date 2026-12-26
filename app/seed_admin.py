import asyncio,getpass
from .database import db,init_db
from .security import hash_password,new_totp_secret,totp_uri
async def main():
    await init_db()
    for role in ['admin','kitchen']:
        username=input(f'{role} username: ').strip(); email=input(f'{role} email: ').strip().lower(); pw=getpass.getpass(f'{role} password: ')
        secret=new_totp_secret()
        await db.users.update_one({'username':username},{'$set':{'username':username,'email':email,'role':role,'password_hash':hash_password(pw),'totp_secret':secret,'is_active':True}},upsert=True)
        print(role,'2FA secret:',secret); print('Authenticator URI:',totp_uri(secret,username))
asyncio.run(main())
