#!/usr/bin/env python3
"""Open a headed Chrome (persistent profile) and record every user action as JSONL.

  .venv/bin/python record_login.py <url> [<url> ...]

Records mouse (click/move/wheel with client/page/screen pixel coords, element rect, window geometry, DPR), keystrokes, inputs, selects, submits, key Enter, navigations, popups / new windows,
JS dialogs (logged, left for the user to answer), iframes and downloads. Password fields: keystroke timing/position recorded, characters masked as • in the
recording; the actual value goes straight into macOS Keychain (ai-job-search:<host>) and
is never written to the recording, logs or stdout. A screenshot is saved on every click/submit. Close the window
(or Ctrl-C) to stop. Session cookies stay in the profile for later runs.
"""
import datetime as dt, json, os, sys, time
from pathlib import Path
from patchright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _config import DATA
from _browser import attach, fg_page_no_focus


SHOTS_ON = os.environ.get("REC_SHOTS") == "1"

RECORDER = r"""
(() => {
  // 按 document 去重：iframe 从初始 about:blank 导航时会复用 window 但换掉 document，挂在旧 document 上的监听会丢
  if (document.__recInstalled) return; document.__recInstalled = true;
  const FIRST_WIN = !window.__recWin; window.__recWin = true;
  const sel = el => {
    if (!el || el.nodeType !== 1) return '';
    if (el.id) return '#' + CSS.escape(el.id);
    for (const a of ['data-testid','data-automation-id','name','aria-label','placeholder']) {
      const v = el.getAttribute && el.getAttribute(a); if (v) return `${el.tagName.toLowerCase()}[${a}="${v}"]`;
    }
    const parts = []; let e = el;
    while (e && e.nodeType === 1 && parts.length < 5) {
      let p = e.tagName.toLowerCase(); const par = e.parentElement;
      if (par) { const sib = [...par.children].filter(c => c.tagName === e.tagName); if (sib.length > 1) p += `:nth-of-type(${sib.indexOf(e)+1})`; }
      parts.unshift(p); e = par;
    }
    return parts.join(' > ');
  };
  const pw = el => el && el.type === 'password';
  const txt = el => ((el && (el.innerText || el.value || el.getAttribute && el.getAttribute('aria-label') || '')) + '').trim().slice(0, 80);
  const geo = () => ({win: {x: window.screenX, y: window.screenY, w: window.outerWidth, h: window.outerHeight, iw: innerWidth, ih: innerHeight, dpr: devicePixelRatio}, scroll: {x: scrollX, y: scrollY}});
  const pos = e => ({client: [e.clientX, e.clientY], page: [e.pageX, e.pageY], screen: [e.screenX, e.screenY], button: e.button});
  const rect = el => { try { const r = el.getBoundingClientRect(); return [Math.round(r.x), Math.round(r.y), Math.round(r.width), Math.round(r.height)]; } catch (_) { return null; } };
  const xp = el => { const s = []; for (let e = el; e && e.nodeType === 1; e = e.parentElement) { let i = 1; for (let x = e.previousElementSibling; x; x = x.previousElementSibling) if (x.tagName === e.tagName) i++; s.unshift(e.tagName.toLowerCase() + '[' + i + ']'); } return '/' + s.join('/'); };
  const labelOf = el => { try { if (el.labels && el.labels[0]) return el.labels[0].innerText.trim().slice(0, 80); const id = el.getAttribute('aria-labelledby'); if (id) { const l = document.getElementById(id.split(' ')[0]); if (l) return l.innerText.trim().slice(0, 80); } } catch (_) {} return ''; };
  const info = el => {
    if (!el || el.nodeType !== 1) return null;
    const a = n => el.getAttribute(n) || '';
    const anc = []; for (let e = el.parentElement; e && anc.length < 4; e = e.parentElement) anc.push({tag: e.tagName.toLowerCase(), role: e.getAttribute('role') || '', aria: e.getAttribute('aria-label') || '', cls: (e.className && e.className.baseVal === undefined ? e.className : '').toString().slice(0, 80), testid: e.getAttribute('data-automation-id') || e.getAttribute('data-testid') || ''});
    return {tag: el.tagName.toLowerCase(), role: a('role') || ({A: 'link', BUTTON: 'button', INPUT: a('type') === 'checkbox' ? 'checkbox' : a('type') === 'radio' ? 'radio' : 'textbox', SELECT: 'combobox', TEXTAREA: 'textbox'})[el.tagName] || '',
            text: pw(el) ? '' : (el.innerText || '').trim().slice(0, 120), aria: a('aria-label'), name: a('name'), id: el.id || '', type: a('type'), placeholder: a('placeholder'), title: a('title'), href: a('href').slice(0, 200),
            testid: a('data-automation-id') || a('data-testid'), cls: (el.className && el.className.baseVal === undefined ? el.className : '').toString().slice(0, 120), label: labelOf(el), xpath: xp(el),
            outer: pw(el) ? '' : el.outerHTML.slice(0, 300), ancestors: anc};
  };
  const TOP = window === window.top;
  const postLocal = (path, data) => {
    if (!location.protocol.startsWith('http')) return;
    try {
      fetch(path, {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify(data),
        keepalive: true
      }).catch(() => {});
    } catch (_) {}
  };
  const emit = ev => { if (TOP) { postLocal('/__rec_evt', ev); } else { try { window.top.postMessage({__recEv: ev}, '*'); } catch (_) {} } };
  if (TOP && FIRST_WIN) window.addEventListener('message', m => {
    const ev = m.data && m.data.__recEv; if (!ev) return;
    let off = [0, 0];
    for (const f of document.querySelectorAll('iframe')) { if (f.contentWindow === m.source) { const r = f.getBoundingClientRect(); off = [r.x, r.y]; break; } }
    ev.in_iframe = true; ev.iframe_offset = off; ev.frame_origin = m.origin;
    if (ev.client) { ev.client_in_frame = ev.client; ev.client = [ev.client[0] + off[0], ev.client[1] + off[1]]; }
    if (ev.rect) ev.rect = [ev.rect[0] + off[0], ev.rect[1] + off[1], ev.rect[2], ev.rect[3]];
    if (ev.win) { ev.win.iw = innerWidth; ev.win.ih = innerHeight; }
    postLocal('/__rec_evt', ev);
  }, true);
  const send = (type, el, extra) => emit({type, url: location.href, t: performance.now() | 0, sel: sel(el), tag: el && el.tagName, text: pw(el) ? '' : txt(el), rect: el ? rect(el) : null, ...geo(), ...extra});
  // 只记用户真实操作：网页脚本 dispatch 的合成事件（如 Workday 点 click_filter 后再模拟点一次按钮）isTrusted=false，跳过
  for (const ev of ['mousedown', 'mouseup', 'click', 'dblclick', 'contextmenu'])
    document.addEventListener(ev, e => e.isTrusted && send(ev, e.target, {...pos(e), el: ['mousedown', 'click', 'dblclick', 'contextmenu'].includes(ev) ? info(e.target) : undefined}), true);
  let lastMove = 0;
  document.addEventListener('mousemove', e => { const n = performance.now(); if (n - lastMove > 50) { lastMove = n; emit({type: 'move', url: location.href, t: n | 0, ...pos(e)}); } }, true);
  document.addEventListener('wheel', e => e.isTrusted && send('wheel', e.target, {...pos(e), delta: [e.deltaX, e.deltaY]}), {capture: true, passive: true});
  let lastScroll = 0;
  if (FIRST_WIN) window.addEventListener('scroll', () => { const n = performance.now(); if (n - lastScroll > 150) { lastScroll = n; send('scroll', document.scrollingElement); } }, true);
  document.addEventListener('keydown', e => e.isTrusted && send('keydown', e.target, {key: pw(e.target) && e.key.length === 1 ? '•' : e.key, code: pw(e.target) ? '' : e.code, mods: [e.ctrlKey && 'ctrl', e.metaKey && 'meta', e.altKey && 'alt', e.shiftKey && 'shift'].filter(Boolean)}), true);
  document.addEventListener('input', e => e.isTrusted && send('input', e.target, {value: pw(e.target) ? '•'.repeat((e.target.value || '').length) : e.target.value}), true);
  document.addEventListener('change', e => { const t = e.target; send(t.tagName === 'SELECT' ? 'select' : 'change', t, {value: pw(t) ? '•'.repeat((t.value || '').length) : (t.type === 'checkbox' || t.type === 'radio') ? t.checked : t.value}); }, true);
  document.addEventListener('focusin', e => send('focus', e.target, {el: info(e.target)}), true);
  // 密码只走这条通道：写进钥匙串，不进录制文件/日志。iframe 只发给同源的顶层页面。
  const secret = el => { if (!pw(el) || !el.value) return; const msg = {host: location.host, value: el.value};
    if (TOP) { postLocal('/__rec_sec', msg); } else { try { window.top.postMessage({__recSecret: msg}, location.origin); } catch (_) {} } };
  document.addEventListener('change', e => secret(e.target), true);
  document.addEventListener('submit', e => { for (const x of e.target.querySelectorAll ? e.target.querySelectorAll('input[type=password]') : []) secret(x); }, true);
  document.addEventListener('keydown', e => { if (e.key === 'Enter') secret(e.target); }, true);
  if (TOP && FIRST_WIN) window.addEventListener('message', m => { const s = m.data && m.data.__recSecret; if (s && m.origin === location.origin) postLocal('/__rec_sec', s); }, true);
  document.addEventListener('submit', e => send('submit', e.target), true);
  document.addEventListener('paste', e => send('paste', e.target), true);
  if (FIRST_WIN) { window.addEventListener('resize', () => send('resize', document.body), true); window.addEventListener('beforeunload', () => send('unload', document.body), true); }
  send('page_ready', document.body);
})();
"""


def main():
    sys.stdout.reconfigure(line_buffering=True)
    urls = sys.argv[1:] or ["about:blank"]
    from urllib.parse import urlsplit
    nl = urlsplit(urls[0]).netloc.split(".")
    host = (nl[0] if "myworkdayjobs" in nl or "oraclecloud" in nl else nl[-2]) if urls[0].startswith("http") else "blank"
    global OUT
    OUT = DATA / "recordings" / f"login_{host}_{dt.datetime.now():%Y%m%d_%H%M%S}.jsonl"
    OUT.parent.mkdir(parents=True, exist_ok=True)
    f = OUT.open("a")
    shots = OUT.with_suffix("")
    shots.mkdir(parents=True, exist_ok=True)
    state = {"n": 0}

    def log(ev):
        ev["ts"] = dt.datetime.now().isoformat(timespec="milliseconds")
        if ev["type"] == "move":
            f.write(json.dumps(ev, ensure_ascii=False) + "\n"); return
        f.write(json.dumps(ev, ensure_ascii=False) + "\n"); f.flush()
        print(f"[{ev['type']}] {ev.get('text') or ev.get('value') or ''} @ {ev.get('url','')[:80]}", flush=True)

    with sync_playwright() as p:
        browser, ctx, proc = attach(p)

        def on_rec(src, ev):
            ev = {**ev, "frame": src["frame"].url[:120]}
            if SHOTS_ON and ev["type"] == "mousedown" and ev.get("client"):
                state["n"] += 1
                x, y = ev["client"]; iw, ih = ev["win"]["iw"], ev["win"]["ih"]
                W, H = 180, 90
                clip = {"x": max(0, min(x - W / 2, iw - W)), "y": max(0, min(y - H / 2, ih - H)), "width": W, "height": H}
                patch = shots / f"{state['n']:04d}_patch.png"
                try:
                    src["page"].screenshot(path=str(patch), clip=clip)
                    ev["patch"] = str(patch); ev["patch_clip"] = clip
                except Exception:
                    pass
            if SHOTS_ON and ev["type"] in ("click", "submit", "keydown") and (ev["type"] != "keydown" or ev.get("key") == "Enter"):
                # 结果/报错一般在动作之后才出现：1.5 秒后再截一张（主循环里执行，回调里不能做耗时调用）
                state.setdefault("pending", []).append((time.time() + 1.5, src["page"], shots / f"{state['n']:04d}_{ev['type']}_after.png"))
            if SHOTS_ON and ev["type"] in ("click", "dblclick", "contextmenu", "submit"):
                png = shots / f"{state['n']:04d}_{ev['type']}_full.png"
                try:
                    src["page"].screenshot(path=str(png))
                    ev["screenshot"] = str(png)
                except Exception:
                    pass
            log(ev)

        def on_secret(src, s):
            try:
                import keyring
                svc = f"ai-job-search:{s['host']}"
                if keyring.get_password(svc, "password") != s["value"]:
                    keyring.set_password(svc, "password", s["value"])
                    log({"type": "secret_saved", "service": svc})
            except Exception as ex:
                log({"type": "secret_save_failed", "service": f"ai-job-search:{s.get('host')}", "err": type(ex).__name__})

        def handle_rec_route(route):
            try:
                ev = route.request.post_data_json
                if ev:
                    fr = route.request.frame
                    on_rec({"frame": fr, "page": fr.page}, ev)
            except Exception:
                pass
            route.fulfill(status=204, body="")

        def handle_sec_route(route):
            try:
                s = route.request.post_data_json
                if s:
                    fr = route.request.frame
                    on_secret({"frame": fr, "page": fr.page}, s)
            except Exception:
                pass
            route.fulfill(status=204, body="")

        ctx.route("**/__rec_evt", handle_rec_route)
        ctx.route("**/__rec_sec", handle_sec_route)
        ctx.add_init_script(RECORDER)

        def inject(fr):
            # 跨域 iframe（如 Apple 登录框 idmsa.apple.com）不一定吃到 init script，导航后主动再注一次
            try:
                fr.evaluate(RECORDER)
                ok = fr.evaluate("!!document.__recInstalled")
                if fr != fr.page.main_frame:
                    log({"type": "frame_hook", "url": fr.url, "binding": ok})
            except Exception as ex:
                log({"type": "frame_hook_failed", "url": fr.url, "err": str(ex)[:120]})

        def watch(page):
            page.on("framenavigated", lambda fr: log({"type": "navigate" if fr == page.main_frame else "frame_navigate", "url": fr.url}))
            page.on("framenavigated", lambda fr: fr.url.startswith("http") and inject(fr))
            page.on("frameattached", lambda fr: fr.url.startswith("http") and inject(fr))
            # JS 对话框只记录不处理：有界面模式下由用户自己点
            page.on("dialog", lambda d: log({"type": "dialog", "kind": d.type, "text": d.message[:200], "url": page.url}))
            page.on("popup", lambda pop: log({"type": "popup", "opener": page.url, "url": pop.url}))
            page.on("close", lambda pg: log({"type": "page_close", "url": pg.url}))
            page.on("download", lambda dl: log({"type": "download", "url": dl.url, "file": dl.suggested_filename}))

        ctx.on("page", lambda pg: (watch(pg), log({"type": "new_page", "url": pg.url})))
        for pg in ctx.pages:
            watch(pg)
            try:
                pg.evaluate(RECORDER)
            except Exception:
                pass

        mine = []
        ctx.on("page", lambda pg: mine.append(pg) if any(op in mine for op in [pg.opener()] if op) else None)
        for i, u in enumerate(urls):
            blank = [x for x in ctx.pages if x.url == "about:blank"]
            if blank:
                pg = blank[0]
                mine.append(pg)
                pg.goto(u)
            else:
                pg = fg_page_no_focus(browser, ctx, u)
                mine.append(pg)

        print(f"recording -> {OUT}\n关掉这个标签页（及它弹出的窗口）即停止；Chrome 不会关。", flush=True)
        try:
            # 必须用 Playwright 的等待：time.sleep 期间不会派发浏览器事件（点击、跳转、关页都会丢）
            while True:
                alive = [x for x in mine if not x.is_closed()]
                if not alive:
                    break
                try:
                    alive[0].wait_for_timeout(300)
                except Exception:
                    pass
                now = time.time()
                for item in [x for x in state.get("pending", []) if x[0] <= now]:
                    state["pending"].remove(item)
                    try:
                        item[1].screenshot(path=str(item[2]))
                        log({"type": "after_shot", "screenshot": str(item[2]), "url": item[1].url})
                    except Exception:
                        pass
        except KeyboardInterrupt:
            pass
    f.close()
    print(f"saved {OUT}")


if __name__ == "__main__":
    main()