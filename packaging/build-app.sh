#!/bin/bash
# 在 Mac 上把这个工具打包成 dist/图文提取.app（GitHub Actions 的 .github/workflows/build-mac-app.yml 调用它）
# 先要 uv sync 装好依赖；PyInstaller 只在打包时临时装，不写进 pyproject.toml
set -e
cd "$(dirname "$0")/.."

uv run --with pyinstaller pyinstaller --noconfirm --clean --windowed \
  --name 图文提取 \
  --icon xhs_ocr/static/icon.png \
  --osx-bundle-identifier com.solomenn.xhs-ocr \
  --paths . \
  --paths vendor/XHS-Downloader \
  --collect-submodules xhs_ocr \
  --hidden-import source \
  --collect-submodules uvicorn \
  --collect-all curl_cffi \
  --collect-all ocrmac \
  --add-data xhs_ocr/static:xhs_ocr/static \
  --add-data xhs_ocr/zhihu_extract.js:xhs_ocr \
  --add-data xhs_ocr/zhihu_comments.js:xhs_ocr \
  --add-data xhs_ocr/xhs_comments.js:xhs_ocr \
  --add-data vendor/XHS-Downloader/locale:xhs_downloader_locale \
  packaging/app_entry.py

APP="dist/图文提取.app"
# 只在菜单栏显示图标，不在程序坞里显示
plutil -insert LSUIElement -bool true "$APP/Contents/Info.plist"
# 改了 Info.plist 以后重新签名（没有开发者证书，用 - 表示本机临时签名）
codesign --force --deep --sign - "$APP"
# 打成 zip，保留 .app 里的符号链接和签名
ditto -c -k --keepParent "$APP" "dist/图文提取.zip"
