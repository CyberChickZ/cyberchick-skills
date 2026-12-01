#!/bin/bash
# 验证录制：清该站 cookie → 回放最新录制 → 3 秒后检查是否已登录。
# usage: replaytest.sh <name> <cookie_domain_regex> <origin>
NAME=$1; DOM=$2; ORIG=$3
D="${AI_JOB_SEARCH_DATA:-$HOME/.claude/cyberchick-skills/ai-job-search}"
S="$(cd "$(dirname "$0")" && pwd)"; PY="$D/.venv/bin/python"
CFG() { "$PY" -c "import sys; sys.path.insert(0, '$S'); from _config import browser_cfg; print(browser_cfg()['$1'])"; }
PORT=$(CFG port)
REC=$(ls -t "$D"/recordings/login_"${NAME}"_*.jsonl 2>/dev/null | head -1)
[ -z "$REC" ] && { echo "没有 $NAME 的录制"; exit 1; }
CDP_PORT=$PORT "$PY" - "$DOM" "$ORIG" <<'PYEOF'
import re,sys
from playwright.sync_api import sync_playwright
dom,orig=sys.argv[1],sys.argv[2]
with sync_playwright() as p:
    b=p.chromium.connect_over_cdp("http://127.0.0.1:"+__import__("os").environ["CDP_PORT"]); c=b.contexts[0]
    keep=c.new_page()
    for pg in list(c.pages):
        if pg!=keep: pg.close()
    c.clear_cookies(domain=re.compile(dom))
    s=c.new_cdp_session(keep)
    try: s.send("Storage.clearDataForOrigin",{"origin":orig,"storageTypes":"local_storage,session_storage,indexeddb,cache_storage,service_workers"})
    except Exception: pass
    print('cleared, cookies:',len([k for k in c.cookies() if re.search(dom,k['domain'])]))
PYEOF
cd "$S" && timeout 150 "$PY" replay_login.py "$REC" --speed 1.5 2>&1 | grep -v " move" | grep -E "^\[|replay done|failed|密码" | head -20
sleep 3; CDP_PORT=$PORT "$PY" - "$DOM" <<'PYEOF'
import re,sys
from playwright.sync_api import sync_playwright
dom=sys.argv[1]
with sync_playwright() as p:
    b=p.chromium.connect_over_cdp("http://127.0.0.1:"+__import__("os").environ["CDP_PORT"]); c=b.contexts[0]
    for pg in c.pages:
        host=pg.url.split('/')[2] if '//' in pg.url else ''
        if re.search(dom,host):
            t=pg.inner_text('body')[:6000]
            print('RESULT', pg.url[:70]); print('  logged-in hints:',[w for w in ('Sign Out','Log out','Logout','Candidate Home','My Account','Settings','Profile') if w in t],'| login hints:',[w for w in ('Sign In','Create Account') if w in t])
PYEOF
