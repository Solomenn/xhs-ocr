#!/bin/bash
# 双击这个文件安装并启动：菜单栏出现图标后，这个终端窗口就可以关掉。
# 以后每次登录 Mac 时图标会自动出现，不用再双击。
DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$DIR"

# 第一次运行时安装 uv（用来装 Python 和这个工具需要的包，只装在这个文件夹的 .venv 里）
export PATH="$HOME/.local/bin:$PATH"
if ! command -v uv >/dev/null 2>&1; then
  echo "第一次运行：正在安装 uv…"
  curl -LsSf https://astral.sh/uv/install.sh | sh
fi
UV="$(command -v uv)"

# 克隆时忘了加 --recursive 的话，这里把 vendor/XHS-Downloader 补下载下来
git submodule update --init

echo "正在安装依赖（第一次大约一两分钟）…"
"$UV" sync || exit 1

# 写一个登录项（LaunchAgent）：登录 Mac 时自动在后台运行 uv run python -m xhs_ocr
PLIST="$HOME/Library/LaunchAgents/com.solomenn.xhs-ocr.plist"
mkdir -p "$HOME/Library/LaunchAgents" "$HOME/Library/Logs"
cat > "$PLIST" <<PLIST_END
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>com.solomenn.xhs-ocr</string>
  <key>ProgramArguments</key>
  <array>
    <string>$UV</string><string>run</string><string>--project</string><string>$DIR</string>
    <string>python</string><string>-m</string><string>xhs_ocr</string>
  </array>
  <key>WorkingDirectory</key><string>$DIR</string>
  <key>RunAtLoad</key><true/>
  <key>StandardOutPath</key><string>$HOME/Library/Logs/xhs-ocr.log</string>
  <key>StandardErrorPath</key><string>$HOME/Library/Logs/xhs-ocr.log</string>
</dict>
</plist>
PLIST_END

# 已经在运行的旧版本先停掉，再启动
launchctl bootout "gui/$(id -u)" "$PLIST" 2>/dev/null
launchctl bootstrap "gui/$(id -u)" "$PLIST"

echo "好了：菜单栏里出现了图标，可以关掉这个窗口。"
