# QR DineOS — Client Demo Frontend Flow

This branch refreshes the admin and kitchen experiences while retaining the existing FastAPI/MongoDB/Redis APIs.

## Entry points

- Admin sign-in: `/admin/login`
- Admin password recovery: `/admin/forgot-password` (OTP and reset steps continue in the same secure flow)
- Kitchen sign-in: `/kitchen/login`
- Admin workspace: `/admin`
- Kitchen display: `/kitchen`
- Customer order tracking: `/order/{order_no}?token={track_token}`

## Implemented demo flow

1. Admin and kitchen use separate role-checked login pages with loading feedback.
2. Admin password recovery uses a one-time code sent through the configured Resend account. Codes expire after 10 minutes; recovery requests and code attempts are rate-limited.
3. Login and logout events are written to the audit log; user records receive `last_login` and `last_logout` timestamps.
4. Kitchen can move orders through Placed → Preparing → Ready → Served. The kitchen board includes a served lane.
5. Admin polls live orders, detects new orders and kitchen status changes, plays a browser sound alert, and displays recent staff activity plus order status timestamps.
6. Customer tracking polls the order and shows the current progress and timestamped status history. Browsers may require the customer to interact with the page before sound alerts can play.
7. Admin/cashier can verify counter-collected COD/UPI/card payments. Razorpay online payments continue to be verified by the existing payment verification flow.
8. Table close is blocked while active payments remain pending. On close, orders are completed, the old QR token is rotated immediately, and the table returns to free status. The completed tracking receipt and feedback form remain available for 24 hours before the tracking link expires. Downloading that table's QR afterwards produces the new QR.

## WhatsApp notification workflows

- Import and activate n8n/order-events-workflow.json for immediate order confirmations and Kitchen status updates.
- Import and activate n8n/feedback-workflow.json for delayed post-settlement feedback requests.
- Configure N8N_ORDER_WEBHOOK_URL and N8N_WEBHOOK_URL separately in Voroa, plus the shared webhook secret and Evolution GO environment values.
- Configure OWNER_WHATSAPP, KITCHEN_WHATSAPP and PUBLIC_BASE_URL in Voroa.

## Required environment for password recovery

Set these values in the backend environment:

- `RESEND_API_KEY`: valid Resend API key
- `EMAIL_FROM`: sender address/domain verified with Resend, e.g. `QR DineOS <noreply@your-verified-domain.example>`

If email delivery is not configured, the password recovery endpoint returns a configuration error instead of pretending that an email was sent.

## Important demo notes

- Sound alerts are browser-side and depend on browser audio permissions/autoplay rules.
- Dashboard refresh uses polling (admin: 7 seconds; kitchen: 4 seconds; customer tracking: 3 seconds), not WebSockets.
- The existing project has no automated test workflow configured. Test the flows against a demo database and test payment credentials before presenting the build.
- Do not use the demo seed credentials or `DEMO_MODE=true` for a public production deployment.
