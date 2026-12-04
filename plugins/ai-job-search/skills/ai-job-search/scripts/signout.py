#!/usr/bin/env python3
"""Sign a site out in the automation Chrome without opening any tab.

  .venv/bin/python signout.py <cookie_domain_substring> [origin ...]
  e.g. signout.py tesla https://www.tesla.com https://auth.tesla.com https://profile.tesla.com

Clears cookies whose domain contains the substring, closes that site's tabs, and clears
local/session storage, IndexedDB, caches and service workers for each origin. Reuses an
existing tab for the CDP session; hard 30 s timeout so it can never hang.
"""
import re, signal, sys
from pathlib import Path
from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _config import browser_cfg

signal.signal(signal.SIGALRM, lambda *_: (print("signout: timeout"), sys.exit(3)))
signal.alarm(30)
key, origins = sys.argv[1], sys.argv[2:]
real = lambda x: not x.is_closed() and x.url.startswith(("http", "about:")) and "/glic" not in x.url  # Chrome 侧栏（Gemini glic）不算窗口里的标签页
with sync_playwright() as p:
    b = p.chromium.connect_over_cdp(f"http://127.0.0.1:{browser_cfg()['port']}", timeout=10000)
    c = b.contexts[0]
    n = len([k for k in c.cookies() if key in k["domain"]])
    c.clear_cookies(domain=re.compile(re.escape(key)))
    pages = [pg for pg in c.pages if real(pg)]
    site = [pg for pg in pages if key in pg.url]
    host = next((pg for pg in pages if pg not in site), None)
    if not host and site:
        site[0].goto("about:blank")
        host, site = site[0], site[1:]
    s = c.new_cdp_session(host) if host else b.new_browser_cdp_session()
    for o in origins:
        try:
            s.send("Storage.clearDataForOrigin", {"origin": o, "storageTypes": "local_storage,session_storage,indexeddb,cache_storage,service_workers"})
        except Exception as e:
            print(f"signout: {o}: {e}")
    s.detach()
    for pg in site:
        others = [x for x in c.pages if x is not pg and real(x)]
        pg.close() if others else pg.goto("about:blank")
    if not [pg for pg in c.pages if real(pg)]:
        import subprocess, time
        cfg = browser_cfg()
        subprocess.Popen([cfg["chrome"], f"--user-data-dir={cfg['profile']}", "about:blank"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        time.sleep(2)
    print(f"{key}: cookies removed {n}, left {len([k for k in c.cookies() if key in k['domain']])}, tabs closed {len(site)}")
