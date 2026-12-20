#!/bin/bash
# 双击这个文件：停掉菜单栏图标，并删掉登录时自动启动的设置。
PLIST="$HOME/Library/LaunchAgents/com.solomenn.xhs-ocr.plist"
launchctl bootout "gui/$(id -u)" "$PLIST" 2>/dev/null
rm -f "$PLIST"
echo "已停止，登录时也不会再自动启动。"
