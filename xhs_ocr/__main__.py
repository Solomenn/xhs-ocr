"""运行方式：uv run python -m xhs_ocr

不加参数：启动菜单栏图标（只能在 Mac 上）。
加 --server-only：只启动本机网页服务，用浏览器打开 http://127.0.0.1:5577 使用（调试用）。
加 --selftest 小红书链接 知乎专栏文章链接 输出文件夹：GitHub Actions 里自动测试用，见 xhs_ocr/menubar.py 里的 SelfTest。
"""

import sys

import uvicorn


def main():
    if "--server-only" in sys.argv:
        uvicorn.run("xhs_ocr.server:app", host="127.0.0.1", port=5577, log_level="warning")
    else:
        from .menubar import main as menubar_main

        menubar_main()


if __name__ == "__main__":
    main()
