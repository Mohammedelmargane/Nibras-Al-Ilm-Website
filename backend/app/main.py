"""FastAPI application entrypoint.

Wires up structured logging, request correlation + DSN-gated error reporting (phase-7 T19,
``core.observability``), CORS from settings, and the health + meta + auth + catalogue + pricing +
cart + shipping + admin product routers.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.responses import Response
from starlette.types import Scope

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
    uploads,
)
from app.api.admin import configurator as admin_configurator
from app.api.admin import inventory as admin_inventory
from app.api.admin import orders as admin_orders
from app.api.admin import production as admin_production
from app.api.admin import products as admin_products
from app.api.admin import reports as admin_reports
from app.api.admin import settings as admin_settings
from app.api.admin import shipping as admin_shipping
from app.core.config import settings
from app.core.logging import configure_logging, get_logger
from app.core.observability import RequestContextMiddleware, init_sentry
from app.core.storage import (
    PUBLIC_STORAGE_PREFIXES,
    SIGNED_URL_EXPIRES_PARAM,
    SIGNED_URL_SIGNATURE_PARAM,
    check_signature,
    policy_for,
)


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    configure_logging(settings.log_level)
    # DSN-gated: with `SENTRY_DSN` empty — the shipped default and what the shop runs (Q20/D31) —
    # this does nothing at all and the app starts exactly as it did before T19.
    sentry_enabled = init_sentry()
    get_logger("app").info("startup", app_env=settings.app_env, sentry=sentry_enabled)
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
    # The one **response** header the browser must be allowed to read back. Every binary the staff
    # side downloads — §6 production artefacts (phase-6 T13) and §9 customer artwork (phase-7 T7) —
    # is named by the server, after the order and the graduate whose stole it is, and `lib/api/
    # binary.filenameFrom` reads that name out of `Content-Disposition`. CORS hides every response
    # header but a safelisted handful, so without this the API and the web app being different
    # origins silently turned every saved file into the client's fallback name. Found in the
    # browser at T7, on a file that saved as `NB-2026-0001-artwork.png` while the server had called
    # it `NB-2026-0001-graduation-poster.png`.
    #
    # `X-Request-ID` joins it at T19 for the same reason: `RequestContextMiddleware` sets it
    # on every response so a customer's report can be traced to a log line, and CORS would
    # otherwise hide it from the web app exactly as it hid `Content-Disposition`.
    expose_headers=["Content-Disposition", "X-Request-ID"],
)

# **Added after CORS, which puts it outermost** (Starlette builds the stack in reverse), so a
# request has an id before anything else can fail, and every response that carries one reaches
# the client with it.
app.add_middleware(RequestContextMiddleware)


class SignedStaticFiles(StaticFiles):
    """A public storage mount that applies §13.5's signature and §13.6's headers (phase-7 T9/T10).

    ``StaticFiles`` has already normalised ``path`` by the time :meth:`get_response` is called, so
    the traversal floor the per-prefix mount relies on is untouched — this hooks *after* that work,
    never around it. The key it checks is the mount's prefix plus that path, which is exactly the
    string ``StorageBackend.url_for`` signed.

    Both questions are asked **per request** rather than resolved at mount time, so
    ``core.storage.PUBLIC_STORAGE_POLICY`` is the only place a prefix's answers are written down —
    and a test can change them without re-importing this module.

    **§13.6 is enforced here and nowhere else for public objects.** ``Content-Disposition:
    attachment`` on customer-supplied artwork and on receipts is the half of *"a separate domain or
    the attachment header"* this platform takes (Q12/D21); the separate ``media.`` host is prepared
    in the Caddyfile at T21 and needs no application change when it is switched on. ``nosniff`` goes
    on **everything**, matching what the staff download routes already send
    (``api/admin/orders``, ``api/admin/production``) — signing decides who may fetch an object, and
    ``nosniff`` decides that the browser treats it as the type we declared rather than one it
    guessed from the bytes.
    """

    def __init__(self, *, prefix: str, directory: Path) -> None:
        super().__init__(directory=directory)
        self._prefix = prefix

    async def get_response(self, path: str, scope: Scope) -> Response:
        key = f"{self._prefix}/{path}"
        params = parse_qs(scope.get("query_string", b"").decode("latin-1"))
        code = check_signature(
            key,
            expires=next(iter(params.get(SIGNED_URL_EXPIRES_PARAM, [])), None),
            signature=next(iter(params.get(SIGNED_URL_SIGNATURE_PARAM, [])), None),
        )
        if code is not None:
            # 403 rather than 404: the object exists as far as this gate is concerned, and S3
            # answers a bad presigned URL the same way. The envelope is the app's usual one.
            return JSONResponse({"detail": {"code": code}}, status_code=403)
        response = await super().get_response(path, scope)
        policy = policy_for(key)
        if policy is None:
            # Unreachable through a mount — every mounted prefix is a key of the policy table — but
            # a response with no policy behind it is not one to hand out decorated.
            return response
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Cache-Control"] = policy.cache_control
        if policy.attachment:
            # Bare, with no filename: the key's basename is a UUID, the original name lives on the
            # row rather than in storage, and the only time a browser reads this header at all is a
            # direct navigation. A subresource load — the `<img>` the configurator draws from, and
            # the picker's thumbnails — ignores it and renders as before.
            response.headers["Content-Disposition"] = "attachment"
        return response


def _mount_local_storage() -> None:
    """Serve the *public* prefixes of the local storage root, so uploads reach a browser.

    Only for the **local** backend. ``STORAGE_LOCAL_BASE_URL`` has always named a path this app
    never served (``http://localhost:8000/media``), which was invisible while nothing needed to
    *load* a stored file — product images are decoration. §5.7 changes that: the configurator hands
    an asset's URL to Fabric, which fetches it to draw the bitmap on the canvas, so an unserved
    path means the editor cannot place an image at all (Phase-5 T10).

    The CORS middleware above covers these mounts, which is what lets the canvas load the bitmap
    ``crossOrigin="anonymous"`` and stay untainted — a tainted canvas cannot produce the design
    thumbnail.

    **One mount per public prefix, never the root.** Mounting the root served every key the app
    has ever written, including ``production/{order_number}/…`` — so an order number, which is
    sequential and printed on the customer's own confirmation, was enough to fetch that order's
    sublimation transfers, cut files and job sheets with no session at all. §13.5 is categorical:
    "Production files are never publicly reachable." The allowlist lives in ``core.storage``
    (:data:`PUBLIC_STORAGE_PREFIXES`) beside the code that writes the keys, and a prefix that is
    not on it simply has no route — not a route that checks and refuses, which is one edit away
    from checking the wrong thing. Production artefacts are served instead by
    ``/admin/orders/{order_number}/production-files/{id}`` (session + role) and, for the customer's
    own proof, by ``/proof/{token}/file`` (the §8 capability token).

    **Every mount goes through :class:`SignedStaticFiles`**, which applies §13.5's signature gate
    and §13.6's headers from `core.storage.PUBLIC_STORAGE_POLICY` (phase-7 T10): `assets` and
    `receipts` require a signature and are served as attachments; `designs`, `fonts` and `products`
    are served plainly and inline. An S3-backed deployment serves these objects itself, so mounting
    only for the local backend keeps that boundary visible rather than quietly making the API a file
    server.
    """
    if settings.storage_backend.lower() != "local":
        return
    mount_path = urlsplit(settings.storage_local_base_url).path.rstrip("/")
    if not mount_path:
        return
    root = Path(settings.storage_local_root)
    for prefix in PUBLIC_STORAGE_PREFIXES:
        directory = root / prefix
        # StaticFiles checks the directory at construction, and these are created lazily by the
        # first upload of each kind — so make them now rather than fail to boot on a clean checkout.
        directory.mkdir(parents=True, exist_ok=True)
        app.mount(
            f"{mount_path}/{prefix}",
            SignedStaticFiles(prefix=prefix, directory=directory),
            name=f"media-{prefix}",
        )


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
# §9 artwork upload (Phase-7 T5) — a sibling of `/assets`, not a branch of it: a different sniffer,
# a different preflight and a non-public storage prefix (see `api/uploads`).
app.include_router(uploads.router)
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
app.include_router(admin_settings.router)
app.include_router(admin_shipping.router)
app.include_router(admin_inventory.router)
app.include_router(admin_production.router)
app.include_router(admin_reports.router)
