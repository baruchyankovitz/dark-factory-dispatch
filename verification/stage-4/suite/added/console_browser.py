#!/usr/bin/env python3
"""Corrected S4.29 console check, in a real browser (playwright/chromium).

The sealed source-string check was wrong: the console renders `summary-cancelled` and the
route's `second_pickup` dynamically. This check drives the rendered DOM instead.

Run: SERVICE_URL=… python3 console_browser.py
"""
import json
import os
import sys
import urllib.request
import urllib.error
from playwright.sync_api import sync_playwright

BASE = os.environ.get("SERVICE_URL", "http://127.0.0.1:8000").rstrip("/")
OPSTOK = "opstok"


def req(m, p, b=None, h=None):
    d = json.dumps(b).encode() if b is not None else None
    hh = dict(h or {})
    if b is not None:
        hh["Content-Type"] = "application/json"
    r = urllib.request.Request(BASE + p, data=d, headers=hh, method=m)
    try:
        with urllib.request.urlopen(r, timeout=10) as x:
            return x.status, json.loads(x.read().decode() or "null")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode() or "null")


def auth(t):
    return {"Authorization": "Bearer " + t}


def idem(k):
    return {"Idempotency-Key": k}


def setup():
    f = {"restaurants": [
            {"restaurant_id": "r1", "location": {"x": 0, "y": 0}, "prep_seconds": 0},
            {"restaurant_id": "r2", "location": {"x": 5, "y": 0}, "prep_seconds": 0}],
         "couriers": [{"courier_id": "c1", "location": {"x": 0, "y": 0},
                       "token": "ctok", "capacity": 2}],
         "customers": [{"customer_id": "u1", "token": "utok"}], "ops_token": OPSTOK}
    req("POST", "/_test/reset", f)
    req("POST", "/orders",
        {"restaurant_id": "r1", "second_restaurant_id": "r2",
         "dropoff": {"x": 10, "y": 0}, "price": 8400, "at": 0},
        {**auth("utok"), **idem("o1")})
    req("POST", "/orders",
        {"restaurant_id": "r1", "dropoff": {"x": 20, "y": 0}, "price": 5000, "at": 0},
        {**auth("utok"), **idem("o2")})


def main():
    setup()
    with sync_playwright() as pw:
        b = pw.chromium.launch()
        pg = b.new_page(viewport={"width": 1280, "height": 800})
        pg.goto(BASE + "/console")
        pg.fill('[data-testid="console-token"]', OPSTOK)
        pg.click('[data-testid="console-open"]')
        pg.wait_for_selector('[data-testid="summary-cancelled"]', timeout=5000)
        assert pg.text_content('[data-testid="summary-cancelled"]') is not None
        opts = pg.eval_on_selector('[data-testid="orders-status"]',
                                   "el => Array.from(el.options).map(o=>o.value)")
        assert "cancelled" in opts, "orders-status has no cancelled option"
        route = pg.text_content('[data-testid="courier-c1-route"]')
        assert "second_pickup" in route, "route does not render second_pickup"
        print("PASS S4.29 console (summary-cancelled, cancelled option, second_pickup route)")
        b.close()


if __name__ == "__main__":
    main()
