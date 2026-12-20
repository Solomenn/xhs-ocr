"""启动本机网页服务，然后用默认浏览器打开页面。

运行方式：uv run python -m xhs_ocr
加 --no-browser 时只启动服务、不打开浏览器（GitHub Actions 里测试用）。
"""

import socket
import sys
import threading
import webbrowser

import uvicorn

HOST = "127.0.0.1"
PORT = 5577


def already_running() -> bool:
    with socket.socket() as s:
        return s.connect_ex((HOST, PORT)) == 0


def main():
    # 服务已经在运行（例如又双击了一次启动.command）→ 只打开页面，不再启动第二个
    if already_running():
        webbrowser.open(f"http://{HOST}:{PORT}")
        return
    if "--no-browser" not in sys.argv:
        # 服务启动要一两秒，等一下再打开页面
        threading.Timer(2.0, webbrowser.open, [f"http://{HOST}:{PORT}"]).start()
    uvicorn.run("xhs_ocr.server:app", host=HOST, port=PORT, log_level="warning")


if __name__ == "__main__":
    main()
