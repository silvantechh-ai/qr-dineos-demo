# Phase 6 Automation
Close Table -> FastAPI triggers n8n webhook (x-webhook-secret) -> n8n Wait 10 min -> Evolution GO WhatsApp feedback message. If n8n URL empty/fails, direct Evolution GO fallback.
Customer reply flow: Evolution GO incoming webhook -> n8n parse rating 1-5 -> POST /api/webhook/n8n/feedback header x-webhook-secret, body {mobile,rating,comment,order_no}. Rating <=2 instant owner WhatsApp + Resend email alert.
Admin /admin/feedback average rating + list + Email Daily Report button.
Daily report API for n8n cron: GET /api/reports/daily with x-webhook-secret header.
Import n8n/feedback-workflow.json in n8n, activate, copy Production Webhook URL to .env N8N_WEBHOOK_URL.
.env needed: N8N_WEBHOOK_URL, N8N_WEBHOOK_SECRET (same in n8n), EVOLUTION_GO_URL/API_KEY/INSTANCE, RESEND_API_KEY, EMAIL_FROM, OWNER_WHATSAPP, OWNER_EMAIL.
Evolution GO instance must be connected by scanning WhatsApp QR in Evolution manager.
