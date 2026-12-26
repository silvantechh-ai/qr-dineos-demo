# QR DineOS — Restaurant QR Table Ordering System

Complete client demo project by **Silvan Tech** (`github.com/silvantechh-ai`) — junior developer portfolio project.

**Live Demo:** _add Voroa URL here after deploy_
**Demo Login:** Admin `admin / demo1234 / 2FA 000000` · Kitchen `kitchen / kitchen1234 / 2FA 000000` (only when `DEMO_MODE=true`)

## What it does
Customer scans table QR → sees menu → orders → pays COD or Online (Razorpay) → kitchen dashboard shows **TABLE NO + ORDER NO** with sound alert → admin billing shows table bill, payment pending/done, COD/online → close table → n8n + Evolution GO sends WhatsApp feedback → rating saved in admin.

## Features
- Customer: QR menu, search, cart, coupon `FIRST10`, COD/online, live order tracking
- Kitchen: separate login + 2FA, live orders, preparing/ready/served, sold-out control
- Admin: Google login + password + 2FA, menu/categories/tables/QR/staff, billing, reports, coupons, audit logs, feedback
- Automation: n8n workflow, Evolution GO WhatsApp, Resend email daily report and bad-rating alert
- Security: Redis cookie sessions with strict expiry, role separation, verified Razorpay webhook, verified n8n webhook secret, security headers

## Tech Stack
Python FastAPI · MongoDB · Redis Cache/Sessions · Glass UI · Razorpay · n8n · Evolution GO · Resend · Docker

## Run Locally
```bash
cp env.example .env
docker compose up -d --build
docker compose exec app python -m app.seed_demo
# open http://localhost:8000
```

## Deploy (Option A)
GitHub → **Voroa** (full app, Docker runtime, Mumbai) + MongoDB Atlas + Voroa Redis Key Value → **Cloudflare** for domain/DNS/SSL. Full steps in `DEPLOY_VOROA_CLOUDFLARE.md`.

## Screenshots
_Add screenshots here: customer menu, kitchen dashboard, admin billing, reports._

> Demo credentials and `DEMO_MODE=true` are only for client demo. For a real restaurant, set `DEMO_MODE=false`, change all passwords, enable real 2FA.
