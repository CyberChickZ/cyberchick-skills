---
name: iterm-snap
description: 保存/恢复整套 iTerm2 窗口、标签、分屏布局，连同每个 pane 的工作目录、标签颜色和正在跑的 Claude Code 会话（自动 --resume 回原对话）。用户说"存一下终端 / 恢复终端 / 重启前存一下 / iterm-snap / 把窗口恢复回来"时用。
---

# iterm-snap

把当前 iTerm2 的**窗口 → 标签 → 分屏**结构整个存成 JSON，之后一条命令重建：每个 pane 回到原来的 cwd，标签颜色和标题照旧，原本在跑 Claude Code 的 pane 自动 `--resume` 回原对话；多个 pane 挂同一个对话时，只有第一个自动恢复，其余开 `claude agents` 选择界面避免冲突。

重启 / 升级 / 关机前跑一次 `save`，起来之后 `restore`。

## 命令

```bash
iterm-snap save              # 存当前布局 -> ~/.local/share/iterm-snap/snapshots/latest.json + 时间戳副本
iterm-snap dry-run [file]    # 只打印每个 pane 会执行什么命令，不动终端。恢复前先看这个
iterm-snap restore [file]    # 重建窗口/标签/分屏并逐个发送命令，默认用 latest.json
iterm-snap list              # 列出历史快照
```

`restore` 不带文件就用 `latest.json`；要回到更早的状态，从 `list` 里挑一个传进去。

## 前置

1. iTerm2 → Settings → General → Magic → **Enable Python API**（没开就连不上，`save` 会直接卡住）
2. 安装：`bash ${CLAUDE_PLUGIN_ROOT}/scripts/install.sh`
   建 venv、装 `iterm2`、把 `iterm-snap` 放进 `~/.local/bin`。重跑一次就是升级。

## 它怎么认 Claude 会话

对每个 pane：拿到 tty → `ps -t` 找 argv[0] 是 `claude` 的前台进程（`bg-pty-host` / `bg-spare` / `daemon` 这类辅助进程跳过）。找到后分两种：

| 记成 | 条件 | 恢复成 |
|---|---|---|
| `resume` | `~/.claude/sessions/<pid>.json` 里有 sessionId，且 `~/.claude/projects/*/<id>.jsonl` 确实存在 | `claude <权限flag> --resume <id>` —— 直接回到原对话 |
| `agents` | 本来就是 `claude agents`；或拿不到 sessionId（`claude attach`、包装脚本等） | `claude agents <权限flag>` —— 开选择界面自己挑 |

只有权限相关的 flag（`--dangerously-skip-permissions` / `--allow-dangerously-skip-permissions` / `--permission-mode …`）会被带进恢复命令，其余一概丢掉；`--resume` 的 id 一律现读，不会把上一轮的 id 带进来。

tty 上没有 claude 的 pane 只 `cd`。tty 上**有** claude 但认不出会话的，退到 `claude agents`，**不会**静默变成只 cd。

### 去重（关键）

`claude --resume <id>` 恢复后**沿用同一个 sessionId**，不生成新的。所以一旦两个 pane 在同一会话上 resume 过，下次 save 会把它们都记成同一个 id，restore 时多个 pane 并发 resume 同一会话会失败 —— 而且重复会自我复制，越滚越多。

`save` 因此在写盘前去重：**同一个 sessionId 只有第一个 pane 保留 `resume`，其余降级成 `claude agents`**，并在输出里提示降了几个。

```
saved 1 windows, 12 tabs, 7 claude panes (2 auto-resume, 5 picker)  [2 个 pane 和别人共用同一个 session，已降级成选择界面]
```

看到这条提示，说明你当时确实有多个 pane 挂在同一个对话上，可以顺手关掉多余的。

## 排查

- **`save` 卡住 / 连不上**：Python API 没开，见前置第 1 条。
- **某个 pane 恢复后只 cd 了**：存快照时那个 tty 上没有 argv[0] 为 `claude` 的前台进程。先 `dry-run` 看。
- **恢复后某个 pane 开的是选择界面而不是原对话**：要么它和别的 pane 共用 session 被去重降级了（save 时有提示），要么它的 transcript 已经不在 `~/.claude/projects/` 里了。
- **`restore` 发命令太早**：脚本会等 shell 出提示符（最多 15 秒），超时会在日志里写 `no prompt detected …, sending anyway`。
- 日志：`~/.local/share/iterm-snap/restore.log`，`FAIL` 开头的行才是真失败。

## 存在哪

```
~/.local/share/iterm-snap/
  iterm_snap.py          # 主程序（install.sh 从插件复制过来）
  venv/                  # 独立 venv，装了 iterm2
  snapshots/latest.json  # 最近一次
  snapshots/<时间戳>.json # 历史，不自动清理
  restore.log
```
