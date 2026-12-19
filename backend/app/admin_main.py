"""IdeaForm admin portal API: a separate FastAPI app on its own port and origin.

    uvicorn app.admin_main:app --port 8001

It shares the database and models with the product API but has its own secret
(ADMIN_JWT_SECRET), token audience, cookies, CORS origins and rate limits. The product API
(app.main) never imports this module or app.admin.
"""

import logging

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

from app.admin.api.router import api_router
from app.config import check_admin_secrets, get_settings

settings = get_settings()
logging.basicConfig(level=settings.log_level)
check_admin_secrets(settings)

app = FastAPI(
    title="IdeaForm Admin API",
    version="1.0.0",
    description="Operations, support and platform administration for IdeaForm.",
    docs_url=None if settings.environment == "production" else "/admin/docs",
    redoc_url=None,
    openapi_url=None if settings.environment == "production" else "/admin/openapi.json",
)

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=()",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cache-Control": "no-store",
    "X-Robots-Tag": "noindex, nofollow",
}


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    for name, value in SECURITY_HEADERS.items():
        response.headers.setdefault(name, value)
    if not request.url.path.startswith(("/admin/docs", "/admin/openapi.json")):
        response.headers.setdefault("Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'")
    if settings.environment == "production":
        response.headers.setdefault("Strict-Transport-Security", "max-age=63072000; includeSubDomains")
    return response


app.add_middleware(
    CORSMiddleware,
    # only the admin web app; credentials (cookies) are required, so no wildcard
    allow_origins=[o.strip() for o in settings.admin_cors_origins.split(",") if o.strip()],
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    allow_headers=["Content-Type", "X-CSRF-Token"],
    expose_headers=["X-Reauth-Required", "Content-Disposition"],
)

app.include_router(api_router)


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "service": "ideaform-admin-api"}
