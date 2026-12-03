"""Telling the web tier to drop its cached catalogue pages (SPEC §14, phase-7 T22).

The Next.js storefront serves `/`, `/category/<slug>` and `/product/<slug>` from cache with an
hour-long staleness backstop. That is the §14 "statically cacheable" requirement; this module is
what keeps it from also meaning "an hour out of date". After an admin catalogue write commits, the
API posts the slugs it touched to the frontend's `/api/revalidate`, which drops the matching
Next.js cache tags.

**Why the API calls the site, and not the admin browser.** The obvious design — the admin page
calling `/api/revalidate` itself after a successful save — cannot be authenticated: the session
cookie is host-only on the API origin (nothing sets a cookie ``Domain``), so a Next server running
on the site host never receives it, and the endpoint would be open to any visitor as a cache-churn
lever. A shared secret between two servers is the only version of this that has an identity behind
it (phase-7 D40).

**Slugs, not tags.** The body is ``{"products": [...], "categories": [...]}``. The tag format
(``catalogue:product:<slug>``) lives entirely in `frontend/lib/seo/tags.ts` — a literal string
format shared between the Python and TypeScript tiers is something two languages have to keep
agreeing about with nothing checking, which is the drift `core/arabic.py` and `_TOKEN_PATH_PARENTS`
are each documented guards against. Here it is avoidable, so it is avoided.

**Empty ``WEB_REVALIDATE_SECRET`` means off**, the same gate shape as ``SENTRY_DSN`` (D31): dev,
the test suite and a shop that has not configured it are unaffected, and the backstop still bounds
staleness. A failure to deliver is logged at error level rather than swallowed — a cache that
quietly stopped refreshing looks exactly like one that is working.

**Delivered inline, not on the worker, and that is a deliberate reversal.** Every other piece of
out-of-band work here runs on RQ, and this was written that way first. The argument against it is
D32's own: *a dead worker is this platform's one silent failure*, and routing the storefront's
freshness through the queue would have made it a fourth thing that stops without a sound — a shop
editing prices into a site that never changes, with the API perfectly healthy. So the call is
awaited in the request, capped by ``WEB_REVALIDATE_TIMEOUT_SECONDS``. The cost is real and bounded:
when the site is unreachable an admin save takes that much longer and still succeeds. Admin
catalogue writes are human-paced and rare; a silently frozen storefront is neither.
"""

from __future__ import annotations

from collections.abc import Iterable

import httpx

from app.core.config import settings
from app.core.logging import get_logger

_logger = get_logger(__name__)

# Path of the Next.js route handler. Its own file documents why it is not locale-prefixed.
REVALIDATE_PATH = "/api/revalidate"

# The header the route handler compares in constant time. A header rather than a query parameter:
# `scrub_text` strips `token=` out of logged URLs precisely because query strings end up in access
# logs, and a secret is the one thing that must not.
SECRET_HEADER = "X-Revalidate-Secret"


def revalidation_enabled() -> bool:
    """True when a shared secret is configured. Empty means the webhook is switched off."""
    return bool(settings.web_revalidate_secret)


def revalidate_url() -> str:
    return f"{settings.public_web_base_url.rstrip('/')}{REVALIDATE_PATH}"


async def deliver_revalidation(products: list[str], categories: list[str]) -> None:
    """POST the touched slugs to the web tier. Never raises."""
    if not revalidation_enabled():
        _logger.debug("web.revalidate.skipped", reason="no_secret")
        return

    url = revalidate_url()
    payload = {"products": products, "categories": categories}
    try:
        async with httpx.AsyncClient(timeout=settings.web_revalidate_timeout_seconds) as client:
            response = await client.post(
                url,
                json=payload,
                headers={SECRET_HEADER: settings.web_revalidate_secret},
            )
    except httpx.HTTPError as exc:
        # Not re-raised: a storefront cache that is an hour stale is a far smaller problem than an
        # admin save that fails because the web tier was restarting. The log line is what makes it
        # findable — §14's structured logs are this platform's error tracker (D31).
        _logger.error(
            "web.revalidate.failed",
            url=url,
            products=products,
            categories=categories,
            error=str(exc),
            exc_info=True,
        )
        return

    if response.status_code >= 400:
        # The realistic failure: the two tiers hold different secrets, so the site answers 401 and
        # nothing else anywhere says so.
        _logger.error(
            "web.revalidate.failed",
            url=url,
            products=products,
            categories=categories,
            status_code=response.status_code,
        )
        return

    _logger.info(
        "web.revalidate.sent",
        url=url,
        products=products,
        categories=categories,
    )


async def request_catalogue_revalidation(
    *,
    products: Iterable[str] = (),
    categories: Iterable[str] = (),
) -> None:
    """Drop the web tier's cached pages for the given slugs. Call **after** the write has committed.

    Before the commit the web tier would re-fetch and cache the *old* row — an invalidation that
    makes the staleness permanent instead of fixing it.
    """
    product_slugs = sorted({slug for slug in products if slug})
    category_slugs = sorted({slug for slug in categories if slug})
    if not revalidation_enabled():
        return
    if not product_slugs and not category_slugs:
        return

    await deliver_revalidation(product_slugs, category_slugs)
