import resend
from ..config import settings
async def send_email(to,subject,html):
    if not settings.RESEND_API_KEY: print('RESEND not configured',to,subject); return None
    resend.api_key=settings.RESEND_API_KEY
    return resend.Emails.send({'from':settings.EMAIL_FROM,'to':[to],'subject':subject,'html':html})
