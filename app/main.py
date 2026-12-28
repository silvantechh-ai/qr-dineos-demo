from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .database import init_db, db
from .config import settings
from .routes.auth import router as auth_router
from .routes.admin import router as admin_router
from .routes.customer import router as customer_router
from .routes.kitchen import router as kitchen_router
from .routes.billing import admin as billing_router, pay as payment_router
from .routes.automation import router as automation_router
from .routes.reports import router as reports_router
from .routes.realtime import router as realtime_router

BASE_DIR = Path(__file__).resolve().parent.parent
FRONTEND_DIST = BASE_DIR / "frontend" / "dist"
INDEX_HTML = FRONTEND_DIST / "index.html"

app = FastAPI(title="QR DineOS - Restaurant Operating System")

# Keep the legacy static assets available for older templates and QR resources.
static_dir = BASE_DIR / "static"
if static_dir.is_dir():
    app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")

# Serve the compiled React application from the same origin as the API.
assets_dir = FRONTEND_DIST / "assets"
if assets_dir.is_dir():
    app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="frontend-assets")

for router in (
    auth_router,
    admin_router,
    customer_router,
    kitchen_router,
    billing_router,
    payment_router,
    automation_router,
    reports_router,
    realtime_router,
):
    app.include_router(router)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "same-origin"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    return response


@app.on_event("startup")
async def startup():
    await init_db()
    # Seed the demo tenant only when the database is empty. Never overwrite staff
    # passwords or authenticator secrets on every production container restart.
    if settings.DEMO_MODE and await db.users.count_documents({}) == 0:
        from .seed_demo import main as seed_demo
        await seed_demo()


@app.get("/health")
async def health():
    return {
        "ok": True,
        "app": "QR DineOS",
        "frontend": INDEX_HTML.is_file(),
        "api": True,
    }


@app.get("/{full_path:path}", include_in_schema=False)
async def frontend_routes(full_path: str, request: Request):
    # Unknown API URLs must remain API 404s, never silently return the SPA shell.
    if full_path == "api" or full_path.startswith("api/"):
        return JSONResponse({"detail": "Not Found"}, status_code=404)
    if not INDEX_HTML.is_file():
        return JSONResponse(
            {"detail": "Frontend build is missing. Run npm ci && npm run build in frontend/."},
            status_code=503,
        )
    return FileResponse(INDEX_HTML)
