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
from .jobs.portal import JobsClient
from .jobs.rank import Jobs
from .kb import load_sections
from .retrieval import Retriever, sync_chunks
from .sentiment import Sentiment
from .services import build_llm
from .stages import Timed
from .store import Store

ROOT = Path(__file__).resolve().parents[2]
WEB = ROOT / "frontend" / "dist"


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        pool = await open_pool(settings.database_url)
        await sync_runs(pool)
        await sync_chunks(pool)
        app.state.pool, app.state.store = pool, Store(pool)
        await app.state.store.name_old_chats()
        llm = build_llm(settings, pool)
        app.state.budget = llm.budget
        url = settings.alumnx_mcp_url
        app.state.jobs = Jobs(llm, Timed(JobsClient(url), "job_board"), app.state.store) if url else None
        app.state.chat = Chat(llm, load_sections(), Timed(Retriever(pool, llm), "kb_search"), app.state.jobs)
        app.state.sentiment = Sentiment(pool, llm)
        yield
        await app.state.sentiment.stop()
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
