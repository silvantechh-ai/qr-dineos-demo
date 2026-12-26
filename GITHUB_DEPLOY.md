# GitHub + Cloudflare Deploy Guide
## 1. GitHub (tum apne account se karoge, password/token chat me mat bhejo)
- github.com par New Repository banao: qr-dineos (Private rakho)
- Is ZIP ko unzip karke saari files repo me upload karo, ya git push karo:
  git init
  git add .
  git commit -m "QR DineOS complete"
  git branch -M main
  git remote add origin https://github.com/YOUR-USERNAME/qr-dineos.git
  git push -u origin main
- .env file GitHub par kabhi upload mat karna (.gitignore me blocked hai)

## 2. Server (App yahan chalega)
Ye FastAPI + MongoDB + Redis + n8n app hai. Ye Vercel / Cloudflare Workers par nahi chalegi (serverless hai, database/websocket/long-running n8n chahiye).
Sahi options: VPS (Hostinger/DigitalOcean/Hetzner) sabse best, ya Render/Railway.
VPS par: git clone repo, cp env.example .env, .env bharo, docker compose up -d --build

## 3. Cloudflare (Domain ke liye)
- Domain Cloudflare me add karo
- DNS A record: @ -> VPS IP, www -> VPS IP, Proxy ON (orange cloud)
- SSL/TLS mode: Full (Strict) jab server par certificate ho, warna Full
- .env me GOOGLE_REDIRECT_URI=https://yourdomain.com/api/auth/google/callback update karo
- Razorpay webhook: https://yourdomain.com/api/webhook/razorpay

## 4. .env kahan bharna hai
Sirf server par / hosting dashboard ke Environment Variables me. Chat/GitHub me kabhi nahi.
