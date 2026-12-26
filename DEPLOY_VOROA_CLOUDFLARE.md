# Deploy: GitHub -> Voroa -> Cloudflare (Demo)
1. GitHub: create private/public repo `qr-dineos-demo` under silvantechh-ai, upload this code. Never upload .env.
2. MongoDB Atlas: free cluster, database user, Network Access allow 0.0.0.0/0 for demo, copy connection string.
3. Voroa: New Web Service -> Connect GitHub repo -> Docker runtime -> Starter/always-on if client demo, free Nano sleeps after 15 min.
4. Voroa: create Redis Key Value store, copy its URL.
5. Voroa Environment Variables (paste there, never in chat/GitHub):
   ENV=production, DEMO_MODE=true, SECRET_KEY=<long random>, MONGO_URI=<Atlas string>, MONGO_DB=qr_dineos_demo, REDIS_URL=<Voroa KV url>, N8N_WEBHOOK_SECRET=<long random>
   Optional later: GOOGLE_*, RAZORPAY_*, RESEND_*, EVOLUTION_*, N8N_WEBHOOK_URL, OWNER_WHATSAPP, OWNER_EMAIL
6. Deploy. Open Voroa URL, check /health.
7. Seed demo data: Voroa shell/console if available: python -m app.seed_demo
   If no shell, run seed from your laptop with same MONGO_URI/REDIS_URL in local .env.
8. Cloudflare: add domain (only if client gives domain), DNS CNAME @/www to Voroa target shown in Voroa custom domain screen, SSL Full.
   For portfolio demo without domain, Voroa URL is enough. Put that URL in GitHub README Live Demo.
9. Test: home page -> admin login -> QR print -> open table QR link -> order COD -> kitchen login -> preparing/ready -> admin billing mark paid -> close table.
