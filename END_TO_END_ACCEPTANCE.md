# QR DineOS — End-to-End Screen & Service Acceptance

This branch integrates the React client with the existing FastAPI service layer. The production container builds the React app and serves it from the same origin as the API.

## Screen map

| Area | Screen | Main service contracts |
|---|---|---|
| Public | Landing / role selection | `/health` |
| Authentication | Admin login, Kitchen login, Cashier login | `POST /api/auth/login`, `GET /api/auth/me` |
| Authentication | Google sign-in + TOTP | `GET /api/auth/google`, `POST /api/auth/google/2fa` |
| Authentication | Admin forgot password, OTP, reset | `POST /api/auth/password/forgot`, `verify-otp`, `reset` |
| Admin | Overview, revenue snapshot, top items | `GET /api/admin/dashboard`, `GET /api/admin/reports/sales` |
| Admin | Live orders | `GET /api/admin/orders/live` |
| Admin | Menu and availability | `/api/admin/menu` CRUD, `PATCH /menu/{id}/availability` |
| Admin | Categories | `/api/admin/categories` CRUD |
| Admin | Tables and QR | `/api/admin/tables`, generate, status, regenerate, QR PNG |
| Admin | Staff and access | `/api/admin/staff` CRUD, active state, 2FA reset |
| Admin | Billing | `/api/admin/billing/tables`, per-table bill, mark paid, close |
| Admin | Coupons | `/api/admin/coupons` CRUD |
| Admin | Reports and audit | `/api/admin/reports/sales`, `/api/admin/audit-logs`, daily email |
| Admin | Feedback | `/api/admin/feedback` |
| Admin | Profile and restaurant settings | `/api/admin/profile`, `PUT /api/admin/restaurant`, password change |
| Kitchen | Order board and availability | `/api/kitchen/orders`, `/summary`, `PATCH /orders/{id}/status`, menu availability |
| Customer | Table QR, menu, cart, checkout | `/t/{token}`, `/api/customer/table`, `/api/customer/menu`, `POST /api/customer/orders` |
| Customer | Online payment | Razorpay create + server-side payment verification |
| Customer | Order tracking and feedback | `/api/customer/orders/{order_no}`, feedback endpoint |
| All workspaces | Sign out | `POST /api/auth/logout` |

## State and security rules

- Admin, Kitchen, Cashier and Waiter sessions use role-specific HttpOnly cookies.
- Admin and Kitchen screens verify the active session before loading workspace data.
- Cashier login routes to the billing workspace.
- Kitchen order responses intentionally omit guest phone, bill totals and payment information.
- Kitchen status transitions are server-validated: placed → preparing → ready → served.
- Customer base prices and selected extra prices are recalculated from MongoDB; the browser does not set authoritative prices.
- Online payments must pass Razorpay signature verification on the server.
- A table cannot be closed while active orders have pending payment.

## Production build

The root Dockerfile uses a Node build stage for `frontend/`, then copies the generated `frontend/dist/` into the Python runtime image. FastAPI serves the React SPA and its hashed assets from the same origin as the API.

Local verification commands:

```powershell
cd frontend
npm ci
npm run build
cd ..
python -m compileall app
```

Then start the backend using the repository's documented environment configuration. Do not commit `.env`, provider keys, database URLs, or local credentials.

## Acceptance run to perform against a configured demo database

1. Open the landing page and verify the health endpoint.
2. Sign in as Admin; refresh the browser and confirm the session persists.
3. Create a category and menu item, upload an image, edit it, and toggle availability.
4. Create a menu item with priced extras; verify Admin can edit it and customer checkout recalculates selected extras from MongoDB. Generate a table QR; scan it in a private/customer browser and confirm the correct table is bound.
5. Place a COD order; verify it appears in Admin live orders and Kitchen New.
6. Move the order through Preparing, Ready and Served; verify customer tracking updates.
7. Verify collected payment in Billing; confirm table closure is blocked before settlement and succeeds after settlement. Confirm the old QR stops working while the completed tracking page and feedback form remain available during the 24-hour window.
8. Repeat checkout with Razorpay test credentials and confirm the server rejects invalid signatures.
9. Test coupon validation, feedback submission, daily report, audit events and QR regeneration.
10. Sign out from Admin and Kitchen; verify protected routes redirect to their respective login screens.
11. Import and activate n8n/order-events-workflow.json for immediate Admin/Kitchen/customer notifications and n8n/feedback-workflow.json for delayed feedback. Verify both webhook secrets and recipient numbers.

**Verification status:** source integration and route mapping have been updated on this branch. A fresh TypeScript/Vite build, Python compile, browser interaction pass, and live payment test still need to be run in the configured local/demo environment. Do not describe the application as production-tested until those checks pass.
