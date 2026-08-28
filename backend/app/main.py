"""FastAPI application entrypoint.

Wires up structured logging, CORS from settings, and the health + meta + auth + catalogue +
pricing + cart + shipping + admin product routers.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import (
    assets,
    auth,
    cart,
    catalogue,
    checkout,
    configurator,
    designs,
    health,
    meta,
    orders,
    pricing,
    proof,
    shipping,
)
from app.api.admin import configurator as admin_configurator
from app.api.admin import orders as admin_orders
from app.api.admin import production as admin_production
from app.api.admin import products as admin_products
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
app.include_router(meta.router)
app.include_router(auth.router)
app.include_router(catalogue.router)
app.include_router(configurator.router)
app.include_router(pricing.router)
app.include_router(cart.router)
app.include_router(designs.router)
app.include_router(assets.router)
app.include_router(shipping.router)
app.include_router(checkout.router)
app.include_router(orders.router)
app.include_router(proof.router)
app.include_router(admin_products.router)
app.include_router(admin_orders.router)
app.include_router(admin_configurator.router)
app.include_router(admin_production.router)
