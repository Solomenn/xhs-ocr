#!/bin/bash
# 在 Linux 服务器（Ubuntu / Debian）上安装并启动 xhs-ocr 的网页服务，开机自动运行。
# 用法：在仓库根目录运行 bash deploy/install-server.sh（中途会用 sudo，要输入服务器的登录密码）
# 再运行一次就是更新：拉最新代码、装依赖、重启服务。
set -e
DIR="$(cd "$(dirname "$0")/.." && pwd)"
cd "$DIR"
ENV_FILE="$HOME/.config/xhs-ocr/env"

echo "== 1. 拉最新代码 =="
git pull --ff-only
git submodule update --init

echo "== 2. 安装 uv（已经装了就跳过）=="
export PATH="$HOME/.local/bin:$PATH"
command -v uv >/dev/null || curl -LsSf https://astral.sh/uv/install.sh | sh
UV="$(command -v uv)"

echo "== 3. 安装 Python 依赖和读知乎用的 Chromium =="
"$UV" sync
"$UV" run playwright install --with-deps chromium

echo "== 4. 配置文件（已经有了就不动）=="
mkdir -p "$(dirname "$ENV_FILE")"
if [ ! -f "$ENV_FILE" ]; then
  cat > "$ENV_FILE" <<ENV_END
# 用 nano 打开这个文件，在等号后面填你的 DeepSeek API key，保存后运行：sudo systemctl restart xhs-ocr
DEEPSEEK_API_KEY=
# 收藏存在这个文件夹里
XHS_OCR_LIBRARY=$HOME/xhs-ocr-library
ENV_END
  chmod 600 "$ENV_FILE"
fi

echo "== 5. 开机自动运行（systemd 服务 xhs-ocr）=="
sudo tee /etc/systemd/system/xhs-ocr.service >/dev/null <<UNIT_END
[Unit]
Description=xhs-ocr 小红书 / 知乎图文提取
After=network-online.target
Wants=network-online.target

[Service]
User=$USER
WorkingDirectory=$DIR
EnvironmentFile=$ENV_FILE
ExecStart=$UV run --project $DIR python -m xhs_ocr --server-only
Restart=on-failure
RestartSec=5

[Install]
WantedBy=multi-user.target
UNIT_END
sudo systemctl daemon-reload
sudo systemctl enable xhs-ocr
sudo systemctl restart xhs-ocr
sleep 5
if curl -s -o /dev/null http://127.0.0.1:5577/; then
  echo "服务已经在运行：http://127.0.0.1:5577 （只有这台服务器自己能打开，iPhone 用下面的 Tailscale 地址）"
else
  echo "服务没起来，看日志：journalctl -u xhs-ocr -n 50"
  exit 1
fi

if grep -q '^DEEPSEEK_API_KEY=$' "$ENV_FILE"; then
  echo
  echo "还没填 DeepSeek API key：运行 nano $ENV_FILE 填上，再运行 sudo systemctl restart xhs-ocr"
fi
