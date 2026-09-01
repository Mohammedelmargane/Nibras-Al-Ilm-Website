"""FastAPI application entrypoint.

Wires up structured logging, CORS from settings, and the health + meta + auth + catalogue +
pricing + cart + shipping + admin product routers.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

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
    personalization,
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


def _mount_local_storage() -> None:
    """Serve the local storage root, so uploaded files are reachable by a browser.

    Only for the **local** backend. ``STORAGE_LOCAL_BASE_URL`` has always named a path this app
    never served (``http://localhost:8000/media``), which was invisible while nothing needed to
    *load* a stored file — product images are decoration. §5.7 changes that: the configurator hands
    an asset's URL to Fabric, which fetches it to draw the bitmap on the canvas, so an unserved
    path means the editor cannot place an image at all (Phase-5 T10).

    The CORS middleware above covers this mount, which is what lets the canvas load the bitmap
    ``crossOrigin="anonymous"`` and stay untainted — a tainted canvas cannot produce the design
    thumbnail.

    **This is not the production answer.** §13.5 requires signed, expiring URLs for uploaded assets
    and §13.6 that user content be served from a separate domain or as an attachment; both are
    Phase-7 work, and an S3-backed deployment serves these objects itself. Mounting only for the
    local backend keeps that boundary visible rather than quietly making the API a file server.
    """
    if settings.storage_backend.lower() != "local":
        return
    mount_path = urlsplit(settings.storage_local_base_url).path.rstrip("/")
    if not mount_path:
        return
    root = Path(settings.storage_local_root)
    root.mkdir(parents=True, exist_ok=True)
    app.mount(mount_path, StaticFiles(directory=root), name="media")


_mount_local_storage()

app.include_router(health.router)
app.include_router(meta.router)
app.include_router(auth.router)
app.include_router(catalogue.router)
app.include_router(configurator.router)
app.include_router(pricing.router)
app.include_router(cart.router)
app.include_router(designs.router)
app.include_router(assets.router)
app.include_router(personalization.router)
# The public §7 class link (Phase-6 T9) — a second router out of the same module, session-free
# and CSRF-free by construction (§13.8), like `proof.router`.
app.include_router(personalization.public_router)
app.include_router(shipping.router)
app.include_router(checkout.router)
app.include_router(orders.router)
app.include_router(proof.router)
app.include_router(admin_products.router)
app.include_router(admin_orders.router)
app.include_router(admin_configurator.router)
app.include_router(admin_production.router)
