
from fastapi import FastAPI,Request,Depends
from fastapi.responses import HTMLResponse,RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from .database import init_db
from .deps import require_role
from .routes.auth import router as auth_router
from .routes.admin import router as admin_router
from .routes.customer import router as customer_router
from .routes.kitchen import router as kitchen_router
from .routes.billing import admin as billing_router, pay as payment_router
from .routes.automation import router as automation_router
from .routes.reports import router as reports_router
app=FastAPI(title='QR DineOS - Restaurant QR Ordering Demo')
templates=Jinja2Templates(directory='templates')
app.mount('/static',StaticFiles(directory='static'),name='static')
for r in [auth_router,admin_router,customer_router,kitchen_router,billing_router,payment_router,automation_router,reports_router]:
    app.include_router(r)
@app.middleware('http')
async def security_headers(request,call_next):
    r=await call_next(request);r.headers['X-Content-Type-Options']='nosniff';r.headers['X-Frame-Options']='DENY';r.headers['Referrer-Policy']='same-origin';return r
@app.on_event('startup')
async def startup():await init_db()
@app.get('/',response_class=HTMLResponse)
async def home(request:Request):return templates.TemplateResponse('home.html',{'request':request})
@app.get('/health')
async def health():return {'ok':True,'app':'QR DineOS Demo'}
@app.get('/admin/login',response_class=HTMLResponse)
async def admin_login(request:Request):return templates.TemplateResponse('login.html',{'request':request,'role':'admin','title':'Admin Login','google':True})
@app.get('/kitchen/login',response_class=HTMLResponse)
async def kitchen_login(request:Request):return templates.TemplateResponse('login.html',{'request':request,'role':'kitchen','title':'Kitchen Login','google':False})
@app.get('/admin',response_class=HTMLResponse)
async def admin_home(request:Request,user=Depends(require_role('admin'))):return templates.TemplateResponse('admin.html',{'request':request,'user':user})
@app.get('/kitchen',response_class=HTMLResponse)
async def kitchen_home(request:Request,user=Depends(require_role('kitchen','admin'))):return templates.TemplateResponse('kitchen.html',{'request':request,'user':user})
@app.get('/admin/billing',response_class=HTMLResponse)
async def billing_page(request:Request,user=Depends(require_role('admin','cashier'))):return templates.TemplateResponse('billing.html',{'request':request,'user':user})
@app.get('/admin/feedback',response_class=HTMLResponse)
async def feedback_page(request:Request,user=Depends(require_role('admin'))):return templates.TemplateResponse('feedback.html',{'request':request,'user':user})
@app.get('/admin/reports',response_class=HTMLResponse)
async def reports_page(request:Request,user=Depends(require_role('admin'))):return templates.TemplateResponse('reports.html',{'request':request,'user':user})
@app.get('/admin/qr-print',response_class=HTMLResponse)
async def qr_print(request:Request,user=Depends(require_role('admin'))):return templates.TemplateResponse('qr_print.html',{'request':request,'user':user})
@app.get('/menu',response_class=HTMLResponse)
async def menu_page(request:Request):return templates.TemplateResponse('menu.html',{'request':request})
@app.get('/order/{order_no}',response_class=HTMLResponse)
async def order_page(request:Request,order_no:str):return templates.TemplateResponse('order.html',{'request':request,'order_no':order_no})
