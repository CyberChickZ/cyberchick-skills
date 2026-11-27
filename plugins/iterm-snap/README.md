# iterm-snap

保存并恢复整套 iTerm2 窗口 / 标签 / 分屏布局，连同每个 pane 的 cwd、标签颜色，以及正在跑的 Claude Code 会话（自动 `--resume` 回原对话，重复的降级成 `claude agents` 选择界面）。

```bash
bash scripts/install.sh      # 建 venv、装 iterm2、装进 ~/.local/bin
iterm-snap save
iterm-snap dry-run
iterm-snap restore
```

需要先在 iTerm2 里打开 Settings → General → Magic → **Enable Python API**。

详见 `skills/iterm-snap/SKILL.md`。
