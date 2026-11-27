#!/bin/sh
# 建 venv、装 iterm2、把 iterm-snap 放进 ~/.local/bin
set -e
SRC="$(cd "$(dirname "$0")" && pwd)"
DST="$HOME/.local/share/iterm-snap"
BIN="$HOME/.local/bin"

mkdir -p "$DST" "$BIN"
cp "$SRC/iterm_snap.py" "$DST/iterm_snap.py"

if [ ! -x "$DST/venv/bin/python" ]; then
  python3 -m venv "$DST/venv"
fi
"$DST/venv/bin/python" -m pip install --quiet --upgrade pip
"$DST/venv/bin/python" -m pip install --quiet 'iterm2>=2.7'

cat > "$BIN/iterm-snap" <<'WRAP'
#!/bin/sh
exec "$HOME/.local/share/iterm-snap/venv/bin/python" "$HOME/.local/share/iterm-snap/iterm_snap.py" "$@"
WRAP
chmod +x "$BIN/iterm-snap"

echo "installed -> $BIN/iterm-snap"
echo "还要在 iTerm2 里打开 Settings → General → Magic → Enable Python API，否则连不上。"
