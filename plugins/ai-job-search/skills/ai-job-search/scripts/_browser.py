"""Start a normal (non-automation) Chrome on the profile and attach Playwright over CDP.

Google sign-in rejects Chrome launched by Playwright ("This browser or app may not be
secure") because of --enable-automation / navigator.webdriver. Launching the real
Chrome binary ourselves and connecting via CDP avoids that.
"""
import json, socket, subprocess, time, urllib.request
from pathlib import Path
from _config import DATA

CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
PROFILE = DATA / ".chrome-profile"
PORT = 9333


def _up():
    try:
        urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json/version", timeout=1)
        return True
    except Exception:
        return False


def attach(p):
    """Return (browser, context). Reuses a Chrome already listening on PORT."""
    proc = None
    if not _up():
        proc = subprocess.Popen([CHROME, f"--user-data-dir={PROFILE}", f"--remote-debugging-port={PORT}",
                                 "--no-first-run", "--no-default-browser-check", "--start-maximized", "about:blank"],
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(60):
            if _up():
                break
            time.sleep(0.5)
    browser = p.chromium.connect_over_cdp(f"http://127.0.0.1:{PORT}")
    return browser, browser.contexts[0], proc


def bg_page(browser, ctx, url="about:blank"):
    """在后台新建标签页，不抢焦点（ctx.new_page() 会把 Chrome 窗口切到前台）。"""
    s = browser.new_browser_cdp_session()
    with ctx.expect_page() as info:
        s.send("Target.createTarget", {"url": url, "background": True, "newWindow": False})
    s.detach()
    return info.value
