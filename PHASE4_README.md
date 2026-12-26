# Phase 4 - Kitchen Dashboard
Login kitchen user + 2FA -> /kitchen
- 3 columns NEW / PREPARING / READY, auto refresh 3 sec, sound beep on new order (click Enable Sound once, browser rule)
- Big TABLE NO + ORDER NO, items qty, veg dot, special note red, timer green <10, yellow 10-20, red 20+ delay
- Status flow strictly: placed -> preparing -> ready -> served. Skipping/reverse blocked by API.
- Kitchen API hides bill total, customer mobile, payment info.
- Sold out control from kitchen, customer menu cache cleared immediately.
- Summary counts.
Customer tracking page auto shows new status because it polls order API.
Test: place customer order, login kitchen in another browser, accept -> ready -> served, watch customer page change.
