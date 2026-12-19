"""Every admin route, under /admin/v1."""

from fastapi import APIRouter

from app.admin.api import auth, insights, platform, projects, team, tickets, users

api_router = APIRouter(prefix="/admin/v1")
for module_router in (auth.router, auth.account_router, team.router, users.router, projects.router,
                      tickets.router, platform.router, insights.router):
    api_router.include_router(module_router)
