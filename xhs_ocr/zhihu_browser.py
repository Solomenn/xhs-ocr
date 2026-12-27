"""服务器上读知乎：用 Playwright 开一个看不见的 Chromium 浏览器，做 Mac 上 xhs_ocr/menubar.py 里 ZhihuReader 做的事。

只用 python -m xhs_ocr --server-only 启动时才用到（Mac 菜单栏不用它）。
浏览器的数据（包括知乎的登录状态）存在 PROFILE 文件夹里，重启服务后还在，所以知乎只要登录一次。

ZhihuBrowser 给 xhs_ocr/server.py 用的四个方法：
  fetch(链接)      打开链接，每秒在页面里执行一次 xhs_ocr/zhihu_extract.js，
                   返回它给出的 {"state": "ok", ...} 或 {"state": "login"}；40 秒还没有结果返回 {"state": "error", ...}。
                   一次只读一个链接，后来的排队。
  read_comments(链接, on_update)
                   打开链接，每 0.5 秒执行一次 xhs_ocr/zhihu_comments.js；每读到一批评论就调用 on_update(这批)，返回读完的结果。
                   不和 fetch 排队，所以读评论时可以同时读下一个帖子；最多同时读两个帖子的评论。
  login_png()      打开知乎登录页（已经开着就不重新打开），返回这一页的截图，截图里有扫码登录的二维码
  logged_in()      浏览器里有知乎的登录 cookie（名字叫 z_c0）→ True，没有 → False
"""

import asyncio
import json
import os
import time
from pathlib import Path

PROFILE = Path(os.environ.get("XHS_OCR_ZHIHU_PROFILE", Path.home() / ".local" / "share" / "xhs-ocr" / "zhihu-profile"))
EXTRACT = (Path(__file__).resolve().parent / "zhihu_extract.js").read_text()
COMMENTS = (Path(__file__).resolve().parent / "zhihu_comments.js").read_text()
TIMEOUT = 40  # 秒：页面这么久还没出现正文，就算失败


class ZhihuBrowser:
    def __init__(self):
        self.context = None  # 第一次用到时才启动浏览器
        self.login_page = None
        self.lock = asyncio.Lock()
        self.comment_slots = asyncio.Semaphore(2)

    async def start(self):
        if self.context is not None:
            return
        from playwright.async_api import async_playwright

        PROFILE.mkdir(parents=True, exist_ok=True)
        self.playwright = await async_playwright().start()
        self.context = await self.playwright.chromium.launch_persistent_context(
            str(PROFILE),
            headless=True,
            locale="zh-CN",
            viewport={"width": 1100, "height": 760},
        )

    async def fetch(self, url: str) -> dict:
        async with self.lock:
            await self.start()
            page = await self.context.new_page()
            try:
                await page.goto(url, wait_until="domcontentloaded", timeout=TIMEOUT * 1000)
                for _ in range(TIMEOUT):
                    try:
                        data = json.loads(await page.evaluate(EXTRACT))
                    except Exception:
                        # 知乎的反爬检查会让页面自己刷新一次，刷新的那一刻执行脚本会出错，等一秒再试
                        data = {"state": "loading"}
                    if data["state"] in ("ok", "login"):
                        return data
                    await asyncio.sleep(1)
                return {"state": "error", "message": f"知乎页面 {TIMEOUT} 秒都没加载出正文。"}
            except Exception as error:
                return {"state": "error", "message": f"打开知乎页面出错：{error}"}
            finally:
                await page.close()

    async def read_comments(self, url: str, on_update) -> dict:
        async with self.comment_slots:
            await self.start()
            page = await self.context.new_page()
            try:
                await page.goto(url, wait_until="domcontentloaded", timeout=TIMEOUT * 1000)
                deadline = time.time() + TIMEOUT
                while True:
                    try:
                        data = json.loads(await page.evaluate(COMMENTS))
                    except Exception:
                        data = {"state": "loading"}  # 页面正在自己刷新，等一下再试
                    if data["state"] in ("done", "login"):
                        return data
                    if data["state"] == "reading":
                        deadline = time.time() + TIMEOUT
                        if "comments" in data:
                            on_update(data)
                    elif time.time() > deadline:
                        return {"state": "done", "error": f"知乎页面 {TIMEOUT} 秒都没打开"}
                    await asyncio.sleep(0.5)
            finally:
                await page.close()

    async def login_png(self) -> bytes:
        await self.start()
        if self.login_page is None or self.login_page.is_closed():
            self.login_page = await self.context.new_page()
            await self.login_page.goto("https://www.zhihu.com/signin?next=%2F", wait_until="domcontentloaded")
            await asyncio.sleep(3)  # 等二维码画出来
        return await self.login_page.screenshot()

    async def logged_in(self) -> bool:
        await self.start()
        cookies = await self.context.cookies("https://www.zhihu.com")
        done = any(c["name"] == "z_c0" for c in cookies)
        # 登录成功后关掉登录页，下次要登录时重新打开（二维码会过期）
        if done and self.login_page is not None and not self.login_page.is_closed():
            await self.login_page.close()
            self.login_page = None
        return done
