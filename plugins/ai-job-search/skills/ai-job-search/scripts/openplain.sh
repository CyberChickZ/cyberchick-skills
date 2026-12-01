#!/bin/bash
# 只打开页面（不录制、不连 CDP），给用户先注册/激活账号用；之后再 redo.sh 录登录。
# usage: openplain.sh <url>
D="${AI_JOB_SEARCH_DATA:-$HOME/.claude/cyberchick-skills/ai-job-search}"
S="$(cd "$(dirname "$0")" && pwd)"; PY="$D/.venv/bin/python"
CFG() { "$PY" -c "import sys; sys.path.insert(0, '$S'); from _config import browser_cfg; print(browser_cfg()['$1'])"; }
"$(CFG chrome)" --user-data-dir="$(CFG profile)" "$1" >/dev/null 2>&1 &
