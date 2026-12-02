#!/usr/bin/env python3
"""Added check for S2.23-S2.26 console, run in a real browser (playwright/chromium).

The sealed S2.24/S2.25 checks fetch /console as plain HTML, which only sees server-side
markup. The console renders client-side, so the summary-* fields and courier/order rows
appear only after JS runs and after a successful open. This check drives a real browser:
before-open emptiness, wrong-token error, correct-token day, load/route cells, the
special-character courier id, the status filter, refresh token/filter retention, and no
horizontal overflow at 375 px.

Requires: pip install playwright; PLAYWRIGHT_BROWSERS_PATH pointing at a chromium install.
Run: SERVICE_URL=http://127.0.0.1:PORT python3 console_browser.py
"""
import json
import os
import re
import sys
import urllib.request
import urllib.error

BASE = os.environ.get("SERVICE_URL", "http://127.0.0.1:8000").rstrip("/")
OPSTOK = "opstok"


def req(method, path, body=None, headers=None):
    data = json.dumps(body).encode() if body is not None else None
    h = dict(headers or {})
    if body is not None:
        h["Content-Type"] = "application/json"
    r = urllib.request.Request(BASE + path, data=data, headers=h, method=method)
    try:
        with urllib.request.urlopen(r, timeout=10) as resp:
            return resp.status, json.loads(resp.read().decode() or "null")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode() or "null")


def setup():
    f = {"restaurants": [{"restaurant_id": "r1", "location": {"x": 0, "y": 0},
                          "prep_seconds": 0}],
         "couriers": [{"courier_id": "c1", "location": {"x": 0, "y": 0},
                       "token": "ctok1", "capacity": 2},
                      {"courier_id": "c2", "location": {"x": 0, "y": 0},
                       "token": "ctok2", "capacity": 1},
                      {"courier_id": "c<2>", "location": {"x": 0, "y": 0},
                       "token": "ctok3", "capacity": 1}],
         "customers": [{"customer_id": "u1", "token": "utok"}],
         "ops_token": OPSTOK}
    s, _ = req("POST", "/_test/reset", f)
    assert s == 204, s
    for i, x in enumerate((1, 2)):
        s, _ = req("POST", "/orders",
                   {"restaurant_id": "r1", "dropoff": {"x": x, "y": 0},
                    "price": 8400, "at": 0},
                   {"Authorization": "Bearer utok", "Idempotency-Key": "a%d" % i})
        assert s == 201, s


def main():
    from playwright.sync_api import sync_playwright
    setup()
    errors = []

    def chk(cond, msg):
        if not cond:
            errors.append(msg)
        print(("PASS " if cond else "FAIL ") + msg)

    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport={"width": 375, "height": 800})
        page.goto(BASE + "/console", wait_until="networkidle")
        for tid in ["console-token", "console-open", "console-refresh", "console-error",
                    "couriers", "orders", "orders-status"]:
            chk(page.locator('[data-testid="%s"]' % tid).count() >= 1, "testid %s" % tid)
        chk(page.locator('[data-testid="couriers"]').locator(":scope > *").count() == 0,
            "before open: couriers empty")
        chk(page.locator('[data-testid="orders"]').locator(":scope > *").count() == 0,
            "before open: orders empty")
        page.fill('[data-testid="console-token"]', "wrongtok")
        page.click('[data-testid="console-open"]')
        page.wait_for_timeout(800)
        chk(page.locator('[data-testid="console-error"]').is_visible(),
            "wrong token: error visible")
        chk(page.locator('[data-testid="couriers"]').locator(":scope > *").count() == 0,
            "wrong token: no courier rows")
        page.fill('[data-testid="console-token"]', OPSTOK)
        page.click('[data-testid="console-open"]')
        page.wait_for_timeout(800)
        chk(page.locator('[data-testid="console-error"]').is_hidden(), "good token: error hidden")
        for k in ["summary-at", "summary-accepted", "summary-delivered", "summary-value"]:
            loc = page.locator('[data-testid="%s"]' % k)
            val = loc.inner_text().strip() if loc.count() == 1 else ""
            chk(loc.count() == 1 and re.fullmatch(r"[0-9]+", val) is not None,
                "summary %s = %r (decimal int)" % (k, val))
        chk(page.locator('[data-testid="couriers"]').locator(":scope > *").count() == 3,
            "3 courier rows")
        load = page.locator('[data-testid="courier-c1-load"]').inner_text().strip()
        chk(load == "2/2", "courier-c1-load = '2/2' (got %r)" % load)
        route = page.locator('[data-testid="courier-c1-route"]').inner_text().strip()
        chk("pickup" in route and ">" in route, "courier-c1-route has stops (got %r)" % route)
        chk(page.get_by_test_id("courier-c<2>").count() >= 1, "courier-c<2> row present")
        chk(page.locator('[data-testid="orders"]').locator(":scope > *").count() == 2,
            "2 order rows")
        page.select_option('[data-testid="orders-status"]', "placed")
        page.wait_for_timeout(500)
        chk(page.locator('[data-testid="orders"]').locator(":scope > *").count() == 0,
            "filter placed -> 0 rows")
        page.click('[data-testid="console-refresh"]')
        page.wait_for_timeout(500)
        chk(page.locator('[data-testid="console-token"]').input_value() == OPSTOK,
            "refresh keeps token")
        chk(page.locator('[data-testid="orders-status"]').input_value() == "placed",
            "refresh keeps filter")
        overflow = page.evaluate("document.documentElement.scrollWidth")
        chk(overflow <= 375, "375px no horizontal overflow (scrollWidth %d)" % overflow)
        browser.close()
    if errors:
        print("console_browser FAILED %d" % len(errors))
        sys.exit(1)
    print("console_browser OK")


if __name__ == "__main__":
    main()
