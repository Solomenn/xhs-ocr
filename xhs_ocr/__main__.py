"""运行方式：uv run python -m xhs_ocr

不加参数：启动菜单栏图标（只能在 Mac 上）。
加 --server-only：只启动网页服务（服务器上用这个），浏览器打开 http://地址:端口 使用。
    地址和端口：环境变量 XHS_OCR_HOST（默认 127.0.0.1）、XHS_OCR_PORT（默认 5577）
    知乎用 Playwright 的 Chromium 读取（xhs_ocr/zhihu_browser.py），回答要先在 /zhihu/login 扫码登录一次
加 --selftest 小红书链接 知乎专栏文章链接 输出文件夹：GitHub Actions 里自动测试用，见 xhs_ocr/menubar.py 里的 SelfTest。
"""

import os
import sys
import time

import uvicorn


def main():
    if "--server-only" in sys.argv:
        from . import server
        from .zhihu_browser import ZhihuBrowser

        # 服务器的时钟多半是世界时：收藏时间按北京时间写，和 Mac 上收藏的放在一起排序才对
        os.environ.setdefault("TZ", "Asia/Shanghai")
        time.tzset()
        browser = ZhihuBrowser()
        server.ZHIHU_BROWSER = browser
        server.ZHIHU_FETCHER = browser.fetch
        uvicorn.run(
            server.app,
            host=os.environ.get("XHS_OCR_HOST", "127.0.0.1"),
            port=int(os.environ.get("XHS_OCR_PORT", "5577")),
            log_level="warning",
        )
    else:
        from .menubar import main as menubar_main

        menubar_main()


if __name__ == "__main__":
    main()
