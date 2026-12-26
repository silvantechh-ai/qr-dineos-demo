
import httpx
from ..config import settings
from .whatsapp_evolution import send_whatsapp
from .email_resend import send_email
async def trigger_feedback(order):
    """Called after table close. Preferred: n8n waits 10 min then Evolution GO WhatsApp.
       Fallback: direct Evolution GO if n8n URL not configured."""
    payload={'event':'bill_closed','order_no':order['order_no'],'table_no':order['table_no'],
    'customer_name':order['customer_name'],'mobile':order['mobile'],'grand_total':order['grand_total'],
    'message':f"Hi {order['customer_name']}, thanks for dining at Table {order['table_no']}! Bill {order['order_no']} Rs.{order['grand_total']} paid. How was your experience? Reply with rating 1 to 5."}
    if settings.N8N_WEBHOOK_URL:
        try:
            async with httpx.AsyncClient(timeout=10) as c:
                await c.post(settings.N8N_WEBHOOK_URL,json=payload,headers={'x-webhook-secret':settings.N8N_WEBHOOK_SECRET})
            return 'n8n'
        except Exception as e:
            print('n8n trigger failed, direct WhatsApp fallback',e)
    try:
        await send_whatsapp('91'+order['mobile'],payload['message']);return 'evolution_direct'
    except Exception as e:
        print('WhatsApp feedback failed',e);return 'failed'
async def alert_owner(text,subject='QR DineOS Alert'):
    if settings.OWNER_WHATSAPP:
        try: await send_whatsapp(settings.OWNER_WHATSAPP,text)
        except Exception as e: print('owner whatsapp alert failed',e)
    if settings.OWNER_EMAIL:
        try: await send_email(settings.OWNER_EMAIL,subject,f'<p>{text}</p>')
        except Exception as e: print('owner email alert failed',e)
