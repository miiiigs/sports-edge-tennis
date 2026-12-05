"""Isolated real-Chromium acceptance of the exact offer lease script.

Synthetic HTML and price states; no database, credentials or provider traffic.
Server-side price computation is covered separately by the PostgreSQL trace.
"""
import asyncio
from decimal import Decimal
from pathlib import Path
from urllib.parse import urlparse, parse_qs

from playwright.async_api import async_playwright, Error, expect

SCRIPT = (Path(__file__).resolve().parents[2] /
          "src/sports_edge_tennis/dashboard/static/offer-freshness.js").read_text(encoding="utf-8")
MIN = Decimal("1.478873")
BASE = "http://acceptance.invalid/today"
HEADERS = {"Cache-Control": "private, no-store", "Pragma": "no-cache"}


def document(price=None, *, halted=False, budget=30000):
    if halted:
        return "<h1>Current offers temporarily unavailable</h1><a href='/history'>History</a>"
    active = price is not None and Decimal(price) >= MIN
    content = (f"<p id='offer'>Price {price}; stake 0.01</p>" if active
               else "<p id='unavailable'>No actionable offer</p>")
    return ("<!doctype html><html><head><style>#main[hidden],#offer-freshness-notice[hidden]{display:none!important}</style></head>"
            "<body><section id='offer-freshness-notice'>Checking current availability</section>"
            f"<main id='main' hidden inert data-offer-budget-ms='{budget}'>"+content+"</main>"
            "<script src='/static/offer-freshness.js'></script></body></html>")


async def main():
    async with async_playwright() as p:
        browser = await p.chromium.launch()
        context = await browser.new_context(service_workers="block")
        page = await context.new_page()
        old_started = asyncio.Event()
        release_old = asyncio.Event()
        old_finished = asyncio.Event()
        base_hits = 0
        fail_next = False
        failed_refresh = asyncio.Event()

        async def dispatch(route):
            nonlocal base_hits, fail_next
            url = urlparse(route.request.url)
            if url.hostname != "acceptance.invalid":
                await route.abort()
                return
            if url.path == "/static/offer-freshness.js":
                await route.fulfill(status=200, headers=HEADERS,
                    content_type="application/javascript", body=SCRIPT)
                return
            if url.path == "/history":
                await route.fulfill(status=200, headers=HEADERS, content_type="text/html",
                    body="<h1>History only: original 1.50</h1>")
                return
            if fail_next and url.path == "/today":
                fail_next = False
                await route.abort("failed")
                failed_refresh.set()
                return
            q = parse_qs(url.query)
            if q.get("state") == ["expired-transit"]:
                await asyncio.sleep(.35)
                body = document("1.50", budget=100)
            elif q.get("state") == ["short-budget"]:
                body = document("1.50", budget=1800)
            elif q.get("state") == ["new"]:
                body = document("1.41")
            elif q.get("state") == ["suspended"]:
                await route.fulfill(status=503, headers=HEADERS, content_type="text/html",
                    body=document(halted=True))
                return
            else:
                base_hits += 1
                if base_hits == 2:
                    old_started.set()
                    try:
                        await asyncio.wait_for(release_old.wait(), timeout=15)
                        await route.fulfill(status=200, headers=HEADERS,
                            content_type="text/html", body=document("1.50"))
                    except Error:
                        # Chromium may cancel the superseded navigation.
                        # Assertions on the committed document remain mandatory.
                        pass
                    finally:
                        old_finished.set()
                    return
                body = document("1.50")
            await route.fulfill(status=200, headers=HEADERS, content_type="text/html", body=body)

        await context.route("**/*", dispatch)
        await page.goto(BASE, wait_until="load")
        await expect(page.locator("#offer")).to_be_visible(timeout=5000)
        # Real browser navigation triggered by exact production lease script.
        # Locator assertions auto-wait for navigation, so measure the old DOM
        # synchronously in the same event dispatch, before the delayed response.
        concealed = await page.evaluate("""() => {
            const main = document.getElementById('main');
            window.dispatchEvent(new Event('focus'));
            return main.hidden && main.hasAttribute('inert')
                && getComputedStyle(main).display === 'none';
        }""")
        assert concealed, "old document must be hidden before refresh"
        await asyncio.wait_for(old_started.wait(), timeout=5)
        await page.goto(BASE+"?state=new", wait_until="load")
        await expect(page.locator("#unavailable")).to_be_visible(timeout=5000)
        await expect(page.locator("#offer")).to_have_count(0)
        await page.goto(BASE+"?state=suspended", wait_until="load")
        await expect(page.get_by_text("Current offers temporarily unavailable")).to_be_visible()
        release_old.set()
        await asyncio.wait_for(old_finished.wait(), timeout=5)
        await expect(page.get_by_text("Current offers temporarily unavailable")).to_be_visible()
        await expect(page.locator("#offer")).to_have_count(0)
        assert "state=suspended" in page.url
        print("PASS: delayed old 1.50 navigation cannot replace newer 1.41 / suspension")

        # Real history navigation; BFCache hit not assumed.
        await page.goto("http://acceptance.invalid/history")
        await expect(page.get_by_text("History only: original 1.50")).to_be_visible()
        await page.go_back(wait_until="load")
        await expect(page.get_by_text("Current offers temporarily unavailable")).to_be_visible()
        await expect(page.locator("#offer")).to_have_count(0)
        print("PASS: Back navigation to withdrawn document")

        # An online transport failure is distinct from an offline event.
        # Start from a valid offer, abort the next real document refresh.
        await page.goto(BASE, wait_until="load")
        await expect(page.locator("#offer")).to_be_visible(timeout=5000)
        fail_next = True
        assert await page.evaluate("""() => {
            const main = document.getElementById('main');
            window.dispatchEvent(new Event('focus'));
            return main.hidden && main.hasAttribute('inert');
        }""")
        await asyncio.wait_for(failed_refresh.wait(), timeout=5)
        await expect(page.locator("#offer")).to_be_hidden(timeout=5000)
        print("PASS: failed online refresh cannot leave the old offer actionable")

        # Isolated fresh tab: offline must conceal current offer.
        await page.goto(BASE, wait_until="load")
        await expect(page.locator("#offer")).to_be_visible(timeout=5000)
        await context.set_offline(True)
        await page.evaluate("window.dispatchEvent(new Event('offline'))")
        await expect(page.locator("#offer")).to_be_hidden(timeout=5000)
        assert await page.locator("#main").get_attribute("inert") is not None
        print("PASS: offline concealment (browser event)")
        await context.set_offline(False)
        expiry_page = await context.new_page()
        await expiry_page.goto(BASE+"?state=expired-transit", wait_until="load")
        await expect(expiry_page.locator("#offer")).to_be_hidden()
        assert await expiry_page.locator("#main").get_attribute("inert") is not None
        print("PASS: expired in-flight response never reveals price and stake")
        await expiry_page.goto(BASE+"?state=short-budget", wait_until="load")
        await expect(expiry_page.locator("#offer")).to_be_visible()
        # Stop the next navigation from supplying a fresh synthetic budget.
        fail_next = True
        await expect(expiry_page.locator("#offer")).to_be_hidden(timeout=5000)
        print("PASS: underlying expiry shortens screen lease")
        await browser.close()


if __name__ == "__main__":
    asyncio.run(main())
