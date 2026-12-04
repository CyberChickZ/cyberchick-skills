#!/usr/bin/env python3
"""System-wide (macOS) recorder: every mouse/keyboard event in any app, with pixel coords,
front app/window, the Accessibility element under the cursor, a pixel patch around each
click and a full-screen shot.

  .venv/bin/python sys_record.py [name]
Stop: Ctrl+Option+Cmd+S (or kill). Needs Accessibility, Input Monitoring and Screen
Recording permission for the terminal/python running it. Keystrokes typed into secure
(password) fields are not delivered by macOS and therefore not recorded.
"""
import os, datetime as dt, json, sys, threading, time
from pathlib import Path
import mss, mss.tools
from pynput import keyboard, mouse
import AppKit, Quartz
from ApplicationServices import (AXUIElementCreateSystemWide, AXUIElementCopyElementAtPosition,
                                 AXUIElementCopyAttributeValue, AXUIElementGetPid)

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _config import DATA

name = next((a for a in sys.argv[1:] if not a.startswith("--")), "sys")
OUT = DATA / "recordings" / f"{name}_{dt.datetime.now():%Y%m%d_%H%M%S}.jsonl"
SHOTS = OUT.with_suffix(""); SHOTS.mkdir(parents=True, exist_ok=True)
f = OUT.open("a"); lock = threading.Lock(); state = {"n": 0, "last_move": 0, "mods": set()}
SYS = AXUIElementCreateSystemWide()
sct = mss.mss()
SHOTS_ON = os.environ.get("REC_SHOTS") == "1"
SCALE = AppKit.NSScreen.mainScreen().backingScaleFactor()


def ax_attr(el, a):
    err, v = AXUIElementCopyAttributeValue(el, a, None)
    return v if err == 0 else None


def app_of(el):
    try:
        err, pid = AXUIElementGetPid(el, None)
        if err == 0 and pid:
            a = AppKit.NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)
            return {"pid": int(pid), "app": str(a.localizedName()) if a else "", "bundle": str(a.bundleIdentifier()) if a else ""}
    except Exception:
        pass
    return {}


def focused_target():
    el = ax_attr(SYS, "AXFocusedUIElement")
    if el is None:
        return {}
    out = app_of(el)
    out["role"] = str(ax_attr(el, "AXRole") or ""); out["desc"] = str(ax_attr(el, "AXDescription") or "")[:60]
    return out


# 这些程序里的操作不录（终端、AI 聊天、编辑器）；--exclude 可覆盖，逗号分隔，匹配 app 名或 bundle id 子串
from _config import config as _cfg, DEFAULTS as _DEF
_cli = next((a.split("=", 1)[1] for a in sys.argv if a.startswith("--exclude=")), None)
EXCLUDE = [s.strip().lower() for s in (_cli.split(",") if _cli else _cfg().get("sys_record_exclude", _DEF["sys_record_exclude"])) if s.strip()]


def excluded(tgt):
    s = (tgt.get("app", "") + " " + tgt.get("bundle", "")).lower()
    return any(x in s for x in EXCLUDE)


def ax_at(x, y):
    err, el = AXUIElementCopyElementAtPosition(SYS, x, y, None)
    if err != 0 or el is None:
        return None
    out = {k: (str(ax_attr(el, a)) if ax_attr(el, a) is not None else "") for k, a in
           [("role", "AXRole"), ("subrole", "AXSubrole"), ("title", "AXTitle"), ("desc", "AXDescription"),
            ("value", "AXValue"), ("ident", "AXIdentifier"), ("help", "AXHelp")]}
    if out["subrole"] == "AXSecureTextField":
        out["value"] = ""
    chain, p = [], ax_attr(el, "AXParent")
    while p is not None and len(chain) < 4:
        chain.append({"role": str(ax_attr(p, "AXRole") or ""), "title": str(ax_attr(p, "AXTitle") or "")[:60]})
        p = ax_attr(p, "AXParent")
    out["parents"] = chain
    out["target"] = app_of(el)
    for k in out:
        if isinstance(out[k], str):
            out[k] = out[k][:120]
    return out


def front():
    app = AppKit.NSWorkspace.sharedWorkspace().frontmostApplication()
    pid = app.processIdentifier()
    win = {}
    for w in Quartz.CGWindowListCopyWindowInfo(Quartz.kCGWindowListOptionOnScreenOnly | Quartz.kCGWindowListExcludeDesktopElements, Quartz.kCGNullWindowID) or []:
        if w.get("kCGWindowOwnerPID") == pid and w.get("kCGWindowLayer") == 0:
            b = w.get("kCGWindowBounds", {})
            win = {"title": str(w.get("kCGWindowName") or ""), "bounds": [b.get("X"), b.get("Y"), b.get("Width"), b.get("Height")]}
            break
    return {"app": str(app.localizedName()), "bundle": str(app.bundleIdentifier()), "pid": pid, "window": win}


def log(ev):
    ev["ts"] = dt.datetime.now().isoformat(timespec="milliseconds")
    with lock:
        f.write(json.dumps(ev, ensure_ascii=False) + "\n"); f.flush()
    if ev["type"] not in ("move",):
        print(f"[{ev['type']}] {ev.get('key') or (ev.get('ax') or {}).get('title') or ''} @ {ev.get('front', {}).get('app', '')}", flush=True)


def shot_patch(x, y, n):
    if not SHOTS_ON: return None, None
    W, H = 180, 90
    mon = {"left": int(x - W / 2), "top": int(y - H / 2), "width": W, "height": H}
    p = SHOTS / f"{n:04d}_patch.png"
    try:
        img = sct.grab(mon); mss.tools.to_png(img.rgb, img.size, output=str(p)); return str(p), mon
    except Exception:
        return None, mon


def shot_full(n, tag):
    if not SHOTS_ON: return None
    p = SHOTS / f"{n:04d}_{tag}_full.png"
    try:
        sct.shot(mon=-1, output=str(p)); return str(p)
    except Exception:
        return None


def on_click(x, y, button, pressed):
    ev = {"type": "mousedown" if pressed else "mouseup", "pos": [x, y], "scale": SCALE, "button": str(button).split(".")[-1], "front": front()}
    if pressed:
        ax = ax_at(x, y)
        state["skip_mouse"] = bool(ax and excluded(ax.get("target") or {}))
        if state["skip_mouse"]:
            print(f"[skip] click in {(ax.get('target') or {}).get('app')}", flush=True); return
        state["n"] += 1
        ev["ax"] = ax
        ev["patch"], ev["patch_box"] = shot_patch(x, y, state["n"])
        ev["n"] = state["n"]
    if not pressed and state.get("skip_mouse"):
        return
    log(ev)
    if not pressed and SHOTS_ON:
        threading.Thread(target=lambda n=state["n"]: log({"type": "after_click_shot", "n": n, "screenshot": shot_full(n, "after")}), daemon=True).start()


def on_move(x, y):
    now = time.time()
    if now - state["last_move"] > 0.05:
        state["last_move"] = now
        log({"type": "move", "pos": [x, y]})


def on_scroll(x, y, dx, dy):
    log({"type": "scroll", "pos": [x, y], "delta": [dx, dy], "front": front()})


STOP = {keyboard.Key.ctrl, keyboard.Key.alt, keyboard.Key.cmd}


def kname(k):
    return k.char if isinstance(k, keyboard.KeyCode) and k.char else (str(k).split(".")[-1] if isinstance(k, keyboard.Key) else str(k))


def on_press(k):
    base = {keyboard.Key.ctrl_l: keyboard.Key.ctrl, keyboard.Key.ctrl_r: keyboard.Key.ctrl, keyboard.Key.alt_l: keyboard.Key.alt,
            keyboard.Key.alt_r: keyboard.Key.alt, keyboard.Key.cmd_l: keyboard.Key.cmd, keyboard.Key.cmd_r: keyboard.Key.cmd}.get(k, k)
    if base in STOP:
        state["mods"].add(base)
    if STOP <= state["mods"] and isinstance(k, keyboard.KeyCode) and (k.char or "").lower() in ("s", "ß"):
        log({"type": "stop"}); return False
    tgt = focused_target()
    if excluded(tgt):
        state["skip_keys"] = True; return
    state["skip_keys"] = False
    log({"type": "keydown", "key": kname(k), "mods": sorted(kname(m) for m in state["mods"]), "front": front(), "target": tgt})


def on_release(k):
    base = {keyboard.Key.ctrl_l: keyboard.Key.ctrl, keyboard.Key.ctrl_r: keyboard.Key.ctrl, keyboard.Key.alt_l: keyboard.Key.alt,
            keyboard.Key.alt_r: keyboard.Key.alt, keyboard.Key.cmd_l: keyboard.Key.cmd, keyboard.Key.cmd_r: keyboard.Key.cmd}.get(k, k)
    state["mods"].discard(base)
    if state.get("skip_keys"):
        return
    log({"type": "keyup", "key": kname(k)})


def main():
    sys.stdout.reconfigure(line_buffering=True)
    log({"type": "start", "front": front(), "screens": [dict(m) for m in sct.monitors], "scale": SCALE})
    print(f"recording -> {OUT}\nCtrl+Option+Cmd+S 停止。", flush=True)
    ml = mouse.Listener(on_click=on_click, on_move=on_move, on_scroll=on_scroll); ml.start()
    with keyboard.Listener(on_press=on_press, on_release=on_release) as kl:
        kl.join()
    ml.stop(); f.close(); print(f"saved {OUT}")


if __name__ == "__main__":
    main()
