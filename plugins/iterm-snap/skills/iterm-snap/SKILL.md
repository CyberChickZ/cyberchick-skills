---
name: iterm-snap
description: 保存/恢复整套 iTerm2 窗口、标签、分屏布局，连同每个 pane 的工作目录、标签颜色，以及在原目录重开 claude agents 选择界面。用户说"存一下终端 / 恢复终端 / 重启前存一下 / iterm-snap / 把窗口恢复回来"时用。
---

# iterm-snap

把当前 iTerm2 的**窗口 → 标签 → 分屏**结构整个存成 JSON，之后一条命令重建：每个 pane 回到原来的 cwd，标签颜色和标题照旧，原本在跑 Claude Code 的 pane 重新打开 `claude agents` 选择界面（在原目录下），你自己挑要接回哪个会话。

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

对每个 pane：拿到 tty → `ps -t` 找 argv[0] 是 `claude` 的前台进程（`bg-pty-host` / `bg-spare` / `daemon` 这类辅助进程跳过）。找到就记一笔，并从 `~/.claude/sessions/<pid>.json` 取该会话的 cwd（取不到就用 pane 自己的 cwd）。

恢复时统一发：

```
cd <cwd> && claude agents [--dangerously-skip-permissions]
```

权限相关的 flag（`--dangerously-skip-permissions` / `--allow-dangerously-skip-permissions` / `--permission-mode …`）按原样保留，其余 flag 一概不带。然后在 agents 选择界面里自己挑会话。

**为什么不自动 `--resume` 回原会话**：`claude --resume <id>` 恢复后**沿用同一个 sessionId**，不生成新的。所以一旦两个 pane 在同一会话上 resume 过，下次 save 就把它们都记成同一个 id，restore 时多个 pane 并发 resume 同一个会话会失败 —— 而且这个重复会自我复制，越滚越多。早期版本就是这么坏的：日志显示 `done: 15 panes` 没有一条 FAIL，但实际上 12 个 pane 静默降级成只 `cd`，剩下 3 个在抢同一个 session。记到 pane 粒度 + 人工选会话，这两个问题都不存在。

## 排查

- **`save` 卡住 / 连不上**：Python API 没开，见前置第 1 条。
- **某个 pane 恢复后只 cd 了，没起 claude**：存快照时那个 tty 上没有 argv[0] 为 `claude` 的前台进程。先 `dry-run` 看。常见原因是该 pane 的 claude 是通过包装脚本或别名起的（`ps` 里看到的不是 `claude`）。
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
