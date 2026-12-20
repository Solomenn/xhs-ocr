#!/bin/bash
# 双击这个文件启动：终端窗口里启动本机服务，浏览器自动打开页面。
# 关掉这个终端窗口，服务就停了。
cd "$(dirname "$0")"

# 第一次运行时安装 uv（用来装 Python 和这个工具需要的包，只装在这个文件夹的 .venv 里）
export PATH="$HOME/.local/bin:$PATH"
if ! command -v uv >/dev/null 2>&1; then
  echo "第一次运行：正在安装 uv…"
  curl -LsSf https://astral.sh/uv/install.sh | sh
fi

# 克隆时忘了加 --recursive 的话，这里把 vendor/XHS-Downloader 补下载下来
git submodule update --init

echo "正在启动（第一次要装依赖，大约一两分钟）…"
uv run python -m xhs_ocr
