"""FastAPI application entrypoint for GENIX."""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes import router
from app.config import get_settings
from app.database.repository import get_store


@asynccontextmanager
async def lifespan(_app: FastAPI):
    settings = get_settings()
    settings.ensure_workspace_dirs()
    get_store()
    yield


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="GENIX — Generative Engineering Intelligence eXecutor",
        description="Autonomous multi-agent coding task factory with Harbor 0.25.x validation.",
        version="0.1.0",
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.include_router(router)
    return app


app = create_app()
