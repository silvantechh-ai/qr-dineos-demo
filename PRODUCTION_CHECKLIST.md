# Production Checklist
[ ] Domain + HTTPS (Nginx/Caddy reverse proxy, cookie Secure works only on HTTPS with ENV=production)
[ ] .env strong SECRET_KEY, N8N_WEBHOOK_SECRET, Razorpay live keys, Resend domain verified DKIM/SPF
[ ] ADMIN_GOOGLE_WHITELIST only owner email, 2FA backup codes saved offline
[ ] MongoDB backup daily, Redis password if exposed, never expose Mongo/Redis ports publicly in production
[ ] Evolution GO WhatsApp number dedicated for restaurant, instance connected
[ ] n8n workflow activated, webhook URL production, secret header set
[ ] Razorpay webhook URL https://domain/api/webhook/razorpay, event payment.captured
[ ] Test full flow: QR scan -> COD order -> kitchen -> billing paid -> close -> WhatsApp feedback -> report
[ ] Test online payment with small amount, refund process understood
[ ] Print QR sheet /admin/qr-print, laminate table QR
[ ] Staff training: kitchen sound enable, cashier mark paid only after collecting, admin audit log check daily
Deploy: cp env.example .env, fill values, docker compose up -d --build, docker compose exec app python -m app.seed_admin
