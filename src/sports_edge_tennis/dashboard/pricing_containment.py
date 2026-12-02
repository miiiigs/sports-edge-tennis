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
        "<!doctype html><html lang='en'><meta charset='utf-8'>"
        "<title>Current offers temporarily unavailable</title>"
        "<h1>Current offers temporarily unavailable</h1>"
        "<p>Do not act on previously displayed prices or stakes. "
        "Original published selections remain in the historical record.</p>"
        "<p><a href='/bet-history'>Bet history</a> · "
        "<a href='/model-pick-results'>Original model picks</a></p></html>",
        status_code=503, headers=HEADERS,
    )
