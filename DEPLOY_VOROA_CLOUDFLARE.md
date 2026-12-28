# QR DineOS — Voroa + MongoDB Atlas + Redis + Cloudflare

## Runtime architecture
- Voroa Web Service: root Dockerfile; FastAPI serves the compiled React SPA and API.
- MongoDB Atlas: persistent operational database.
- Separate Redis provider: sessions, rate limits, menu cache and order counters.
- Cloudflare: DNS and HTTPS in front of the Voroa custom domain.
- Razorpay: test credentials only until signature, webhook and reconciliation tests pass.
- n8n + Evolution GO: immediate order/status notifications and delayed feedback workflow.

## Voroa environment variables
Set values in Voroa's environment panel only. Never commit .env or paste provider secrets into chat.

Required:
- ENV=production
- DEMO_MODE=false
- SECRET_KEY=<long random secret>
- MONGO_URI=<MongoDB Atlas URI>
- MONGO_DB=qr_dineos_demo
- REDIS_URL=<separate Redis provider URL>
- PUBLIC_BASE_URL=https://<your-public-domain>
- N8N_WEBHOOK_SECRET=<long random shared secret>

Optional integrations:
- N8N_ORDER_WEBHOOK_URL=<production URL for n8n/order-events-workflow.json>
- N8N_WEBHOOK_URL=<production URL for n8n/feedback-workflow.json>
- OWNER_WHATSAPP=<restaurant admin number>
- KITCHEN_WHATSAPP=<kitchen notification number>
- EVOLUTION_GO_URL=<Evolution GO base URL>
- EVOLUTION_GO_API_KEY=<Evolution GO API key>
- EVOLUTION_INSTANCE=<connected Evolution instance>
- RAZORPAY_KEY_ID=<test key id>
- RAZORPAY_KEY_SECRET=<test key secret>
- RAZORPAY_WEBHOOK_SECRET=<test webhook secret>
- RESEND_API_KEY=<Resend key>
- EMAIL_FROM=<verified sender>
- OWNER_EMAIL=<owner report recipient>

## First deployment
1. Connect this repository and intended branch to Voroa; use the root Dockerfile.
2. Create the Atlas database user and restrict Network Access to Voroa egress where available.
3. Set Voroa environment variables, deploy, and check /health.
4. Run the one-time demo seed only against the dedicated demo database when initial demo data is required. Never seed a live restaurant database.
5. Import and activate n8n/order-events-workflow.json and n8n/feedback-workflow.json. Configure the n8n environment values and matching Voroa webhook URLs.
6. Configure Cloudflare DNS to the exact target provided by Voroa. Use Full (strict) TLS once the origin certificate is valid.
7. Verify public health, Admin/Kitchen login, QR flow, notifications, tracking, billing, table close and feedback.

## Security and production notes
- Keep DEMO_MODE=false on any publicly accessible deployment. Demo TOTP bypass and demo credentials must not be exposed.
- Demo seeding now runs only when the users collection is empty, preventing restarts from resetting existing passwords or TOTP secrets.
- Razorpay stays in test mode until signatures, webhook idempotency, failed/cancelled payments and reconciliation are tested.
- Table close rotates the QR token immediately. The previous customer tracking link remains available for a 24-hour completed receipt/feedback window, then expires.
- CI validates backend compilation and frontend TypeScript/Vite build. It does not replace live integration or browser acceptance testing.