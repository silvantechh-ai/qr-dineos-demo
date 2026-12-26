import httpx
from ..config import settings
async def send_whatsapp(number,text):
    # Evolution GO / Evolution API send text endpoint; adjust path if your build differs
    url=f"{settings.EVOLUTION_GO_URL}/message/sendText/{settings.EVOLUTION_INSTANCE}"
    headers={'apikey':settings.EVOLUTION_GO_API_KEY,'Content-Type':'application/json'}
    async with httpx.AsyncClient(timeout=15) as c:
        r=await c.post(url,headers=headers,json={'number':number,'text':text}); r.raise_for_status(); return r.json()
