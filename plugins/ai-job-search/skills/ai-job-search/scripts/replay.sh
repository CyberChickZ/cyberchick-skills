#!/bin/bash
# usage: replay.sh <site> [extra args]   e.g.  replay.sh micron --fill-password
# 找 recordings/ 里该站点最新的 login_<site>_*.jsonl，用 venv 的 python 直接回放。
D="${AI_JOB_SEARCH_DATA:-$HOME/.claude/cyberchick-skills/ai-job-search}"
SITE="$1"; shift
REC=$(ls -t "$D"/recordings/login_"$SITE"_*.jsonl 2>/dev/null | head -1)
[ -z "$REC" ] && { echo "没有 $SITE 的录制"; exit 1; }
exec "$D/.venv/bin/python" "$(dirname "$0")/replay_login.py" "$REC" --speed 2 "$@"
