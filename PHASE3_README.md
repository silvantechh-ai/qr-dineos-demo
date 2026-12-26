# Phase 3 - Customer QR Ordering
Flow: Scan table QR /t/{token} -> table cookie set (httponly, 4h) -> /menu -> cart -> checkout name+mobile+COD/Online -> POST /api/customer/orders -> ORD-1001 + Table No -> /order/ORD-1001?token=... live tracking every 5 sec.
Security: price from DB only, mobile validation, qty 1-20, sold-out check, rate limit 10 orders/table/10min, tracking token required.
Menu cached in Redis 5 minutes.
Online payment is marked pending in this phase; Razorpay payment link is Phase 5. Kitchen live board is Phase 4.
Test: Admin generate table, download QR, open QR link in browser/incognito, place COD order, check order page shows Table No + Order No.
