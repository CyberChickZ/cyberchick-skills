#!/usr/bin/env python3
"""Replay a recording made by record_login.py in the same headed Chrome profile.

  .venv/bin/python replay_login.py <recording.jsonl> [--speed 1.5] [--from 0] [--moves]

Clicks use the recorded selector when it matches exactly one visible element, otherwise
the recorded pixel position. Keystrokes are re-typed. Masked password keys (•) are
replaced by the password stored in macOS Keychain (service ai-job-search:<host>, saved
automatically by record_login.py).
"""
import argparse, json, re, sys, time
from pathlib import Path
from urllib.parse import urlsplit
from patchright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _config import DATA
from _browser import attach, fg_page_no_focus

SPECIAL = {"Enter", "Tab", "Backspace", "Delete", "Escape", "ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight", "Home", "End", "PageUp", "PageDown"}


def same(a, b):
    a, b = urlsplit(a or ""), urlsplit(b or "")
    return (a.netloc, a.path.rstrip("/")) == (b.netloc, b.path.rstrip("/"))


def _unique(loc):
    try:
        return loc.count() == 1 and loc.first.is_visible()
    except Exception:
        return False


def root_for(page, e):
    """iframe 里录的事件到对应 frame 里找元素（按 frame URL 的 host+path 匹配）。"""
    if not e.get("in_iframe"):
        return page
    for _ in range(20):
        for fr in page.frames:
            if fr != page.main_frame and same(fr.url, e.get("url")):
                return fr
        page.wait_for_timeout(500)
    return page


def locate(page, e, md):
    """Return (how, locator_or_xy). Order: css selector -> role/label/text -> xpath -> image patch -> raw xy."""
    el = (md or {}).get("el") or e.get("el") or {}
    root = root_for(page, e)
    # 录制压缩了等待时间，页面可能还没渲染出目标元素：先等它出现（最多 4 秒）
    if e.get("sel"):
        try:
            root.locator(e["sel"]).first.wait_for(state="visible", timeout=4000)
        except Exception:
            pass
    if e.get("sel") and _unique(root.locator(e["sel"])):
        return "sel", root.locator(e["sel"]).first
    tries = []
    if el.get("testid"):
        tries.append(root.locator(f'[data-automation-id="{el["testid"]}"], [data-testid="{el["testid"]}"]'))
    name = el.get("aria") or el.get("text") or el.get("label")
    if el.get("role") and name:
        tries.append(root.get_by_role(el["role"], name=name, exact=True))
    if el.get("label"):
        tries.append(root.get_by_label(el["label"], exact=True))
    if el.get("placeholder"):
        tries.append(root.get_by_placeholder(el["placeholder"], exact=True))
    if el.get("text") and len(el["text"]) < 60:
        tries.append(root.get_by_text(el["text"], exact=True))
    if el.get("xpath"):
        tries.append(root.locator("xpath=" + el["xpath"]))
    for loc in tries:
        if _unique(loc):
            return "dom", loc.first
    patch = (md or {}).get("patch")
    if patch and Path(patch).exists():
        try:
            import cv2, numpy as np
            shot = cv2.imdecode(np.frombuffer(page.screenshot(), np.uint8), cv2.IMREAD_COLOR)
            tpl = cv2.imread(patch, cv2.IMREAD_COLOR)
            dpr = page.evaluate("devicePixelRatio")
            res = cv2.matchTemplate(shot, tpl, cv2.TM_CCOEFF_NORMED)
            _, score, _, (mx, my) = cv2.minMaxLoc(res)
            if score >= 0.85:
                clip = md["patch_clip"]; cx, cy = md["client"]
                return f"img({score:.2f})", (mx / dpr + (cx - clip["x"]), my / dpr + (cy - clip["y"]))
        except Exception as ex:
            print(f"  image match failed: {ex!s:.80}")
    return "xy", tuple(e["client"])


def keychain_password(host):
    svc = f"ai-job-search:{host}"
    try:
        import keyring
        pw = keyring.get_password(svc, "password")
        if pw:
            return pw
    except Exception:
        pass
    import subprocess
    try:
        return subprocess.run(["security", "find-generic-password", "-s", svc, "-w"],
                              capture_output=True, text=True, check=True).stdout.rstrip("\n")
    except Exception:
        return None


MAIL_OTP = r'''
on run argv
    set senderKey to item 1 of argv
    set sinceSecs to (item 2 of argv) as integer
    tell application "Mail"
        check for new mail
        set cutoff to (current date) - sinceSecs
        set ms to (messages of inbox whose sender contains senderKey and date received > cutoff)
        if (count of ms) is 0 then return ""
        set best to item 1 of ms
        repeat with m in ms
            if date received of m > date received of best then set best to m
        end repeat
        return (subject of best) & linefeed & (content of best)
    end tell
end run
'''


def mail_otp(sender, since_ts, digits=6, wait=60, timeout=120):
    import subprocess, time
    time.sleep(wait)
    end = time.time() + timeout
    while time.time() < end:
        since = int(time.time() - since_ts) + 5
        r = subprocess.run(["osascript", "-e", MAIL_OTP, sender, str(since)], capture_output=True, text=True)
        if r.returncode != 0:
            print(f"  Mail.app 读取失败: {r.stderr.strip()[:200]}")
        m = re.search(rf"(?<!\d)\d{{{digits}}}(?!\d)", r.stdout)
        if m:
            return m.group(0)
        time.sleep(5)
    return None


def main():
    sys.stdout.reconfigure(line_buffering=True)
    import time
    t_start = time.time()
    ap = argparse.ArgumentParser()
    ap.add_argument("recording")
    ap.add_argument("--speed", type=float, default=1.0)
    ap.add_argument("--type-scale", type=float, default=0.3, help="打字按键间隔的缩放（默认 0.3 = 缩短 70%%）")
    ap.add_argument("--from", dest="start", type=int, default=0)
    ap.add_argument("--to", dest="stop", type=int, default=None, help="stop before this event index")
    ap.add_argument("--moves", action="store_true", help="also replay mouse movement paths")
    ap.add_argument("--no-password", action="store_true",
                    help="do NOT type passwords (agents/assistants must use this); default types the Keychain password")
    a = ap.parse_args()
    evs = [json.loads(l) for l in open(a.recording) if l.strip()][a.start:a.stop]
    with sync_playwright() as p:
        browser, ctx, proc = attach(p)
        tabs = [x for x in ctx.pages if x.url.startswith(("http", "about:")) and "/glic" not in x.url]  # 跳过 Chrome 侧栏（Gemini glic）等非标签页
        cur = {"page": tabs[0] if tabs else fg_page_no_focus(browser, ctx)}
        def alive_pages():
            return [x for x in ctx.pages if not x.is_closed()]
        def on_new(pg):
            cur.update(page=pg)
            pg.on("close", lambda _: cur.update(page=(alive_pages() or [cur["page"]])[-1]))
        ctx.on("page", on_new)
        ctx.on("page", lambda pg: pg.on("dialog", lambda d: (print(f"  dialog {d.type}: {d.message[:80]} -> accept"), d.accept())))
        cur["page"].on("dialog", lambda d: d.accept())
        first = next((e for e in evs if e.get("url", "").startswith("http")), None)
        if first:
            try:
                cur["page"].goto(first["url"])
            except Exception as ex:  # 站点首跳重定向（如 Workday /login → /en-US/...）会让 goto 报 ERR_ABORTED，页面其实已在加载
                if "ERR_ABORTED" not in str(ex):
                    raise
                cur["page"].wait_for_timeout(1000)
                if not cur["page"].url.startswith("http"):
                    cur["page"].goto(first["url"], wait_until="domcontentloaded")
                cur["page"].wait_for_load_state("domcontentloaded")
        last_t = None
        last_ty = None
        last_md = None
        last_click = None
        filled = {}
        for i, e in enumerate(evs, a.start):
            if cur["page"].is_closed() and alive_pages():
                cur["page"] = alive_pages()[-1]
            url0 = e.get("url", "")
            if url0.startswith("http") and not e.get("in_iframe") and not same(cur["page"].url, url0):
                for x in alive_pages():
                    if same(x.url, url0):
                        cur["page"] = x; break
            ty, page = e["type"], cur["page"]
            if ty == "move" and not a.moves:
                continue
            t = e.get("t")
            if t is not None and last_t is not None and 0 < t - last_t:
                gap = (t - last_t) / a.speed
                if ty in ("keydown", "input") and last_ty in ("keydown", "input"):
                    gap *= a.type_scale
                page.wait_for_timeout(min(gap, 1000))
            last_t = t if t is not None else last_t
            last_ty = ty
            url = e.get("url", "")
            if not e.get("in_iframe") and ty in ("click", "dblclick", "keydown", "select", "change", "wheel", "scroll", "submit") and url.startswith("http") and not same(page.url, url):
                for _ in range(10):
                    if same(cur["page"].url, url):
                        break
                    cur["page"].wait_for_timeout(500)
                page = cur["page"]
                if not same(page.url, url) and re.search(r"oauth|signin|login|auth\?|accountchooser|idmsa|authorize", url, re.I):
                    print(f"[{i}] skip goto auth url (等页面自己跳转): {url[:70]}")
                    continue
                if not same(page.url, url):
                    print(f"[{i}] goto {url[:90]}")
                    page.goto(url); page.wait_for_load_state("domcontentloaded")
            try:
                if ty == "move":
                    page.mouse.move(*e["client"])
                elif ty == "otp":
                    print(f"[{i}] 等 {e.get('wait', 60)} 秒后从 Mail.app 取 {e['sender']} 的验证码…")
                    code = mail_otp(e["sender"], t_start, e.get("digits", 6), e.get("wait", 60), e.get("timeout", 120))
                    if not code:
                        print(f"[{i}] 没取到验证码，停止回放"); sys.exit(2)
                    root_for(page, e).locator(e["sel"]).first.click(timeout=5000)
                    page.keyboard.type(code, delay=80)
                    print(f"[{i}] 验证码已填入")
                elif ty == "mousedown":
                    last_md = e
                elif ty in ("click", "dblclick") and last_click and last_click.get("client") == e.get("client") and abs((e.get("t") or 0) - (last_click.get("t") or 0)) < 100:
                    continue
                elif ty in ("click", "dblclick"):
                    last_click = e
                    md = last_md if last_md and last_md.get("client") == e.get("client") else None
                    how, target = locate(page, e, md)
                    if how == "xy" or how.startswith("img"):
                        if how == "xy":
                            sc = e.get("scroll") or {}
                            page.evaluate("([x,y]) => window.scrollTo(x,y)", [sc.get("x", 0), sc.get("y", 0)])
                        (page.mouse.dblclick if ty == "dblclick" else page.mouse.click)(*target)
                    else:
                        (target.dblclick if ty == "dblclick" else target.click)(timeout=2000)
                    print(f"[{i}] {ty} via {how} {e.get('text','')[:40]!r}")
                elif ty == "keydown":
                    k = e.get("key", "")
                    if k == "•":
                        if not filled.get(e.get("sel")):
                            host = urlsplit(e.get("url") or page.url).netloc
                            pw = keychain_password(host)
                            if pw is None:
                                print(f"[{i}] 钥匙串里没有 ai-job-search:{host} 的密码"); sys.exit(2)
                            page.keyboard.type(pw); filled[e.get("sel")] = True
                            # print(f"[{i}] 密码已从钥匙串键入")
                        continue
                    mods = e.get("mods") or []
                    if k in SPECIAL or mods and k not in ("Shift",):
                        combo = "+".join([{"meta": "Meta", "ctrl": "Control", "alt": "Alt", "shift": "Shift"}[m] for m in mods if m != "shift" or k in SPECIAL] + [k])
                        page.keyboard.press(combo)
                    elif len(k) == 1:
                        page.keyboard.type(k)
                elif ty == "select" and e.get("sel"):
                    page.select_option(e["sel"], str(e.get("value")))
                elif ty == "change" and isinstance(e.get("value"), bool) and e.get("sel"):
                    page.locator(e["sel"]).first.set_checked(e["value"])
                elif ty == "change" and isinstance(e.get("value"), str) and e["value"] and set(e["value"]) != {"•"} and e.get("sel"):
                    # 整段填入（Chrome 自动填充 / 粘贴）没有逐键 keydown：直接 fill
                    loc = root_for(page, e).locator(e["sel"]).first
                    if loc.input_value(timeout=3000) != e["value"]:
                        loc.fill(e["value"]); print(f"[{i}] fill {e['sel'][:40]} = {e['value'][:30]!r}")
                elif ty == "wheel":
                    page.mouse.move(*e["client"]); page.mouse.wheel(*e["delta"])
                elif ty == "scroll":
                    sc = e.get("scroll") or {}
                    page.evaluate("([x,y]) => window.scrollTo(x,y)", [sc.get("x", 0), sc.get("y", 0)])
                elif ty == "submit":
                    empty = page.evaluate("() => [...document.querySelectorAll('input[type=password]')].some(x => x.offsetParent && !x.value)")
                    waited = 0
                    while empty and waited < 20:
                        if waited == 0:
                            print(f"[{i}] 密码框为空：等 Chrome 自动填充或手动输入（最多 20 秒）…")
                        page.wait_for_timeout(1000); waited += 1
                        empty = page.evaluate("() => [...document.querySelectorAll('input[type=password]')].some(x => x.offsetParent && !x.value)")
                    if empty:
                        print(f"[{i}] 密码一直没填上，停止回放"); sys.exit(2)
            except Exception as ex:
                print(f"[{i}] {ty} failed: {ex!s:.120}")
        print("replay done", flush=True)
        # Chrome 是独立进程，脚本直接退出，不等窗口关闭


if __name__ == "__main__":
    main()