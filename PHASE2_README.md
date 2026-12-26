# Phase 2 - Admin Services
Login as admin -> /admin
- Dashboard stats
- Categories CRUD
- Menu CRUD, veg/non-veg, sold out toggle, image upload validation JPG/PNG/WEBP max 2MB
- Generate tables 1-200, QR PNG download per table, regenerate QR (old QR invalid), table status
- Staff create kitchen/cashier/waiter/admin, 2FA secret shown once, activate/disable, reset 2FA API
All /api/admin/* routes require admin role session. Kitchen/cashier get 403.
QR points to /t/{qr_token} which is built in Phase 3 customer menu.
