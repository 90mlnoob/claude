from pathlib import Path
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app.api.routes import router
from app.core.config import get_settings

settings = get_settings()
app = FastAPI(
    title="Indian Market Intelligence API",
    version="0.2.0",
    description="NSE-focused, deterministic trading research and decision-support API.",
)
app.include_router(router)

# Local responsive dashboard, served by the same origin as the API.
_FRONTEND = Path(__file__).resolve().parents[2] / "frontend"
if _FRONTEND.exists():
    app.mount("/dashboard", StaticFiles(directory=str(_FRONTEND), html=True), name="dashboard")


@app.get("/", tags=["system"])
def root() -> dict[str, str]:
    return {"name": settings.app_name, "status": "ready", "mode": "research_only",
            "dashboard": "/dashboard/"}
