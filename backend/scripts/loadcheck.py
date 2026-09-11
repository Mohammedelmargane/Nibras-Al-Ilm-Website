"""The §15 "load check on the configurator" (phase-7 T24, Q15 / decision D44).

§15 names a *load check on the configurator* among Phase 7's deliverables and says nothing about
what it measures or what passes. Q15 answered both, and this is that answer as a runnable gate.

**What it measures.** The two endpoints the editor actually leans on, at a stated concurrency:

* ``GET /configurator/config`` — read on every editor load (§5.1's rule engine);
* ``POST /pricing/quote`` — re-run on **every debounced edit** a customer makes (§4), which is why
  it, and not the catalogue, is the configurator's hot path.

It reports p50/p95/p99 and an error rate for each, and **exits non-zero when the target is missed**
(D44: p95 < 500 ms at 50 concurrent quote requests, zero errors). A load check that only prints is
a number somebody reads once; this one is a gate that can fail.

**What it does NOT measure, stated here because the two are easy to confuse.** §14's *"configurator
interactive within 3 seconds on a mid-range Android device over 4G"* is a **device** claim — about
bundle size, parse cost and paint on a real phone over a real radio. Nothing server-side can answer
it, and a green run here is not evidence for it. Its neighbour is ``make lighthouse-configure``,
and the honest final answer is a measurement on a handset. See "Known gaps / deferred".

**Rule 4, structurally.** Not one colour, method, font, price or threshold is written in this file.
The payload is *discovered* from the shop's own rows through the same public endpoints the editor
uses — a stole and its style's panel geometry, the method that stole's colour allows, a font family,
a vinyl swatch for the fill. Point it at a database whose seed names different colours and it builds
a different, equally valid design. That is also why it doubles as a check that the rule engine is
actually data-driven: if a hardcoded name had crept in, this script could not have been written.

**Rule 2.** It reads the breakdown the server computes and asserts nothing about the figures. A load
check is not a pricing test; ``tests/test_pricing.py`` owns whether the arithmetic is right.

**What the first run found, so the next reader starts where this one finished.** The quote endpoint
costs roughly **12 ms of server work per request** and the config endpoint about 3.5 ms — measured
serially, at c=1. That 12 ms is not a slow query: a design line re-validates and **shapes its text
with harfbuzz to measure it** on every quote, which is Rule 3's cost made concrete and is written
down as deliberate at ``services/pricing.py:285``. It therefore does not get cheaper, and worker
count is the first-order term in every number below: one worker tops out near 80 quotes/s and two
near 100–160. Holding p95 under 500 ms with **50** in flight needs more than 100 quotes/s sustained,
so D44's target sits exactly on that boundary and the tail loses it — on the machine T24 measured,
p95 came in at 579 ms on one worker and 540 ms on two, **with zero errors both times**. At c=16 it
passes with room to spare (p95 244 ms). Read a miss here as a throughput ceiling, and see
"Known gaps / deferred" for the disposition rather than re-deriving it.

**§13.4 will refuse this run, and that is correct.** ``quote_rate_limit_max`` defaults to **60 per
60 s per IP** (``api/pricing.py``), so 500 quotes from one address is exactly the abuse the limit
exists to stop. The script therefore counts 429s *separately from errors* and, if it sees any, says
so in as many words and names ``QUOTE_RATE_LIMIT_MAX`` as the knob — because the failure mode this
avoids is a 100 % "error rate" being read as a broken server. ``make loadcheck`` starts an API with
that budget raised for the run. It is raised, never disabled: the same disposition phase-7 T23 took
for the Playwright suite.

Usage::

    make loadcheck                         # the sanctioned run: an API with the budget raised
    python scripts/loadcheck.py            # against whatever is on http://127.0.0.1:8000
    python scripts/loadcheck.py --concurrency 10 --requests 100
    python scripts/loadcheck.py --p95-ms 800 --base-url http://10.0.0.5:8000
"""

from __future__ import annotations

import argparse
import asyncio
import statistics
import sys
import time
from dataclasses import dataclass, field
from typing import Any

import httpx

# D44's target. Both numbers are the product owner's, taken on 2026-09-11, and are about the
# hardware the shop is buying — override them on the command line rather than editing this file.
DEFAULT_CONCURRENCY = 50
DEFAULT_REQUESTS = 500
DEFAULT_P95_MS = 500.0
DEFAULT_BASE_URL = "http://127.0.0.1:8000"

# A short Arabic word for the sample design. Sample *content*, not a business rule — the font that
# shapes it, the stole it sits on and the colour it is drawn in all come from the database.
SAMPLE_TEXT = "نبراس"


class LoadCheckError(RuntimeError):
    """The run cannot be measured — a missing seed, an unreachable API, a refused warm-up."""


# --- The payload, discovered from the shop's rows --------------------------------------------


@dataclass(frozen=True)
class Sample:
    """One realistic configured-stole quote, built from what the shop actually sells."""

    stole_base_id: int
    method: str
    canvas_json: dict[str, Any]
    described: str

    def quote_body(self) -> dict[str, Any]:
        return {
            "lines": [
                {
                    "item_type": "design",
                    "quantity": 1,
                    "stole_base_id": self.stole_base_id,
                    "method": self.method,
                    "canvas_json": self.canvas_json,
                }
            ]
        }


def _pick_stole(catalogue: dict[str, Any]) -> tuple[dict, dict, dict]:
    """The first stole the shop sells whose colour allows at least one print method.

    A pair with no allowed method is not a broken row — it is a colour the shop offers only in
    another cut, or one whose methods it has switched off — so this walks past it rather than
    failing. Failing only when *none* qualifies is the difference between "your seed is empty" and
    "the first row happened to be unlucky".
    """
    styles = {style["id"]: style for style in catalogue.get("styles", [])}
    colours = {colour["id"]: colour for colour in catalogue.get("colours", [])}

    for stole in catalogue.get("stoles", []):
        style = styles.get(stole["style_id"])
        colour = colours.get(stole["colour_id"])
        if style is None or colour is None:
            continue
        if not style.get("panels") or not colour.get("allowed_methods"):
            continue
        return stole, style, colour

    raise LoadCheckError(
        "no sellable stole with panels and an allowed print method was returned by "
        "GET /configurator/stoles — is the database seeded? (`make seed`)"
    )


def _panel_origin(style: dict[str, Any], index: int) -> tuple[float, float]:
    """Where panel ``index`` starts on the canvas, in mm — the twin of ``core.panels.panel_layout``.

    Panels pack left to right with one ``panel_gap_mm`` per boundary, and ``cross_align`` decides
    whether the short ones sit at y=0 or centre against the tallest. Re-derived here rather than
    imported because this script talks to a **running API over HTTP** and must not depend on the
    application's own modules being importable — it is meant to run against a deployed box.
    """
    panels = style["panels"]
    gap = float(style.get("panel_gap_mm", 0))
    left = sum(float(p["print_area_width_mm"]) + gap for p in panels[:index])

    tallest = max(float(p["print_area_height_mm"]) for p in panels)
    own_height = float(panels[index]["print_area_height_mm"])
    top = 0.0 if style.get("cross_align") != "center" else (tallest - own_height) / 2
    return left, top


def build_sample(catalogue: dict[str, Any], fonts: list[dict], swatches: list[dict]) -> Sample:
    """A quote body the server will price, assembled entirely from database rows (Rule 4).

    The text is placed well inside the widest panel and sized off that panel's **smaller**
    dimension, so the ink clears the platen on both axes whatever the shop's cut looks like — a
    1600 mm side strip and a 450 mm back yoke both get a sensible figure. Nothing here is a
    placement the editor would produce; it only has to be a design the validator accepts, and the
    warm-up proves that it is rather than assuming it.
    """
    stole, style, colour = _pick_stole(catalogue)

    spec_panels = style["panels"]
    widest = max(range(len(spec_panels)), key=lambda i: spec_panels[i]["print_area_width_mm"])
    panel = spec_panels[widest]
    left_mm, top_mm = _panel_origin(style, widest)
    width_mm = float(panel["print_area_width_mm"])
    height_mm = float(panel["print_area_height_mm"])

    font_size = min(max(min(width_mm, height_mm) / 6.0, 8.0), 40.0)

    arabic_fonts = [f for f in fonts if f.get("supports_arabic")]
    if not arabic_fonts:
        raise LoadCheckError(
            "GET /configurator/fonts returned no Arabic-capable family — an Arabic-first shop "
            "with no Arabic font is a seeding problem, not a load-check one"
        )
    family = arabic_fonts[0]["family_name"]

    # Any fill is legal under sublimation; a vinyl method additionally requires the hex to be a
    # stocked swatch. Taking the fill from a stocked swatch satisfies both without this script
    # having to know which method it drew — which is the point (Rule 4).
    stocked = [s for s in swatches if s.get("stock_length_mm", 0) > 0]
    if not stocked:
        raise LoadCheckError(
            "GET /configurator/vinyl-colors returned no swatch with stock — a vinyl design "
            "cannot be priced against an empty roll (`make seed`)"
        )
    fill = stocked[0]["hex"]

    canvas = {
        "objects": [
            {
                "type": "textbox",
                "text": SAMPLE_TEXT,
                "fontFamily": family,
                "fontSize": font_size,
                "fill": fill,
                "left": left_mm + width_mm * 0.1,
                "top": top_mm + height_mm * 0.1,
            }
        ]
    }
    method = colour["allowed_methods"][0]
    return Sample(
        stole_base_id=stole["id"],
        method=method,
        canvas_json=canvas,
        described=(
            f"stole #{stole['id']} ({style['code']} / {colour['name']}), method {method}, "
            f"panel {panel['role']} {width_mm:.0f}x{height_mm:.0f} mm, "
            f"{family} at {font_size:.1f} mm"
        ),
    )


async def discover(client: httpx.AsyncClient) -> Sample:
    """Read the shop's rows and build the sample, or say which read failed and why."""

    async def _get(path: str) -> Any:
        try:
            resp = await client.get(path)
        except httpx.HTTPError as exc:  # unreachable host, DNS, timeout
            raise LoadCheckError(f"GET {path} could not be reached: {exc}") from exc
        if resp.status_code != 200:
            raise LoadCheckError(f"GET {path} answered {resp.status_code}: {resp.text[:200]}")
        return resp.json()

    catalogue = await _get("/configurator/stoles")
    fonts = await _get("/configurator/fonts")
    swatches = await _get("/configurator/vinyl-colors")
    return build_sample(catalogue, fonts, swatches.get("colors", []))


async def warm_up(client: httpx.AsyncClient, sample: Sample) -> None:
    """One quote that must succeed before anything is timed.

    Without this, a design the validator refuses, an unseeded database or a stale rate-limit window
    all arrive as *latency data* — a fast, clean-looking run measuring nothing but the 422 path.
    The refusal code is printed because it is the one piece of information that makes the failure
    fixable: ``design.object_out_of_bounds`` and ``pricing.variant_not_found`` need very different
    responses from whoever is reading.
    """
    resp = await client.post("/pricing/quote", json=sample.quote_body())
    if resp.status_code == 200:
        return
    if resp.status_code == 429:
        raise LoadCheckError(
            "the warm-up quote was rate-limited (429) before the run even started.\n"
            "  §13.4 bounds /pricing/quote at QUOTE_RATE_LIMIT_MAX per "
            "QUOTE_RATE_LIMIT_WINDOW_SECONDS per IP. Either wait out the window, or run this\n"
            "  through `make loadcheck`, which starts an API with that budget raised."
        )
    detail = ""
    try:
        body = resp.json()
        detail = f" {body.get('detail', body)}"
    except ValueError:
        detail = f" {resp.text[:200]}"
    raise LoadCheckError(
        f"the warm-up quote was refused with {resp.status_code}:{detail}\n"
        f"  sample: {sample.described}\n"
        "  Nothing was timed. A load check must not report the refusal path as latency."
    )


# --- Measurement -------------------------------------------------------------------------------


@dataclass
class Result:
    """Outcomes for one endpoint across the whole run."""

    label: str
    latencies_ms: list[float] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    rate_limited: int = 0

    @property
    def attempted(self) -> int:
        return len(self.latencies_ms) + len(self.errors) + self.rate_limited

    def percentile(self, pct: float) -> float:
        """The ``pct``-th percentile of the successful latencies, nearest-rank.

        Nearest-rank rather than an interpolating estimator: at n=500 the difference is noise, and
        a percentile that is always an observed measurement is easier to argue about than one
        interpolated between two.
        """
        if not self.latencies_ms:
            return float("nan")
        ordered = sorted(self.latencies_ms)
        rank = max(1, min(len(ordered), int(-(-pct * len(ordered) // 100))))
        return ordered[rank - 1]


async def _drive(
    client: httpx.AsyncClient,
    result: Result,
    *,
    requests: int,
    concurrency: int,
    send: Any,
) -> None:
    """Issue ``requests`` calls, at most ``concurrency`` of them in flight."""
    gate = asyncio.Semaphore(concurrency)
    lock = asyncio.Lock()

    async def one() -> None:
        async with gate:
            started = time.perf_counter()
            try:
                resp = await send(client)
            except httpx.HTTPError as exc:
                async with lock:
                    result.errors.append(type(exc).__name__)
                return
            elapsed_ms = (time.perf_counter() - started) * 1000
            async with lock:
                if resp.status_code == 429:
                    result.rate_limited += 1
                elif resp.status_code == 200:
                    result.latencies_ms.append(elapsed_ms)
                else:
                    result.errors.append(f"HTTP {resp.status_code}")

    await asyncio.gather(*(one() for _ in range(requests)))


def report(result: Result, *, p95_target_ms: float) -> bool:
    """Print one endpoint's line and answer whether it passed."""
    print(f"  {result.label}")
    if result.latencies_ms:
        print(
            f"    p50 {result.percentile(50):7.1f} ms"
            f"   p95 {result.percentile(95):7.1f} ms"
            f"   p99 {result.percentile(99):7.1f} ms"
            f"   mean {statistics.fmean(result.latencies_ms):7.1f} ms"
        )
    else:
        print("    no successful response was timed")
    print(f"    ok {len(result.latencies_ms)}/{result.attempted}   errors {len(result.errors)}")

    passed = True
    if result.rate_limited:
        # Named, never folded into the error count: §13.4 refusing an unrealistic burst is the
        # limiter working, and reading it as a server fault sends the next person hunting a
        # defect that is not there (the phase-7 T23 finding, one endpoint over).
        print(
            f"    RATE-LIMITED {result.rate_limited}/{result.attempted} answered 429.\n"
            "      This is §13.4 doing its job, not a fault: the endpoint is bounded per IP and a\n"
            "      load check is one IP. Raise QUOTE_RATE_LIMIT_MAX for the run (`make loadcheck`\n"
            "      does) — the measurement below covers only what got through and is not the "
            "result."
        )
        passed = False
    if result.errors:
        tally: dict[str, int] = {}
        for kind in result.errors:
            tally[kind] = tally.get(kind, 0) + 1
        detail = ", ".join(f"{kind} x{count}" for kind, count in sorted(tally.items()))
        print(f"    FAIL: the target is zero errors; saw {len(result.errors)} ({detail})")
        passed = False
    if result.latencies_ms:
        measured = result.percentile(95)
        verdict = "PASS" if measured < p95_target_ms else "FAIL"
        print(f"    {verdict}: p95 {measured:.1f} ms vs {p95_target_ms:.0f} ms target")
        if measured >= p95_target_ms and not result.errors and not result.rate_limited:
            # Over the ceiling with every request answered correctly is a **throughput** result,
            # not a fault, and the two want completely different responses. Saying so here is the
            # difference between someone reading the server work per request off the p50 and
            # someone going looking for a bug that is not there.
            print(
                f"      Every request succeeded, so this is a throughput ceiling, not a fault:\n"
                f"      p50 {result.percentile(50):.1f} ms is roughly the server's work per\n"
                "      request, and the rest is queueing behind it. Check, in this order: the\n"
                "      worker count (WEB_CONCURRENCY — the first-order term), the cores the box\n"
                "      actually has, then the SQLAlchemy pool, which is still the library default."
            )
        passed = passed and measured < p95_target_ms
    else:
        passed = False
    return passed


async def run(args: argparse.Namespace) -> int:
    limits = httpx.Limits(
        max_connections=args.concurrency + 10,
        max_keepalive_connections=args.concurrency + 10,
    )
    async with httpx.AsyncClient(
        base_url=args.base_url, timeout=args.timeout, limits=limits
    ) as client:
        print(f"load check — {args.base_url}")
        try:
            sample = await discover(client)
            print(f"  sample design: {sample.described}")
            await warm_up(client, sample)
        except LoadCheckError as exc:
            # Flush first: the context above went to stdout and this goes to stderr, and a reader
            # who sees the refusal before the sample it refused has to work out the order.
            sys.stdout.flush()
            print(f"\nERROR: {exc}", file=sys.stderr)
            return 2
        print(f"  {args.requests} requests per endpoint, {args.concurrency} concurrent\n")

        config = Result("GET  /configurator/config")
        await _drive(
            client,
            config,
            requests=args.requests,
            concurrency=args.concurrency,
            send=lambda c: c.get("/configurator/config"),
        )

        quote = Result("POST /pricing/quote  (configured stole)")
        body = sample.quote_body()
        await _drive(
            client,
            quote,
            requests=args.requests,
            concurrency=args.concurrency,
            send=lambda c: c.post("/pricing/quote", json=body),
        )

    ok = report(config, p95_target_ms=args.p95_ms)
    ok = report(quote, p95_target_ms=args.p95_ms) and ok

    print(
        "\n  Not measured here: §14's 'interactive within 3 seconds on a mid-range Android over\n"
        "  4G' is a device claim about bundle and paint, which no server-side timing can answer.\n"
        "  Its neighbour is `make lighthouse-configure`; its real answer is a handset."
    )
    print("\n" + ("PASS" if ok else "FAIL"))
    return 0 if ok else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL, help="API root")
    parser.add_argument(
        "--concurrency", type=int, default=DEFAULT_CONCURRENCY, help="requests in flight"
    )
    parser.add_argument(
        "--requests", type=int, default=DEFAULT_REQUESTS, help="requests per endpoint"
    )
    parser.add_argument(
        "--p95-ms", type=float, default=DEFAULT_P95_MS, help="p95 ceiling, in ms, that passes"
    )
    parser.add_argument("--timeout", type=float, default=30.0, help="per-request timeout, seconds")
    args = parser.parse_args(argv)

    if args.concurrency < 1 or args.requests < 1:
        parser.error("--concurrency and --requests must both be at least 1")
    return asyncio.run(run(args))


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
