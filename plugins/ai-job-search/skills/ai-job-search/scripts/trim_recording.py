#!/usr/bin/env python3
"""Trim idle time from record_login.py / sys_record.py recordings (in place, no backup — re-record if it breaks).

  python3 trim_recording.py <recording.jsonl> [...] [--lead 1.0] [--tail 5.0] [--max-gap 2.0]

- head: keep the first navigation (replay start URL) + `start`, drop idle before the first real
  action except `--lead` seconds of mouse movement
- tail: keep `--tail` seconds after the last real action (result shots, redirects, popups closing);
  drop the Ctrl+Option+Cmd+S stop chord
- middle: compress any pause longer than `--max-gap` seconds, shifting later timestamps
"""
import argparse, datetime as dt, json
from pathlib import Path

ACT = {"mousedown", "mouseup", "click", "dblclick", "contextmenu", "keydown", "keyup", "input", "change", "select", "submit", "wheel", "paste"}
STOP_KEYS = {"ctrl", "ctrl_l", "ctrl_r", "alt", "alt_l", "alt_r", "cmd", "cmd_l", "cmd_r", "s", "ß"}


def ts(e):
    return dt.datetime.fromisoformat(e["ts"]).timestamp() if e.get("ts") else None


NOISE = {"focus", "page_ready", "resize", "unload", "frame_hook", "frame_hook_failed", "new_page"}


def clean(E):
    """删无效操作：退格抵消的输入、点在 html/body 的空点击、1 秒内同元素连点、纯记录事件、点击前 0.5s 以外的鼠标轨迹。"""
    out = []
    for e in E:
        ty = e["type"]
        if ty in NOISE:
            continue
        if ty in ("click", "mousedown", "mouseup") and (e.get("tag") or (e.get("el") or {}).get("tag") or "").lower() in ("html", "body") \
                and not (e.get("ax") or {}).get("title"):
            continue
        if ty == "click":
            prev = next((x for x in reversed(out) if x["type"] == "click"), None)
            if prev and prev.get("sel") and prev.get("sel") == e.get("sel") and ts(e) and ts(prev) and ts(e) - ts(prev) < 1.0:
                continue
        # 退格抵消：网页 keydown 用 key=Backspace，系统录制用 key=backspace；只抵消紧邻的可打印字符
        if ty == "keydown" and (e.get("key") or "").lower() == "backspace":
            j = len(out) - 1
            while j >= 0 and out[j]["type"] in ("keyup", "input", "move"):
                j -= 1
            if j >= 0 and out[j]["type"] == "keydown" and len(out[j].get("key") or "") == 1 and out[j].get("key") != "•":
                del out[j:]          # 去掉被删的字符及其后的 keyup/input
                continue
        out.append(e)
    # 鼠标轨迹只留点击前 0.5s
    keep = []
    clicks = [ts(e) for e in out if e["type"] in ("mousedown", "click") and ts(e)]
    for e in out:
        if e["type"] == "move" and ts(e) and not any(0 <= c - ts(e) <= 0.5 for c in clicks):
            continue
        keep.append(e)
    return keep


def trim(path, lead, tail, max_gap):
    p = Path(path)
    E = [json.loads(l) for l in p.open() if l.strip()]
    n0 = len(E)
    # 去掉系统录制末尾的停止组合键（Ctrl+Option+Cmd+S）及 stop 事件
    while E and (E[-1]["type"] in ("stop", "keyup", "keydown") and (E[-1]["type"] == "stop" or (E[-1].get("key") or "").lower() in STOP_KEYS)):
        E.pop()
    # 去掉网页脚本模拟的重复点击：紧跟在真实点击之后（同一页面时刻）、坐标 (0,0) 的 click
    dedup = []
    for e in E:
        if e["type"] == "click" and e.get("client") == [0, 0] and dedup:
            prev = next((x for x in reversed(dedup) if x["type"] == "click"), None)
            if prev and abs((e.get("t") or 0) - (prev.get("t") or 0)) <= 50:
                continue
        dedup.append(e)
    E = clean(dedup)
    acts = [i for i, e in enumerate(E) if e["type"] in ACT]
    if not acts:
        return n0, n0
    first, last = acts[0], acts[-1]
    t_first, t_last = ts(E[first]), ts(E[last])
    keep_head = [e for e in E[:first] if e["type"] in ("start",)][:1]
    nav = next((e for e in E[:first] if e["type"] == "navigate" and str(e.get("url", "")).startswith("http")), None)
    if nav:
        keep_head.append(nav)
    pre = [e for e in E[:first] if e["type"] == "move" and ts(e) and ts(e) >= t_first - lead]
    body = E[first:last + 1]
    post = [e for e in E[last + 1:] if ts(e) and ts(e) <= t_last + tail and e["type"] not in ("page_close", "unload", "move")]
    out = keep_head + pre + body + post
    # 压缩中间长停顿：同时平移 ts（ISO）和 t（页面内 ms）
    shift = 0.0; prev = None; res = []
    for e in out:
        cur = ts(e)
        if cur is not None and prev is not None and cur - shift - prev > max_gap:
            shift += (cur - shift - prev) - max_gap
        if cur is not None:
            new = cur - shift
            e["ts"] = dt.datetime.fromtimestamp(new).isoformat(timespec="milliseconds")
            prev = new
        res.append(e)
    # 页面内 t（performance.now）按同一页面递增，长停顿也压缩
    last_t = None; tshift = 0
    for e in res:
        if isinstance(e.get("t"), (int, float)):
            if last_t is not None and e["t"] >= last_t and e["t"] - tshift - last_t > max_gap * 1000:
                tshift += (e["t"] - tshift - last_t) - int(max_gap * 1000)
            if last_t is not None and e["t"] < last_t:   # 新页面，performance.now 重新计时
                tshift = 0
            e["t"] = e["t"] - tshift
            last_t = e["t"]
    with p.open("w") as f:
        for e in res:
            f.write(json.dumps(e, ensure_ascii=False) + "\n")
    dur = lambda L: (ts(L[-1]) - ts(L[0])) if L and ts(L[0]) and ts(L[-1]) else 0
    return n0, len(res), dur(E), dur(res)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("files", nargs="+")
    ap.add_argument("--lead", type=float, default=1.0)
    ap.add_argument("--tail", type=float, default=5.0)
    ap.add_argument("--max-gap", type=float, default=2.0)
    a = ap.parse_args()
    for f in a.files:
        r = trim(f, a.lead, a.tail, a.max_gap)
        print(f"{Path(f).name}: events {r[0]} -> {r[1]}" + (f", duration {r[2]:.0f}s -> {r[3]:.0f}s" if len(r) > 2 else ""))
