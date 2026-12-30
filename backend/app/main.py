from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse

from . import dashboard
from .api import router
from .chat import Chat
from .config import Settings
from .db import open_pool
from .evals import sync_runs
from .kb import load_sections
from .services import build_llm
from .store import Store

ROOT = Path(__file__).resolve().parents[2]
WEB = ROOT / "frontend" / "dist"


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        pool = await open_pool(settings.database_url)
        await sync_runs(pool)
        app.state.pool, app.state.store = pool, Store(pool)
        app.state.chat = Chat(build_llm(settings, pool), load_sections())
        yield
        await pool.close()

    app = FastAPI(title="Alumnx agent", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.settings = settings
    app.include_router(router)
    app.include_router(dashboard.open_router)
    app.include_router(dashboard.router)

    @app.api_route("/health", methods=["GET", "HEAD"])
    async def ping():
        """Render and the 5-minute ping call this. It must never touch the database, or Neon could not sleep."""
        return {"status": "ok"}

    @app.get("/api/health")
    async def health():
        return {"status": "ok", "db": await app.state.pool.fetchval("select true")}

    @app.get("/{path:path}")
    async def web(path: str):
        if path.startswith("api/"):
            raise HTTPException(404, "Not found")
        file = (WEB / path).resolve()
        if path and file.is_file() and file.is_relative_to(WEB):
            return FileResponse(file)
        if not (WEB / "index.html").is_file():
            raise HTTPException(404, "The web app has not been built")
        return FileResponse(WEB / "index.html", headers={"Cache-Control": "no-cache"})

    return app
