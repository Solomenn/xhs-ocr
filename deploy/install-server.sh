#!/bin/bash
# 在 Linux 服务器（Ubuntu / Debian）上安装并启动 xhs-ocr 的网页服务，开机自动运行，并用你的域名提供 https 访问。
# 用法：在仓库根目录运行 bash deploy/install-server.sh 你的域名
#       例如 bash deploy/install-server.sh xhs.example.com （中途会用 sudo，要输入服务器的登录密码）
# 运行前先在域名服务商那里加一条 A 记录，把这个域名指向这台服务器的 IP。
# 再运行一次就是更新：拉最新代码、装依赖、重启服务。
set -e
DOMAIN="$1"
if [ -z "$DOMAIN" ]; then
  echo "用法：bash deploy/install-server.sh 你的域名（例如 xhs.example.com）"
  exit 1
fi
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
# 改完这个文件后运行：sudo systemctl restart xhs-ocr
# 在等号后面填你的 DeepSeek API key
DEEPSEEK_API_KEY=
# 打开网页时要输的密码（安装时随机生成的，可以改成你自己想要的）
XHS_OCR_PASSWORD=$(head -c 12 /dev/urandom | base64 | tr -dc 'A-Za-z0-9' | head -c 12)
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
  echo "服务已经在运行：http://127.0.0.1:5577"
else
  echo "服务没起来，看日志：journalctl -u xhs-ocr -n 50"
  exit 1
fi

echo "== 6. 用 Caddy 把 https://$DOMAIN 接到服务上（证书 Caddy 自动申请）=="
# 80 和 443 端口已经被别的程序（例如 nginx）占着 → 不装 Caddy，停下来让你决定
if ! command -v caddy >/dev/null && sudo ss -ltnp | grep -qE ':(80|443) '; then
  echo "80 或 443 端口已经被别的程序占着（下面是占着端口的程序），没有装 Caddy："
  sudo ss -ltnp | grep -E ':(80|443) '
  echo "把这段输出原样发给我（不要自己改配置）。"
  exit 1
fi
if ! command -v caddy >/dev/null; then
  sudo apt-get install -y debian-keyring debian-archive-keyring apt-transport-https curl gpg
  curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/gpg.key' | sudo gpg --dearmor -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg --yes
  curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt' | sudo tee /etc/apt/sources.list.d/caddy-stable.list >/dev/null
  sudo apt-get update
  sudo apt-get install -y caddy
  # 刚装好的 Caddy 自带一个示例站点（:80 上的欢迎页），换成只加载 xhs-ocr 的配置
  echo 'import /etc/caddy/xhs-ocr.caddy' | sudo tee /etc/caddy/Caddyfile >/dev/null
fi
# 只写 xhs-ocr 自己的一段配置，放在 /etc/caddy/xhs-ocr.caddy，不改别的站点
sudo tee /etc/caddy/xhs-ocr.caddy >/dev/null <<CADDY_END
$DOMAIN {
	reverse_proxy 127.0.0.1:5577
}
CADDY_END
grep -q 'import /etc/caddy/xhs-ocr.caddy' /etc/caddy/Caddyfile 2>/dev/null || echo 'import /etc/caddy/xhs-ocr.caddy' | sudo tee -a /etc/caddy/Caddyfile >/dev/null
sudo caddy validate --config /etc/caddy/Caddyfile
sudo systemctl enable caddy
sudo systemctl reload caddy || sudo systemctl restart caddy
sleep 10
if curl -s -o /dev/null -w '%{http_code}' "https://$DOMAIN/login" | grep -q 200; then
  echo "好了：iPhone 上用 Safari 打开 https://$DOMAIN"
else
  echo "https://$DOMAIN 还打不开。检查域名的 A 记录是不是指向这台服务器，以及服务器防火墙有没有放行 80 和 443 端口。"
  echo "Caddy 的日志：journalctl -u caddy -n 50"
fi
echo "网页的密码：运行 grep PASSWORD $ENV_FILE 自己看（不要把密码发给别人）"

if grep -q '^DEEPSEEK_API_KEY=$' "$ENV_FILE"; then
  echo
  echo "还没填 DeepSeek API key：运行 nano $ENV_FILE 填上，再运行 sudo systemctl restart xhs-ocr"
fi
