#!/bin/bash
# 重来：停录制器 → 删该站旧录制 → 清该站 cookie/本地存储 → 打开页面，同时开网页录制和系统录制。
# usage: redo.sh <name> <cookie_domain_regex> <url> [origins...]
#   e.g. redo.sh cisco 'cisco\.wd5\.myworkdayjobs\.com$' https://cisco.wd5.myworkdayjobs.com/... https://cisco.wd5.myworkdayjobs.com
NAME=$1; DOM=$2; URL=$3; shift 3
D="${AI_JOB_SEARCH_DATA:-$HOME/.claude/cyberchick-skills/ai-job-search}"
S="$(cd "$(dirname "$0")" && pwd)"; PY="$D/.venv/bin/python"
CFG() { "$PY" -c "import sys; sys.path.insert(0, '$S'); from _config import browser_cfg; print(browser_cfg()['$1'])"; }
PORT=$(CFG port); L="$D/recordings/logs"; mkdir -p "$L"
pkill -f record_login.py; pkill -f sys_record.py; sleep 1
rm -rf "$D"/recordings/login_"${NAME}"_* "$D"/recordings/"${NAME}"_sys_*
CDP_PORT=$PORT "$PY" - "$DOM" "$@" <<'PYEOF'
import os, re, sys
from patchright.sync_api import sync_playwright

dom = sys.argv[1]
origins = sys.argv[2:]
with sync_playwright() as p:
    b = p.chromium.connect_over_cdp("http://127.0.0.1:" + os.environ["CDP_PORT"])
    c = b.contexts[0]
    bs = b.new_browser_cdp_session()
    with c.expect_page() as info:
        bs.send("Target.createTarget", {"url": "about:blank", "background": True, "newWindow": False})
    keep = info.value
    for pg in list(c.pages):
        if pg != keep and re.search(dom, pg.url.split('/')[2] if '//' in pg.url else ''):
            pg.close()
    c.clear_cookies(domain=re.compile(dom))
    s = c.new_cdp_session(keep)
    for o in origins:
        try:
            s.send("Storage.clearDataForOrigin", {
                "origin": o,
                "storageTypes": "local_storage,session_storage,indexeddb,cache_storage,service_workers",
            })
        except Exception:
            pass
    print('cookies left:', len([k for k in c.cookies() if re.search(dom, k['domain'])]))
    s.detach()
    bs.detach()
    if len(c.pages) > 1:
        keep.close()  # 清理完就关掉借用的空白页；只剩它一个时留给录制器复用
PYEOF
(cd "$S" && "$PY" sys_record.py "${NAME}_sys" > "$L/rec_${NAME}_sys.log" 2>&1 &)
(cd "$S" && "$PY" record_login.py "$URL" > "$L/rec_${NAME}.log" 2>&1 &)
for _ in $(seq 1 60); do grep -q "recording ->\|Error\|Traceback" "$L/rec_${NAME}.log" 2>/dev/null && break; sleep 1; done
grep -h "recording ->\|Error\|Traceback" "$L/rec_${NAME}_sys.log" "$L/rec_${NAME}.log" | cut -c1-160