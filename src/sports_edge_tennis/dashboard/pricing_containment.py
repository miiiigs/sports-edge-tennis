"""Emergency route containment using the existing append-only publication control.

Production Basic Auth runs first. No forecast, decision, history or supplier write.
When HALT or status is unavailable, current-offer routes fail closed; historical
routes remain accessible. This intentionally blocks whole affected pages as the
temporary conservative fallback, rather than pretending to redact an old HTML
card. Already rendered pages cannot be recalled by a server response.
"""
from __future__ import annotations

import logging
import os

import psycopg
from fastapi.responses import HTMLResponse, JSONResponse

from sports_edge_tennis.publication_control import load_publication_control_state

logger = logging.getLogger(__name__)
OFFER_ROUTES = frozenset({
    "/", "/today", "/value", "/api/dashboard/today", "/api/dashboard/value",
    "/api/dashboard/pick-lifecycle", "/api/dashboard/opportunity-evidence",
})
HEADERS = {"Cache-Control": "private, no-store", "Pragma": "no-cache"}


def _is_offer_route(path: str) -> bool:
    return (path.rstrip("/") or "/") in OFFER_ROUTES


def _publication_enabled() -> bool:
    dsn = os.environ.get("TENNIS_DATABASE_URL") or os.environ.get("DATABASE_URL")
    if not dsn:
        return False
    try:
        with psycopg.connect(
            dsn, autocommit=True, connect_timeout=3,
            options="-c default_transaction_read_only=on -c statement_timeout=3000",
        ) as conn:
            return load_publication_control_state(conn).enabled
    except Exception:
        # Connection failures must not expose a price; no DSN or exception text.
        logger.warning("Pricing containment: publication status unavailable")
        return False


def offer_routes_allowed(path: str) -> bool:
    return not _is_offer_route(path) or _publication_enabled()


def blocked_offer_response(path: str):
    if path.startswith("/api/"):
        return JSONResponse(
            {"error": "current_offers_unavailable", "actionable": False},
            status_code=503, headers=HEADERS,
        )
    return HTMLResponse(
        """<!doctype html><html lang="en"><head><meta charset="utf-8">
        <meta name="viewport" content="width=device-width, initial-scale=1">
        <title>Current offers temporarily unavailable | Sports Edge Tennis</title>
        <style>body{margin:0;font:16px/1.55 system-ui,sans-serif;background:#f5f7f6;color:#172622}
        main{max-width:40rem;margin:clamp(1rem,8vh,5rem) auto;padding:1.5rem}
        section{background:#fff;border:1px solid #d8e1dc;border-radius:16px;padding:clamp(1rem,4vw,2rem)}
        h1{font-size:clamp(1.4rem,4vw,2rem);line-height:1.2}a{color:#15533d}
        .brand{font-weight:700;color:#15533d}.state{font-size:.9rem;color:#4a5953}
        nav{display:flex;flex-wrap:wrap;gap:1rem}a:focus-visible{outline:3px solid #22634c}</style></head>
        <body><main><p class="brand">Sports Edge Tennis</p><section aria-labelledby="title">
        <p class="state">Publication protection active</p>
        <h1 id="title">Current offers temporarily unavailable</h1>
        <p>Do not act on previously displayed prices or stakes. Original published selections remain in the historical record.</p>
        <p>Historical prices are records of past publications, not current offers.</p>
        <nav aria-label="Historical records"><a href="/bet-history">Bet history</a>
        <a href="/model-pick-results">Original model picks</a></nav>
        <p><a href="/today">Check current availability</a></p></section></main></body></html>""",
        status_code=503, headers=HEADERS,
    )
