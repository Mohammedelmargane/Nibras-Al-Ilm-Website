"""FastAPI application entrypoint.

Wires up structured logging, CORS from settings, and the health + auth + catalogue routers.
The remaining business routers (admin) are added in later Phase 1 tasks.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import auth, catalogue, health
from app.core.config import settings
from app.core.logging import configure_logging, get_logger


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    configure_logging(settings.log_level)
    get_logger("app").info("startup", app_env=settings.app_env)
    yield


app = FastAPI(
    title="Nibras Al-Ilm API",
    description="Arabic-first e-commerce & web-to-print platform.",
    version="0.1.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(health.router)
app.include_router(auth.router)
app.include_router(catalogue.router)
