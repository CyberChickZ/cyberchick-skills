#!/usr/bin/env python3
"""Replay a sys_record.py recording system-wide.

  .venv/bin/python sys_replay.py <recording.jsonl> [--speed 1.5] [--from N] [--to N] [--moves]

Click targets are resolved in order: Accessibility element (same app, role, title/desc/
identifier) -> image match of the recorded pixel patch on the current screen -> raw
screen coordinates. Brings the recorded front app forward before acting.
"""
import argparse, json, sys, time
from pathlib import Path
import mss
import numpy as np
import cv2
import AppKit
from pynput import keyboard, mouse
from ApplicationServices import AXUIElementCreateApplication, AXUIElementCopyAttributeValue

M, K = mouse.Controller(), keyboard.Controller()
sct = mss.mss()


def ax_attr(el, a):
    err, v = AXUIElementCopyAttributeValue(el, a, None)
    return v if err == 0 else None


def ax_find(pid, want, limit=4000):
    root = AXUIElementCreateApplication(pid)
    q, seen = [root], 0
    keys = [(k, want.get(k)) for k in ("ident", "title", "desc") if want.get(k)]
    if not keys:
        return None
    attr = {"ident": "AXIdentifier", "title": "AXTitle", "desc": "AXDescription"}
    while q and seen < limit:
        el = q.pop(0); seen += 1
        if str(ax_attr(el, "AXRole") or "") == want.get("role"):
            if all(str(ax_attr(el, attr[k]) or "") == v for k, v in keys[:1]):
                pos, size = ax_attr(el, "AXPosition"), ax_attr(el, "AXSize")
                if pos is not None and size is not None:
                    import re
                    p = [float(x) for x in re.findall(r"[-\d.]+", str(pos))[:2]]
                    s = [float(x) for x in re.findall(r"[-\d.]+", str(size))[:2]]
                    return (p[0] + s[0] / 2, p[1] + s[1] / 2)
        q.extend(ax_attr(el, "AXChildren") or [])
    return None


def img_find(patch, ev, thresh=0.85):
    if not patch or not Path(patch).exists():
        return None
    shot = np.array(sct.grab(sct.monitors[0]))[:, :, :3]
    tpl = cv2.imread(patch, cv2.IMREAD_COLOR)
    res = cv2.matchTemplate(np.ascontiguousarray(shot), tpl, cv2.TM_CCOEFF_NORMED)
    _, score, _, (mx, my) = cv2.minMaxLoc(res)
    if score < thresh:
        return None
    scale = shot.shape[1] / sct.monitors[0]["width"]
    box = ev["patch_box"]; x, y = ev["pos"]
    return (sct.monitors[0]["left"] + mx / scale + (x - box["left"]), sct.monitors[0]["top"] + my / scale + (y - box["top"])), score


def activate(front):
    if not front:
        return
    for app in AppKit.NSWorkspace.sharedWorkspace().runningApplications():
        if str(app.bundleIdentifier()) == front.get("bundle"):
            if not app.isActive():
                app.activateWithOptions_(AppKit.NSApplicationActivateIgnoringOtherApps); time.sleep(0.4)
            return app.processIdentifier()
    return None


def key_of(name):
    if len(name) == 1:
        return name
    return getattr(keyboard.Key, name, None)


def main():
    sys.stdout.reconfigure(line_buffering=True)
    ap = argparse.ArgumentParser()
    ap.add_argument("recording"); ap.add_argument("--speed", type=float, default=1.0)
    ap.add_argument("--from", dest="start", type=int, default=0); ap.add_argument("--to", dest="stop", type=int, default=None)
    ap.add_argument("--moves", action="store_true")
    ap.add_argument("--type-scale", type=float, default=0.3, help="打字按键间隔的缩放（默认 0.3 = 缩短 70%%）")
    a = ap.parse_args()
    evs = [json.loads(l) for l in open(a.recording) if l.strip()][a.start:a.stop]
    last = None; last_ty = None
    for i, e in enumerate(evs, a.start):
        ty = e["type"]
        if ty in ("start", "stop", "after_click_shot") or (ty == "move" and not a.moves):
            continue
        import datetime as dt
        t = dt.datetime.fromisoformat(e["ts"])
        if last:
            gap = max((t - last).total_seconds(), 0) / a.speed
            if ty in ("keydown", "keyup") and last_ty in ("keydown", "keyup"):
                gap *= a.type_scale
            time.sleep(min(gap, 3))
        last = t; last_ty = ty
        try:
            if ty == "move":
                M.position = tuple(e["pos"])
            elif ty == "mousedown":
                pid = activate(e.get("front"))
                target, how = None, "xy"
                ax = e.get("ax") or {}
                if pid and ax.get("role"):
                    target = ax_find(pid, ax); how = "ax" if target else how
                if target is None:
                    r = img_find(e.get("patch"), e)
                    if r:
                        target, sc = r; how = f"img({sc:.2f})"
                target = target or tuple(e["pos"])
                M.position = target; time.sleep(0.05)
                M.press(getattr(mouse.Button, e.get("button", "left"), mouse.Button.left))
                print(f"[{i}] click via {how} {ax.get('title') or ax.get('desc') or ''!r} @ {e.get('front', {}).get('app', '')}")
            elif ty == "mouseup":
                M.release(getattr(mouse.Button, e.get("button", "left"), mouse.Button.left))
            elif ty == "scroll":
                M.position = tuple(e["pos"]); M.scroll(*e["delta"])
            elif ty == "keydown":
                k = key_of(e["key"])
                if k is not None:
                    K.press(k)
            elif ty == "keyup":
                k = key_of(e["key"])
                if k is not None:
                    K.release(k)
        except Exception as ex:
            print(f"[{i}] {ty} failed: {ex!s:.120}")
    print("replay done")


if __name__ == "__main__":
    main()
