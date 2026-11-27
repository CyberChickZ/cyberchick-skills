import asyncio, json, shlex, subprocess, sys, time
from pathlib import Path
import iterm2

HOME = Path.home()
SNAP_DIR = HOME / ".local/share/iterm-snap/snapshots"
CLAUDE_SESSIONS = HOME / ".claude/sessions"

PERM_FLAGS = ("--dangerously-skip-permissions", "--allow-dangerously-skip-permissions")
HELPER_SUBCMDS = ("bg-pty-host", "bg-spare", "daemon")


def sh(cmd):
    return subprocess.run(cmd, capture_output=True, text=True).stdout


def tty_claude(tty):
    """tty 上第一个真正的 claude 前台进程，返回 (pid, argv)。守护 / pty 辅助进程不算。"""
    tty = tty.replace("/dev/", "")
    for line in sh(["ps", "-t", tty, "-o", "pid=,args="]).splitlines():
        pid, _, args = line.strip().partition(" ")
        argv = shlex.split(args) if args else []
        if not argv or Path(argv[0]).name != "claude":
            continue
        if argv[1:2] and argv[1] in HELPER_SUBCMDS:
            continue
        return pid, argv
    return None, None


def perm_flags(argv):
    """只保留权限相关的 flag，其余一概不带进恢复命令。"""
    out = []
    for a in argv:
        if a in PERM_FLAGS and a not in out:
            out.append(a)
        elif a.startswith("--permission-mode") and a not in out:
            out.append(a)
    return out


def session_cwd(pid):
    f = CLAUDE_SESSIONS / f"{pid}.json"
    if f.exists():
        try:
            return json.loads(f.read_text()).get("cwd")
        except (json.JSONDecodeError, OSError):
            pass
    return None


def resolve_claude(tty):
    """pane 上在跑 claude 就记一笔，但不记具体 session id。

    `claude --resume <id>` 恢复后沿用同一个 sessionId，快照里会出现重复 id，
    restore 时多个 pane 并发 resume 同一会话会失败，而且会自我复制越滚越多。
    所以统一恢复成 `claude agents` 选择界面，由人来挑。
    """
    pid, argv = tty_claude(tty)
    if not argv:
        return None
    return {"mode": "agents", "flags": perm_flags(argv[1:]), "cwd": session_cwd(pid)}


def shell_cwd(pid):
    out = sh(["lsof", "-a", "-d", "cwd", "-p", str(pid), "-Fn"])
    for line in out.splitlines():
        if line.startswith("n"):
            return line[1:]
    return None


async def save(connection):
    app = await iterm2.async_get_app(connection)
    windows = []
    for w in app.terminal_windows:
        tabs = []
        for t in w.tabs:
            title = await t.async_get_variable("titleOverride")
            panes = []
            for s in t.sessions:
                tty = await s.async_get_variable("tty")
                pid = await s.async_get_variable("pid")
                cwd = await s.async_get_variable("path") or (pid and shell_cwd(pid))
                profile = await s.async_get_profile()
                color = None
                if profile.use_tab_color and profile.tab_color:
                    c = profile.tab_color
                    color = [c.red, c.green, c.blue, c.alpha]
                claude = resolve_claude(tty) if tty else None
                if claude and claude.get("cwd"):
                    cwd = claude["cwd"]
                panes.append({"name": s.name, "cwd": cwd, "color": color, "claude": claude})
            tabs.append({"title": title or None, "panes": panes})
        windows.append({"tabs": tabs})
    SNAP_DIR.mkdir(parents=True, exist_ok=True)
    data = json.dumps({"saved_at": time.strftime("%F %T"), "windows": windows}, ensure_ascii=False, indent=2)
    (SNAP_DIR / f"{time.strftime('%Y%m%d-%H%M%S')}.json").write_text(data)
    (SNAP_DIR / "latest.json").write_text(data)
    n_tabs = sum(len(w["tabs"]) for w in windows)
    n_claude = sum(1 for w in windows for t in w["tabs"] for p in t["panes"] if p["claude"])
    print(f"saved {len(windows)} windows, {n_tabs} tabs, {n_claude} claude sessions -> {SNAP_DIR/'latest.json'}")


def pane_command(pane):
    cmd = []
    c = pane.get("claude")
    cwd = (c or {}).get("cwd") or pane.get("cwd")
    if cwd:
        cmd.append(f"cd {shlex.quote(cwd)}")
    if c:
        cmd.append(("claude agents " + " ".join(map(shlex.quote, c.get("flags", [])))).rstrip())
    return " && ".join(cmd)


LOG = HOME / ".local/share/iterm-snap/restore.log"


def log(msg):
    with LOG.open("a") as f:
        f.write(f"{time.strftime('%F %T')} {msg}\n")
    print(msg)


async def step(desc, coro):
    try:
        return await asyncio.wait_for(coro, 15)
    except Exception as e:
        log(f"FAIL {desc}: {type(e).__name__}: {e}")
        return None


async def wait_prompt(connection, session, timeout=15):
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            if await iterm2.async_get_last_prompt(connection, session.session_id):
                await asyncio.sleep(0.3)
                return
        except Exception:
            pass
        await asyncio.sleep(0.3)
    log(f"no prompt detected in {session.session_id}, sending anyway")


async def restore(connection, path):
    snap = json.loads(Path(path).read_text())
    await iterm2.async_get_app(connection)
    log(f"restore {path} (saved {snap['saved_at']})")
    todo = []
    for wi, w in enumerate(snap["windows"]):
        window = None
        for ti, t in enumerate(w["tabs"]):
            if window is None:
                window = await step(f"w{wi} create", iterm2.Window.async_create(connection))
                if window is None:
                    break
                tab = window.current_tab
            else:
                tab = await step(f"w{wi}t{ti} create", window.async_create_tab())
                if tab is None:
                    continue
            session = tab.current_session
            for pi, pane in enumerate(t["panes"]):
                if pi > 0:
                    new = await step(f"w{wi}t{ti}p{pi} split", session.async_split_pane(vertical=True))
                    if new is None:
                        continue
                    session = new
                if pane["color"]:
                    r, g, b, a = pane["color"]
                    change = iterm2.LocalWriteOnlyProfile()
                    change.set_tab_color(iterm2.Color(r, g, b, a))
                    change.set_use_tab_color(True)
                    await step(f"w{wi}t{ti}p{pi} color", session.async_set_profile_properties(change))
                todo.append((f"w{wi}t{ti}p{pi}", session, pane_command(pane)))
            if t["title"]:
                await step(f"w{wi}t{ti} title", tab.async_set_title(t["title"]))
    for desc, session, cmd in todo:
        if cmd:
            await wait_prompt(connection, session)
            await step(f"{desc} send", session.async_send_text(cmd + "\n"))
    log(f"done: {len(todo)} panes")


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else "save"
    if cmd == "save":
        iterm2.run_until_complete(save)
    elif cmd == "restore":
        path = sys.argv[2] if len(sys.argv) > 2 else SNAP_DIR / "latest.json"
        iterm2.run_until_complete(lambda c: restore(c, path))
    elif cmd == "dry-run":
        path = sys.argv[2] if len(sys.argv) > 2 else SNAP_DIR / "latest.json"
        snap = json.loads(Path(path).read_text())
        for wi, w in enumerate(snap["windows"]):
            for t in w["tabs"]:
                print(f"[window {wi}] tab {t['title']!r}")
                for p in t["panes"]:
                    print(f"    color={'yes' if p['color'] else 'no'}  $ {pane_command(p)}")
    elif cmd == "list":
        for f in sorted(SNAP_DIR.glob("2*.json")):
            print(f)
    else:
        print("usage: iterm-snap save | restore [file] | dry-run [file] | list")


if __name__ == "__main__":
    main()
