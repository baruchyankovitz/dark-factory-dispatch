#!/usr/bin/env python3
"""Added check for S3.26 (courier-{id}-shift) and S2.23-26 console states, in a real
browser (playwright/chromium) at 375 px and desktop. Drives before-open emptiness, the
wrong-token error, the correct-token day, the shift cells (3600-28800 / empty), load/route
cells, and no horizontal overflow; writes screenshots to $SHOT_DIR.

Run: SERVICE_URL=… SHOT_DIR=… python3 console_browser.py
"""
import json, os, re, sys, urllib.request, urllib.error
from playwright.sync_api import sync_playwright

BASE = os.environ.get("SERVICE_URL", "http://127.0.0.1:8000").rstrip("/")
OPSTOK = "opstok"
SHOTS = os.environ.get("SHOT_DIR", "/tmp/console_shots")

def req(m, p, b=None, h=None):
    d = json.dumps(b).encode() if b is not None else None
    hh = dict(h or {})
    if b is not None: hh["Content-Type"] = "application/json"
    r = urllib.request.Request(BASE+p, data=d, headers=hh, method=m)
    try:
        with urllib.request.urlopen(r, timeout=10) as x: return x.status, json.loads(x.read().decode() or "null")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode() or "null")

def setup():
    f = {"restaurants":[{"restaurant_id":"r1","location":{"x":0,"y":0},"prep_seconds":0}],
         "couriers":[{"courier_id":"c1","location":{"x":0,"y":0},"token":"ctok1","capacity":2,
                      "shift":{"start":3600,"end":28800}},
                     {"courier_id":"c2","location":{"x":0,"y":0},"token":"ctok2","capacity":1}],
         "customers":[{"customer_id":"u1","token":"utok"}],"ops_token":OPSTOK}
    s,_ = req("POST","/_test/reset", f); assert s==204, s
    for i,x in enumerate((1,2)):
        s,_ = req("POST","/orders", {"restaurant_id":"r1","dropoff":{"x":x,"y":0},"price":8400,"at":3600},
                  {"Authorization":"Bearer utok","Idempotency-Key":"a%d"%i}); assert s==201, s

def run_width(pw, w, h, tag):
    os.makedirs(SHOTS, exist_ok=True)
    b = pw.chromium.launch()
    pg = b.new_page(viewport={"width":w,"height":h})
    pg.goto(BASE+"/console", wait_until="networkidle")
    errs=[]
    def chk(c,m):
        print(("PASS " if c else "FAIL ")+"[%s] %s"%(tag,m))
        if not c: errs.append(m)
    # before open
    pg.screenshot(path=os.path.join(SHOTS, "console-%s-before-open.png"%tag))
    chk(pg.locator('[data-testid="couriers"]').locator(":scope > *").count()==0, "before open: no courier rows")
    # wrong token
    pg.fill('[data-testid="console-token"]', "wrong")
    pg.click('[data-testid="console-open"]'); pg.wait_for_timeout(700)
    pg.screenshot(path=os.path.join(SHOTS, "console-%s-wrong-token.png"%tag))
    chk(pg.locator('[data-testid="console-error"]').is_visible(), "wrong token: error visible")
    # good token
    pg.fill('[data-testid="console-token"]', OPSTOK)
    pg.click('[data-testid="console-open"]'); pg.wait_for_timeout(700)
    chk(pg.locator('[data-testid="console-error"]').is_hidden(), "good token: error hidden")
    chk(pg.locator('[data-testid="couriers"]').locator(":scope > *").count()==2, "2 courier rows")
    # shift testids (S3.26)
    sh1 = pg.locator('[data-testid="courier-c1-shift"]')
    if sh1.count()==1:
        v1 = sh1.inner_text().strip()
        chk(v1=="3600-28800", "courier-c1-shift = '3600-28800' (got %r)"%v1)
    else:
        chk(False, "courier-c1-shift testid missing")
    sh2 = pg.locator('[data-testid="courier-c2-shift"]')
    if sh2.count()==1:
        v2 = sh2.inner_text().strip()
        chk(v2=="", "courier-c2-shift empty (got %r)"%v2)
    else:
        chk(False, "courier-c2-shift testid missing")
    # load/route cells still work
    chk(pg.locator('[data-testid="courier-c1-load"]').inner_text().strip()=="2/2", "courier-c1-load 2/2")
    pg.screenshot(path=os.path.join(SHOTS, "console-%s-day.png"%tag))
    ov = pg.evaluate("document.documentElement.scrollWidth")
    chk(ov <= w, "%s no horizontal overflow (scrollWidth %d)"%(tag,ov))
    b.close()
    return errs

def main():
    setup()
    errs=[]
    with sync_playwright() as pw:
        errs += run_width(pw, 375, 800, "375")
        errs += run_width(pw, 1280, 900, "desktop")
    print("screenshots in", SHOTS, ":", sorted(os.listdir(SHOTS)))
    if errs:
        print("CONSOLE FAILED %d"%len(errs)); sys.exit(1)
    print("CONSOLE OK")

if __name__ == "__main__":
    main()
