"""网页服务：提取页面（static/index.html，Mac 上显示在菜单栏小窗口里）和主界面（static/library.html）通过下面这些地址拿数据。
Mac 上由菜单栏程序启动；服务器上用 python -m xhs_ocr --server-only 启动，iPhone 用 Safari 打开。

读取帖子
POST   /api/note           页面传来用户贴进的链接（或整段分享文字）
                           小红书链接 → 调用 XHS-Downloader 读取这条笔记
                           知乎链接   → 调用 ZHIHU_FETCHER（Mac 上用 macOS 的网页引擎、服务器上用 Chromium 打开链接读取）
                           → 图片在后台下载，存进内存里的 IMAGES，不等下载完
                           → 返回帖子 ID、标题、正文、作者、每张图片的地址、是否已收藏
GET    /img/{id}/{i}       返回第 i 张图片的字节，给页面显示；还没下载完就等它下载完
GET    /api/ocr/{id}/{i}   识别第 i 张图片上的文字，识别完返回这段文字
GET    /api/progress/{id}  每张图片下载完没有、识别出的文字，马上返回；页面隔一会儿问一次

收藏（存在 LIBRARY/帖子 ID/ 里：note.json 加上每张图片的文件；LIBRARY 在哪见下面的 LIBRARY）
POST   /api/library/{id}   收藏这条帖子，马上返回；图片和图上的文字在后台补进收藏
DELETE /api/library/{id}   取消收藏，删掉这个文件夹
GET    /api/library        返回所有收藏，按左边列表里的顺序（手动拖动排过的按手动顺序，其余最新收藏的在前）
POST   /api/library-order  存手动排的顺序
GET    /lib/{id}/{文件名}  返回收藏里的一张图片

文件夹（收藏归类用，存在 LIBRARY/folders.json，见下面的 FOLDERS_FILE）
GET    /api/folders          所有文件夹的名字
POST   /api/folders          新建文件夹，可以顺便把几条帖子移进去
POST   /api/folders/rename   改文件夹名
DELETE /api/folders/{名字}   删掉文件夹，里面的帖子回到"未分类"
POST   /api/folders/move     把几条帖子移进一个文件夹（或移回"未分类"）

设置（存在 LIBRARY/settings.json，见下面的 SETTINGS_FILE）
GET    /api/settings         读设置
POST   /api/settings         改设置

密码（只在设置了环境变量 XHS_OCR_PASSWORD 时起作用，见下面的 require_login）
GET    /login              输密码的页面
POST   /login              检查密码，对了就发一个保存一年的登录 cookie

服务器上登录知乎（Mac 上没有这几个地址）
POST   /api/zhihu-page     收下 iPhone 读好的一条知乎帖子（见 PHONE_PAGES）
GET    /api/zhihu-ready    iPhone 读好这条知乎帖子没有
GET    /iphone             在 iPhone 上安装"图文提取"脚本的说明
GET    /zhihu/login        扫码登录页面
GET    /zhihu/login.png    知乎登录页的截图，里面有二维码
GET    /zhihu/status       登录了没有

同步（让 Mac 和服务器上的收藏一样，见 xhs_ocr/sync.py）
/api/sync 开头的几个地址

帖子 ID 的样子：小红书 xhs-6971a639000000002103c9f1，知乎回答 zhihu-answer-123，知乎文章 zhihu-article-456
"""

import asyncio
import hashlib
import hmac
import json
import os
import re
import shutil
import sys
import time
import urllib.parse
from concurrent.futures import Future
from contextlib import asynccontextmanager
from pathlib import Path

from curl_cffi.requests import AsyncSession
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "vendor" / "XHS-Downloader"))


def import_xhs_downloader():
    """导入 XHS-Downloader 的主类 XHS（在 vendor/XHS-Downloader/source 里）。
    打包成 .app 运行时（sys.frozen 为真），XHS-Downloader 会把 sys.executable 所在的文件夹当成自己的文件夹：
    在那里建 Volume 文件夹存设置、从那里的 locale 文件夹读中文翻译。
    .app 里面不能写文件（从"下载"文件夹直接打开时整个 .app 是只读的），所以：
      不是打包运行 → 照常导入
      是打包运行   → 把打包进来的 locale 复制到 ~/Library/Application Support/xhs-ocr/xhs-downloader/locale，
                     导入时让 sys.executable 暂时指向这个文件夹里的一个文件名，导入完再改回来
    例子：打包运行时，XHS-Downloader 的设置存在 ~/Library/Application Support/xhs-ocr/xhs-downloader/Volume
    """
    if not getattr(sys, "frozen", False):
        from source import XHS

        return XHS

    folder = Path.home() / "Library" / "Application Support" / "xhs-ocr" / "xhs-downloader"
    folder.mkdir(parents=True, exist_ok=True)
    shutil.copytree(Path(sys._MEIPASS) / "xhs_downloader_locale", folder / "locale", dirs_exist_ok=True)
    real_executable = sys.executable
    sys.executable = str(folder / "app")
    try:
        from source import XHS
    finally:
        sys.executable = real_executable
    return XHS


XHS = import_xhs_downloader()

from .ocr import read_post_texts, read_text  # noqa: E402

STATIC = Path(__file__).resolve().parent / "static"
# 收藏文件夹：设置了环境变量 XHS_OCR_LIBRARY（服务器上）→ 用它；没设置（Mac 上）→ 用 ~/Library/Application Support/xhs-ocr/library
LIBRARY = Path(os.environ.get("XHS_OCR_LIBRARY") or Path.home() / "Library" / "Application Support" / "xhs-ocr" / "library")

XHS_LINK = re.compile(r"xhslink\.com|xiaohongshu\.com|rednote\.com")
ZHIHU_LINK = re.compile(r"zhihu\.com")

# 最近读取的帖子，程序关掉就清空，只存最近 KEEP_NOTES 条：
#   NOTES[帖子 ID]  = /api/note 返回的内容（标题、正文、作者……），收藏时写进 note.json
#   IMAGES[帖子 ID] = [(第 0 张图片的字节, 它的类型), (第 1 张……), ...]，还没下载完的那张是 None
#   DOWNLOADS[帖子 ID] = [下载第 0 张图片的任务, 下载第 1 张的任务, ...]
#   TEXTS[帖子 ID]  = {第几张: 识别出的文字}，识别过的不再识别第二次
NOTES: dict[str, dict] = {}
IMAGES: dict[str, list[tuple[bytes, str] | None]] = {}
DOWNLOADS: dict[str, list[asyncio.Task]] = {}
TEXTS: dict[str, dict[int, str]] = {}
KEEP_NOTES = 20

# 每识别一张图片记一次用的是哪种识别，GitHub Actions 自动测试时检查
ENGINES_USED: list[str] = []

# 读知乎用的函数，启动时设置：
#   Mac 菜单栏（xhs_ocr/menubar.py）→ ZhihuReader.submit，返回 concurrent.futures.Future
#   服务器（python -m xhs_ocr --server-only）→ ZhihuBrowser.fetch（xhs_ocr/zhihu_browser.py），返回协程
# 传入知乎链接，结果是
#   {"state": "ok", "title": ..., "author": ..., "text": ..., "images": [图片地址, ...]}
#   {"state": "login"}  这条内容要登录知乎才能看
#   {"state": "login", "blocked": True}  知乎拒绝了这次访问：服务器上改由 iPhone 自己读（见 PHONE_PAGES），Mac 上要登录后再试
#   {"state": "error", "message": ...}
ZHIHU_FETCHER = None
# 服务器上的知乎浏览器（ZhihuBrowser），给 /zhihu/login 扫码登录用；Mac 菜单栏里是 None（在菜单栏的登录窗口里登录）
ZHIHU_BROWSER = None

xhs: XHS | None = None

# 用哪种浏览器的身份打开小红书页面，按顺序试（名字是 curl_cffi 里的）：
#   safari260_ios → iPhone 上的 Safari
#   chrome146     → 电脑上的 Chrome
# 为什么先用 iPhone：从国外的网络（包括开着代理）打开小红书链接，小红书会转到海外版 rednote.com；
# 有些笔记用电脑浏览器打开，rednote.com 会跳回首页，不给内容；用 iPhone 的 Safari 打开同一个链接能看到
# 例子：https://xhslink.com/o/Ab6jVYsCN1m 用 chrome146 打开 → 跳到 https://www.rednote.com/?undertake_note_error=unavailable
#       用 safari260_ios 打开 → 得到这条笔记的正文和 12 张图片
XHS_BROWSERS = ("safari260_ios", "chrome146")
XHS_CLIENTS: list["XhsClient"] = []  # XHS_BROWSERS 里每种身份一个，程序启动时在 lifespan 里创建


class XhsClient(AsyncSession):
    """打开小红书笔记页面时，同时向 www.xiaohongshu.com 和 www.rednote.com（海外版）要同一条笔记，谁先给出笔记就用谁。
    从国外的网络打开时，www.xiaohongshu.com 只会让你转到 www.rednote.com，先问它、再转过去要多等 0.5 到 0.9 秒。
      打开的是 www.xiaohongshu.com 的网页 → 两个网站同时问：
        先回来的网页里有笔记 → 用它，不再等另一个
        先回来的网页里没有笔记，或者出错 → 等另一个；另一个也没有 → 返回 www.xiaohongshu.com 的结果（出错就报错）
      打开的是别的地址（例如 xhslink.com 短链接） → 照常只问这一个
    """

    async def get(self, url, **kwargs):
        if "://www.xiaohongshu.com/" not in url:
            return await super().get(url, **kwargs)
        first = asyncio.create_task(super().get(url, **kwargs))
        other = asyncio.create_task(super().get(url.replace("://www.xiaohongshu.com/", "://www.rednote.com/", 1), **kwargs))
        try:
            for done in asyncio.as_completed([first, other]):
                try:
                    response = await done
                    if response.ok and xhs.convert.run(response.text):
                        return response
                except Exception:
                    continue
            return await first
        finally:
            first.cancel()
            other.cancel()


XHS_LOCK = asyncio.Lock()  # 一次只读一条小红书笔记：读的时候要换身份，两条同时读会互相换掉


@asynccontextmanager
async def lifespan(_app: FastAPI):
    global xhs
    async with XHS(
        image_format="JPEG",  # 尺寸和 PNG 一样，文件小得多：一条 7 张图的笔记，PNG 共 28 MB，JPEG 共 5 MB
        avg_delay=0.1,  # XHS-Downloader 每次请求后等的平均秒数，默认 6 秒，这里只读一条笔记，用不着等那么久
        max_retry=1,  # 一次请求失败后再试几次，默认 5 次；读不到时换另一种身份还会再试（见 read_xhs）
        download_record=False,  # 不记录"下载过哪些笔记"，同一条笔记可以反复读
        record_data=False,
        language="zh_CN",
    ) as instance:
        xhs = instance
        original_client = xhs.html.client
        XHS_CLIENTS[:] = [
            XhsClient(impersonate=name, timeout=20, verify=False, allow_redirects=True) for name in XHS_BROWSERS
        ]
        syncing = asyncio.create_task(sync.run())
        try:
            yield
        finally:
            syncing.cancel()
            xhs.html.client = original_client  # 换回 XHS-Downloader 自己创建的那个，由它自己关掉
            for client in XHS_CLIENTS:
                await client.close()


app = FastAPI(lifespan=lifespan)


# ---------- 密码 ----------
# 服务器上用域名公开访问时，设置环境变量 XHS_OCR_PASSWORD，所有页面都要先登录：
#   没设置密码（Mac 上） → 不用登录，照常执行
#   设置了密码，请求带着正确的登录 cookie → 照常执行
#   设置了密码，没有登录 cookie：
#     打开的是网页 → 跳到 /login?next=原来的地址，输对密码后跳回原来的地址
#     调用的是 /api/、/img/、/lib/、/zhihu/ 这些地址 → 返回 401
# 例子：iPhone 快捷指令打开 /?link=https%3A%2F%2Fxhslink.com%2Fabc → 跳到 /login?next=/?link=... → 输密码 → 回到 /?link=... 开始提取
# 登录 cookie 保存一年，iPhone 上输一次密码，之后一年内不用再输。
PASSWORD = os.environ.get("XHS_OCR_PASSWORD", "")
LOGIN_COOKIE = "xhs_ocr_login"
# 不登录也能打开的地址（/api/zhihu-page 和 /api/phone-password 自己检查密码）
OPEN_PATHS = {
    "/login", "/icon.png", "/manifest.json", "/common.css", "/motion.css",
    "/iphone", "/iphone.js", "/iphone-run.js", "/zhihu_extract.js", "/api/zhihu-page", "/api/phone-password",
}  # fmt: skip


def login_token(password: str = PASSWORD) -> str:
    """登录 cookie 的值：用密码算出来的一串字符；改了密码，旧的 cookie 就失效。"""
    return hmac.new(password.encode(), b"xhs-ocr-login", hashlib.sha256).hexdigest()


@app.middleware("http")
async def require_login(request: Request, call_next):
    if (
        not PASSWORD
        or request.url.path in OPEN_PATHS
        or hmac.compare_digest(request.cookies.get(LOGIN_COOKIE, ""), login_token())
    ):
        return await call_next(request)
    if request.url.path.startswith(("/api/", "/img/", "/lib/", "/zhihu/login.png", "/zhihu/status")):
        return JSONResponse({"detail": "请先登录"}, status_code=401)
    target = request.url.path + (f"?{request.url.query}" if request.url.query else "")
    return RedirectResponse("/login?next=" + urllib.parse.quote(target, safe=""), status_code=303)


# 页面、脚本、样式不缓存：Mac 应用更新后 WebView 还留着旧版本的 common.js，
# 新页面配旧脚本会报错（收藏页空白、图标显示成 undefined）
NO_CACHE = {"Cache-Control": "no-store"}


@app.get("/login")
async def login_page():
    return FileResponse(STATIC / "login.html", headers=NO_CACHE)


@app.post("/login")
async def login(request: Request):
    form = urllib.parse.parse_qs((await request.body()).decode())
    password = form.get("password", [""])[0]
    target = form.get("next", ["/"])[0]
    if not target.startswith("/") or target.startswith("//"):  # 只允许跳回本站的地址
        target = "/"
    if not hmac.compare_digest(password.encode(), PASSWORD.encode()):
        await asyncio.sleep(1)  # 输错密码时等一秒，防止别人连续猜
        return RedirectResponse("/login?error=1&next=" + urllib.parse.quote(target, safe=""), status_code=303)
    response = RedirectResponse(target, status_code=303)
    response.set_cookie(LOGIN_COOKIE, login_token(), max_age=365 * 24 * 3600, httponly=True, samesite="lax")
    return response


class NoteRequest(BaseModel):
    link: str


@app.get("/")
async def index():
    return FileResponse(STATIC / "index.html", headers=NO_CACHE)


@app.get("/library.html")
async def library_page():
    return FileResponse(STATIC / "library.html", headers=NO_CACHE)


@app.get("/common.js")
async def common_js():
    return FileResponse(STATIC / "common.js", media_type="text/javascript", headers=NO_CACHE)


@app.get("/common.css")
async def common_css():
    return FileResponse(STATIC / "common.css", media_type="text/css", headers=NO_CACHE)


@app.get("/motion.css")
async def motion_css():
    return FileResponse(STATIC / "motion.css", media_type="text/css", headers=NO_CACHE)


app.mount("/fonts", StaticFiles(directory=STATIC / "fonts"))


# iPhone "添加到主屏幕" 用的图标和说明
@app.get("/icon.png")
async def icon():
    return FileResponse(STATIC / "icon.png", media_type="image/png", headers=NO_CACHE)


@app.get("/manifest.json")
async def manifest():
    return FileResponse(STATIC / "manifest.json", media_type="application/manifest+json", headers=NO_CACHE)


# 在 iPhone 上安装"图文提取"脚本：/iphone 是安装说明，/iphone.js 是要粘贴进 Scriptable 的几行脚本，/iphone-run.js 是它每次运行时取来执行的脚本，/zhihu_extract.js 由脚本每次运行时来取
@app.get("/iphone")
async def iphone_page():
    return FileResponse(STATIC / "iphone.html", headers=NO_CACHE)


@app.get("/iphone.js")
async def iphone_js():
    return FileResponse(STATIC / "iphone.js", media_type="text/javascript", headers=NO_CACHE)


@app.get("/iphone-run.js")
async def iphone_run_js():
    return FileResponse(STATIC / "iphone-run.js", media_type="text/javascript", headers=NO_CACHE)


@app.get("/zhihu_extract.js")
async def zhihu_extract_js():
    return FileResponse(STATIC.parent / "zhihu_extract.js", media_type="text/javascript", headers=NO_CACHE)


@app.post("/api/note")
async def note(request: NoteRequest):
    if ZHIHU_LINK.search(request.link):
        data = await read_zhihu(request.link)
    elif XHS_LINK.search(request.link):
        data = await read_xhs(request.link)
    else:
        raise HTTPException(400, "这不是小红书或知乎的链接。")

    urls = data.pop("image_urls")
    referer = "https://www.zhihu.com/" if data["source"] == "zhihu" else ""
    note_id = data["id"]
    NOTES.pop(note_id, None)  # 重新读取的帖子算最新的
    NOTES[note_id] = data
    # 图片在后台下载，这里不等：正文先返回给页面，每张图片下载完一张显示一张（见 image）
    IMAGES[note_id] = [None] * len(urls)
    DOWNLOADS[note_id] = [
        asyncio.create_task(download_one(IMAGES[note_id], i, url, referer)) for i, url in enumerate(urls)
    ]
    TEXTS[note_id] = {}
    POST_JOBS.pop(note_id, None)  # 同一个帖子重新读取时，图片也重新识别
    TEXT_TASKS.pop(note_id, None)
    while len(NOTES) > KEEP_NOTES:
        oldest = next(iter(NOTES))
        for cache in (NOTES, IMAGES, DOWNLOADS, TEXTS, POST_JOBS, TEXT_TASKS):
            cache.pop(oldest, None)

    saved = (LIBRARY / note_id / "note.json").exists()
    if saved and data["source"] == "zhihu":
        fill_saved(note_id, data)
    # 设置里开了"读取后自动收藏"（见下面的 read_settings）：
    #   这条还没收藏 → 马上收藏，放进"未分类"
    #   已经收藏过   → 不动，还在原来的文件夹里
    if not saved and read_settings()["auto_save"]:
        await save(note_id)
        saved = True
    return data | {
        "images": [f"/img/{note_id}/{i}" for i in range(len(urls))],
        "saved": saved,
    }


def fill_saved(note_id: str, data: dict) -> None:
    """以前收藏的知乎帖子没有存小标题、加粗和头像：重新读到它时补进收藏里，已经有的不动。
    评论的头像按名字对：收藏里的评论作者，在这次读到的评论里找到同名的 → 用他的头像
    """
    record = saved_record(note_id)
    if record is None:
        return
    before = json.dumps(record)
    if not record.get("styles"):
        record["styles"] = data["styles"]
    record["avatar"] = record.get("avatar") or data["avatar"]
    everyone = lambda comments: [p for c in comments for p in (c, *c["replies"])]
    faces = {c["author"]: c["avatar"] for c in everyone(data["comments"]) if c.get("avatar")}
    for c in everyone(record.get("comments", [])):
        c["avatar"] = c.get("avatar") or faces.get(c["author"], "")
    if json.dumps(record) != before:
        write_record(note_id, record)


@app.post("/api/zhihu-fill/{note_id}")
async def zhihu_fill(note_id: str):
    """以前收藏的一条知乎帖子没有头像 → 重新读一次知乎，补进收藏里（见 fill_saved），返回补好的几项。
    在 Mac 上打开这条收藏时，主界面调用。已经有头像、或者在服务器上（知乎会拒绝服务器） → 不读，返回空的
    """
    record = saved_record(note_id)
    if record is None or record.get("source") != "zhihu" or record.get("avatar") or ZHIHU_BROWSER or not ZHIHU_FETCHER:
        return {}
    fill_saved(note_id, await read_zhihu(record["link"]))
    record = saved_record(note_id) or {}
    return {k: record[k] for k in ("avatar", "styles", "comments") if k in record}


async def read_xhs(link: str) -> dict:
    # 按 XHS_BROWSERS 的顺序用每种身份读一次：
    #   读到了 → 停下，用这次的结果
    #   没读到 → 换下一种身份再读；全都没读到 → 告诉用户读不了
    data = None
    async with XHS_LOCK:
        for client in XHS_CLIENTS:
            xhs.html.client = client
            # 分享文字里是 xhslink.com 短链接 → 先问它指向哪个地址，再读那个地址；
            # 直接交给 XHS-Downloader 的话，它会把整个网页打开两遍。没问到 → 照原样交给它
            if short := xhs.SHORT.search(link):
                try:
                    response = await client.get(short.group(), allow_redirects=False)
                    target = response.headers.get("location") or ""
                    if xhs.SHARE.search(target) or xhs.LINK_XHS.search(target):
                        link = target
                except Exception:
                    pass
            results = await xhs.extract(link, download=False, check_record=False)
            data = next((r for r in results if r.get("作品ID")), None)
            if data is not None:
                break
    if data is None:
        raise HTTPException(
            400,
            "没能读取这条小红书笔记。请确认贴进来的是分享链接，并且这条笔记不用登录也能看到。",
        )
    urls = data.get("下载地址") or []
    if isinstance(urls, str):
        urls = urls.split()
    # 视频笔记的"下载地址"是视频，不是图片；视频笔记只显示文字
    if data.get("作品类型") == "视频":
        urls = []
    # 小红书正文里的话题写成 "#变美小技巧[话题]#"，去掉 "[话题]#"，只留 "#变美小技巧"
    desc = re.sub(r"\[话题\]#", "", data.get("作品描述") or "")
    # "作品标签" 是用空格隔开的话题名；正文里已经带着这些话题时不再单独返回，免得重复
    tags = data.get("作品标签") or ""
    if tags and all(f"#{t}" in desc for t in tags.split()):
        tags = ""
    return {
        "id": f"xhs-{data['作品ID']}",
        "source": "xhs",
        "link": data.get("作品链接") or link,
        "title": data.get("作品标题") or "",
        "desc": desc,
        "tags": tags,
        "author": data.get("作者昵称") or "",
        "type": data.get("作品类型") or "",
        "image_urls": urls,
    }


# iPhone 读好的知乎帖子，只存最近 KEEP_NOTES 条：PHONE_PAGES[帖子 ID] = zhihu_extract.js 在 iPhone 上返回的内容
# 知乎会拒绝服务器，不拒绝 iPhone，所以由 iPhone 上的 Scriptable App 打开知乎页面、读出正文，再交给服务器：
#   1. iPhone 上打开手机端：Scriptable 运行 static/iphone-run.js，它打开的页面和电脑端一样
#   2. 页面里贴了知乎链接，/api/note 返回 zhihu_phone，页面把链接交给 iphone-run.js
#   3. iphone-run.js 在后台打开这个链接，执行 zhihu_extract.js，把读到的内容发到 POST /api/zhihu-page，存进 PHONE_PAGES
#      正文读到了先发一次，评论读完再发一次完整的，所以不用等评论就能看正文
#   4. 页面每秒问一次 /api/zhihu-ready，正文到了就再调用一次 /api/note，read_zhihu 看到 PHONE_PAGES 里有这条，就用它
PHONE_PAGES: dict[str, dict] = {}


class PhonePage(BaseModel):
    title: str = ""
    author: str = ""
    avatar: str = ""
    text: str
    styles: list[dict] = []
    images: list[str] = []
    comments: list[dict] = []
    commentsTotal: int = 0
    commentsError: str = ""
    commentsPending: bool = False  # True = 正文先到了，评论还在读，读完会再发一次完整的


class PhonePageRequest(BaseModel):
    password: str = ""
    link: str
    page: PhonePage


async def check_password(password: str) -> None:
    if PASSWORD and not hmac.compare_digest(password.encode(), PASSWORD.encode()):
        await asyncio.sleep(1)  # 和 /login 一样，防止别人连续猜
        raise HTTPException(401, "密码不对")


class PhonePassword(BaseModel):
    password: str
    link: str = ""


@app.post("/api/phone-password")
async def phone_password(request: PhonePassword):
    """手机端打开页面之前，先问密码对不对：对 → 200，不对 → 401。
    传了 link（知乎链接）→ 返回的 have 是这条有没有完整读过：读过就不用 iPhone 再读一遍
    """
    await check_password(request.password)
    page = phone_page(request.link)
    return {"ok": True, "have": bool(page) and not page["commentsPending"] and not page["commentsError"]}


def phone_page(link: str) -> dict | None:
    """iPhone 交来的这条知乎帖子（PHONE_PAGES）；还没有，或者 link 不是知乎帖子的链接 → None。"""
    try:
        return PHONE_PAGES.get(zhihu_id(link)[0])
    except HTTPException:
        return None


@app.get("/api/zhihu-ready")
async def zhihu_ready(link: str):
    """网页在等 iPhone 读知乎时，每秒问一次：
    body      正文到了没有，到了网页就显示出来
    comments  评论：还没读完 → null；读完了 → {"comments", "comments_total", "comments_error"}
    """
    page = phone_page(link)
    ready = page and not page["commentsPending"]
    return {"body": bool(page), "comments": phone_comments(page) if ready else None}


def phone_comments(page: dict) -> dict:
    return {
        "comments": page["comments"], "comments_total": page["commentsTotal"], "comments_error": page["commentsError"],
    }  # fmt: skip


@app.post("/api/zhihu-page")
async def zhihu_page(request: PhonePageRequest):
    """收下 iPhone 读好的一条知乎帖子。Scriptable 里没有登录 cookie，所以密码直接放在请求里，在这里检查。"""
    await check_password(request.password)
    note_id, _ = zhihu_id(request.link)
    PHONE_PAGES.pop(note_id, None)
    PHONE_PAGES[note_id] = {"state": "ok"} | request.page.model_dump()
    while len(PHONE_PAGES) > KEEP_NOTES:
        PHONE_PAGES.pop(next(iter(PHONE_PAGES)))
    # 评论比正文晚到：这条已经显示或者收藏了 → 把评论补进去
    if not request.page.commentsPending:
        comments = phone_comments(PHONE_PAGES[note_id])
        if note_id in NOTES:
            NOTES[note_id] |= comments | {"comments_pending": False}
        record = saved_record(note_id)
        if record and not record.get("comments") and comments["comments"]:
            write_record(note_id, record | comments)
    return {"id": note_id}


def zhihu_id(link: str) -> tuple[str, str]:
    """从链接（或整段分享文字）里找出帖子 ID 和网址。"""
    url_match = re.search(r"https?://[^\s，。】]+", link)
    url = url_match.group(0) if url_match else link.strip()
    if m := re.search(r"/answer/(\d+)", url):
        note_id = f"zhihu-answer-{m.group(1)}"
    elif m := re.search(r"zhuanlan\.zhihu\.com/p/(\d+)", url):
        note_id = f"zhihu-article-{m.group(1)}"
    else:
        raise HTTPException(400, "只支持知乎的回答和专栏文章链接。")
    return note_id, url


async def read_zhihu(link: str) -> dict:
    note_id, url = zhihu_id(link)
    result = PHONE_PAGES.get(note_id)
    if result is None:
        if ZHIHU_BROWSER:  # 服务器上：不用试，知乎会拒绝，直接让页面交给 iPhone 读
            raise HTTPException(401, {"code": "zhihu_phone", "message": "知乎要用 iPhone 来读。"})
        if ZHIHU_FETCHER is None:
            raise HTTPException(400, "没有设置读知乎用的浏览器，读不了知乎链接。")
        pending = ZHIHU_FETCHER(url)
        result = await (asyncio.wrap_future(pending) if isinstance(pending, Future) else pending)
    if result["state"] == "login":
        message = "知乎限制了这次访问，请先登录。" if result.get("blocked") else "这条知乎内容要登录才能看。"
        raise HTTPException(401, {"code": "zhihu_login", "message": message})
    if result["state"] != "ok":
        raise HTTPException(400, result.get("message") or "没能读取这条知乎内容。")
    return {
        "id": note_id,
        "source": "zhihu",
        "link": url,
        "title": result.get("title") or "",
        "desc": result.get("text") or "",
        "styles": result.get("styles") or [],  # 正文里的小标题和加粗，见 xhs_ocr/zhihu_extract.js 开头的注释
        "tags": "",
        "author": result.get("author") or "",
        "avatar": result.get("avatar") or "",
        "type": "回答" if "answer" in note_id else "文章",
        "image_urls": result.get("images") or [],
        # 评论：每条的样子见 xhs_ocr/zhihu_extract.js 里 loadComments 的注释；评论总数是知乎显示的数（含回复）
        "comments": result.get("comments") or [],
        "comments_total": result.get("commentsTotal") or 0,
        "comments_error": result.get("commentsError") or "",
        "comments_pending": bool(result.get("commentsPending")),
    }


async def download(url: str, referer: str) -> tuple[bytes, str]:
    headers = dict(xhs.manager.blank_headers)
    if referer:
        headers["referer"] = referer
    response = await xhs.manager.download_client.get(url, headers=headers, timeout=30)
    response.raise_for_status()
    return response.content, response.headers.get("content-type", "image/png")


# 同时最多下载 6 张图片：一篇知乎文章有几十张图时，一起下载会让单张图片等太久而超时
DOWNLOAD_SLOTS = asyncio.Semaphore(6)


async def download_one(images: list, index: int, url: str, referer: str) -> tuple[bytes, str]:
    """下载一个帖子的第 index 张图片，放进 images[index]，并返回它。
    最多下载 3 次：
      某次成功 → 用这次的结果
      3 次都失败 → 报错，页面上这张图片的位置写明没下载下来，其余图片照常显示
    例子：一篇知乎文章有 32 张图片 → 每次最多 6 张同时下载；第 20 张第一次超时 → 再下载一次，成功就继续
    """
    async with DOWNLOAD_SLOTS:
        for attempt in range(3):
            try:
                images[index] = await download(url, referer)
                return images[index]
            except Exception:
                if attempt == 2:
                    raise HTTPException(502, f"第 {index + 1} 张图片下载了 3 次都没成功，请过一会儿再读取一次。")
                await asyncio.sleep(1)


def saved_record(note_id: str) -> dict | None:
    """收藏文件夹里这条帖子的 note.json；没收藏，或者 note.json 坏了 → None。"""
    try:
        return json.loads((library_dir(note_id) / "note.json").read_text())
    except (FileNotFoundError, ValueError):
        return None


async def get_image(note_id: str, index: int) -> tuple[bytes, str]:
    """第 index 张图片的字节和类型：
    最近读取的帖子 → 还没下载完就等它下载完，返回内存里的
    不在内存里、但收藏了 → 读收藏文件夹里的图片文件
    都没有 → 告诉用户重新读取
    """
    if 0 <= index < len(DOWNLOADS.get(note_id, [])):
        return await asyncio.shield(DOWNLOADS[note_id][index])
    record = saved_record(note_id)
    if record and 0 <= index < len(record["images"]) and record["images"][index]["file"]:
        path = library_dir(note_id) / record["images"][index]["file"]
        if path.exists():
            content = path.read_bytes()
            return content, image_type(content)
    raise HTTPException(404, "这张图片已经不在内存里了，请重新读取这个帖子")


@app.get("/img/{note_id}/{index}")
async def image(note_id: str, index: int):
    content, media_type = await get_image(note_id, index)
    return Response(content, media_type=media_type)


# 识别文字时，每 OCR_GROUP 张图片一组交给 DeepSeek，几组同时进行：先识别完的一组先显示
# POST_JOBS[帖子 ID] = {第几组: 识别这一组的任务}；同一组只交一次
OCR_GROUP = 3
POST_JOBS: dict[str, dict[int, asyncio.Task]] = {}
OCR_SLOTS = asyncio.Semaphore(4)  # 最多同时交 4 组


async def ocr_text(note_id: str, index: int) -> str:
    """返回这个帖子第 index 张图片上的文字：
    TEXTS 里已经有 → 直接返回
    还没有 → 等"这一组图片一次交给 DeepSeek"的任务（组里第一张图开始识别时启动，同组的其他图等同一个任务）
      任务成功 → 这一组每张图的文字都存进了 TEXTS，返回第 index 张
      任务失败（没有 key、出错、张数对不上） → 这一张单独用 read_text 识别，存进 TEXTS 再返回
    这条帖子已经收藏、收藏里这张图还没有文字 → 顺便写进收藏
    例子：帖子有 12 张图，页面第一次问进度时第 0 到第 11 张同时开始 → 分成 4 组同时识别，第 0、1、2 张等第 0 组
    """
    cached = TEXTS.setdefault(note_id, {})
    if index not in cached:
        jobs = POST_JOBS.setdefault(note_id, {})
        group = index // OCR_GROUP
        if group not in jobs:
            jobs[group] = asyncio.create_task(read_group(note_id, group, cached))
        await asyncio.shield(jobs[group])
        if index not in cached:
            content, _ = await get_image(note_id, index)
            text, engine = await asyncio.to_thread(read_text, content)
            ENGINES_USED.append(engine)
            cached[index] = text
    record = saved_record(note_id)
    if record and index < len(record["images"]) and record["images"][index]["text"] is None:
        record["images"][index]["text"] = cached[index]
        write_record(note_id, record)
    return cached[index]


async def read_group(note_id: str, group: int, cached: dict[int, str]):
    """识别第 group 组图片，文字放进 cached。组里有图片没下载下来时什么都不放，由 ocr_text 一张一张识别。"""
    record = saved_record(note_id)
    count = len(DOWNLOADS[note_id]) if note_id in DOWNLOADS else len(record["images"]) if record else 0
    indexes = range(group * OCR_GROUP, min((group + 1) * OCR_GROUP, count))
    try:
        images = [(await get_image(note_id, i))[0] for i in indexes]
    except HTTPException:
        return
    async with OCR_SLOTS:
        texts = await asyncio.to_thread(read_post_texts, images)
    if texts is not None:
        cached.update(zip(indexes, texts))
        ENGINES_USED.extend(["deepseek-整帖"] * len(texts))


# TEXT_TASKS[帖子 ID] = {第几张: 识别这一张的任务}；页面问进度、收藏都用同一个任务，一张图只识别一次
TEXT_TASKS: dict[str, dict[int, asyncio.Task]] = {}


def text_task(note_id: str, index: int) -> asyncio.Task:
    tasks = TEXT_TASKS.setdefault(note_id, {})
    if index not in tasks:
        tasks[index] = asyncio.create_task(ocr_text(note_id, index))
    return tasks[index]


@app.get("/api/ocr/{note_id}/{index}")
async def ocr(note_id: str, index: int):
    return {"text": await asyncio.shield(text_task(note_id, index))}


@app.get("/api/progress/{note_id}")
async def progress(note_id: str):
    """这条帖子的图片下载和文字识别进行到哪了，马上返回，不等；还没开始识别的图片在这里开始识别。
    返回一个列表，每张图片一项：
      {"image": 图片能不能显示了, "text": 图上的文字, "error": 出错原因}
      text 是 null → 还没识别完；error 不是空的 → 这张图没下载下来，或者没识别成
    页面每隔 0.4 秒问一次（common.js 的 watchProgress）。为什么不让页面直接等 /api/ocr 返回：
    网页同时只能有 6 个没返回的请求，12 张图就占满了，这时点星星、加载图片都要排队等识别完
    """
    record = saved_record(note_id)
    downloads = DOWNLOADS.get(note_id)
    if downloads is None and record is None:
        raise HTTPException(404, "这个帖子已经不在内存里了，请重新读取")
    result = []
    for i in range(len(record["images"]) if downloads is None else len(downloads)):
        ready = downloads is None or (downloads[i].done() and downloads[i].exception() is None)
        text, error = None, ""
        if downloads is None and record["images"][i]["text"] is not None:
            text = record["images"][i]["text"]
        else:
            task = text_task(note_id, i)
            if task.done():
                if task.exception() is None:
                    text = task.result()
                else:
                    error = str(getattr(task.exception(), "detail", "") or "识别失败")
        result.append({"image": ready, "text": text, "error": error})
    return result


# ---------- 服务器上登录知乎 ----------
# /zhihu/login 是一个网页：显示知乎登录页的截图（里面有二维码），每 3 秒换一张新截图，
# 同时问 /zhihu/status 登录了没有；用知乎 App 扫码登录成功后显示"已登录"。


def zhihu_browser():
    if ZHIHU_BROWSER is None:
        raise HTTPException(404, "这里不用扫码页登录知乎：在 Mac 上，右键点菜单栏图标选「登录知乎」。")
    return ZHIHU_BROWSER


@app.get("/zhihu/login")
async def zhihu_login_page():
    zhihu_browser()
    return FileResponse(STATIC / "zhihu-login.html", headers=NO_CACHE)


@app.get("/zhihu/login.png")
async def zhihu_login_png():
    return Response(await zhihu_browser().login_png(), media_type="image/png")


@app.get("/zhihu/status")
async def zhihu_status():
    return {"logged_in": await zhihu_browser().logged_in()}


# ---------- 收藏 ----------

EXTENSIONS = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp", "image/gif": "gif"}


def image_type(content: bytes) -> str:
    """看图片开头几个字节判断它是什么格式（小红书有时把图片的类型写成 application/octet-stream）。"""
    if content.startswith(b"\xff\xd8"):
        return "image/jpeg"
    if content.startswith(b"GIF8"):
        return "image/gif"
    if content[:4] == b"RIFF" and content[8:12] == b"WEBP":
        return "image/webp"
    return "image/png"


def library_dir(note_id: str) -> Path:
    # 帖子 ID 只能是字母、数字和 -，防止 ../ 之类的路径跳出收藏文件夹
    if not re.fullmatch(r"[A-Za-z0-9-]+", note_id):
        raise HTTPException(400, "帖子 ID 不对")
    return LIBRARY / note_id


def write_record(note_id: str, record: dict) -> None:
    (library_dir(note_id) / "note.json").write_text(json.dumps(record, ensure_ascii=False, indent=2))
    sync.wake()


@app.post("/api/library/{note_id}")
async def save(note_id: str):
    """收藏：先把 note.json 写好马上返回，主界面里立刻就有这条帖子；图片和图上的文字在后台补（finish_save）。
    note.json 里 images 的每一项是 {"file": 图片文件名, "text": 图上的文字}，两个都先是 null：
      file 是 null → 图片还没存好，主界面用内存里的图片（/img/ 地址）
      text 是 null → 文字还没识别，主界面显示转圈，打开这条帖子时会请求 /api/progress 接着识别
    """
    if note_id not in NOTES:
        raise HTTPException(404, "这个帖子已经不在内存里了，请重新读取后再收藏")
    library_dir(note_id).mkdir(parents=True, exist_ok=True)
    saved_at = time.strftime("%Y-%m-%d %H:%M")
    images = [{"file": None, "text": TEXTS[note_id].get(i)} for i in range(len(IMAGES[note_id]))]
    marks = (saved_record(note_id) or {}).get("marks", [])  # 已经收藏过的重新收藏一次，高亮留着
    note = {k: v for k, v in NOTES[note_id].items() if k != "comments_pending"}
    write_record(note_id, note | {"saved_at": saved_at, "images": images, "marks": marks})
    task = asyncio.create_task(finish_save(note_id, list(DOWNLOADS[note_id])), name=note_id)
    SAVES.add(task)
    task.add_done_callback(SAVES.discard)
    task.add_done_callback(lambda _task: sync.wake())  # 图片和文字都补好了，这时才同步这条
    return {"saved": True}


# 正在后台补图片和文字的收藏，任务的名字是帖子 ID；存着它们，免得还没做完就被 Python 回收
SAVES: set[asyncio.Task] = set()


async def finish_save(note_id: str, downloads: list[asyncio.Task]):
    """把每张图片存成文件，再识别每张图片上的文字（ocr_text 会写进 note.json）。
    中途取消了收藏 → 停下，不把文件夹写回来；某张图片没下载下来或没识别成 → 跳过这张，继续下一张
    """

    async def keep_file(index: int, download: asyncio.Task):
        content, _ = await asyncio.shield(download)
        record = saved_record(note_id)
        if record:
            name = f"{index}.{EXTENSIONS[image_type(content)]}"
            (library_dir(note_id) / name).write_bytes(content)
            record["images"][index]["file"] = name
            write_record(note_id, record)

    await asyncio.gather(*(keep_file(i, d) for i, d in enumerate(downloads)), return_exceptions=True)
    if saved_record(note_id):
        await asyncio.gather(*(asyncio.shield(text_task(note_id, i)) for i in range(len(downloads))), return_exceptions=True)


@app.delete("/api/library/{note_id}")
async def unsave(note_id: str):
    shutil.rmtree(library_dir(note_id), ignore_errors=True)
    folders = read_folders()
    if folders["of"].pop(note_id, None) is not None:
        write_folders(folders)
    sync.wake()
    return {"saved": False}


@app.get("/api/library")
async def library():
    notes = []
    folder_of = read_folders()["of"]
    for path in LIBRARY.glob("*/note.json") if LIBRARY.exists() else []:
        record = saved_record(path.parent.name)
        if record is None:  # note.json 坏了：跳过这一条，其余收藏照常显示
            continue
        record["texts"] = [i["text"] for i in record["images"]]
        record["images"] = [
            f"/lib/{record['id']}/{i['file']}" if i["file"] else f"/img/{record['id']}/{n}"
            for n, i in enumerate(record["images"])
        ]
        record["folder"] = folder_of.get(record["id"], "")
        notes.append(record)
    # 先按收藏时间排，最新收藏的在前；saved_at 只精确到分钟，同一分钟收藏的几条再按 note.json 写入的时间排
    notes.sort(key=lambda r: (r["saved_at"], (LIBRARY / r["id"] / "note.json").stat().st_mtime), reverse=True)
    # 再按手动排的顺序（ORDER_FILE）排：
    #   在 ORDER_FILE 里的帖子 → 按 ORDER_FILE 里的先后
    #   不在 ORDER_FILE 里的帖子（手动排序以后新收藏的） → 放在最前面，之间仍是最新收藏的在前
    order = read_order()
    position = {note_id: i for i, note_id in enumerate(order)}
    notes.sort(key=lambda r: (r["id"] in position, position.get(r["id"], 0)))
    return notes


class MarksRequest(BaseModel):
    marks: list[dict]


@app.post("/api/marks/{note_id}")
async def save_marks(note_id: str, request: MarksRequest):
    """存一条收藏的高亮，写进 note.json（所以会和图片、文字一起同步）。传入的是这条帖子的全部高亮，每一项：
    {"id": 高亮的编号, "at": 哪一段, "start": 从第几个字, "end": 到第几个字, "text": 划住的字}
    一次划了两段 → 两项，id 相同；"at" 怎么写见 xhs_ocr/static/library.html 的 paint
    """
    record = saved_record(note_id)
    if record is None:
        raise HTTPException(404, "没有收藏这条帖子")
    write_record(note_id, record | {"marks": request.marks})
    return {"saved": True}


# 手动排的顺序：主界面左边列表里拖动帖子以后，页面把整张列表的帖子 ID 按新顺序发过来，存在这个文件里
ORDER_FILE = LIBRARY / "order.json"


def read_order() -> list[str]:
    try:
        return json.loads(ORDER_FILE.read_text())
    except (FileNotFoundError, ValueError):
        return []


class OrderRequest(BaseModel):
    ids: list[str]


@app.post("/api/library-order")
async def save_order(request: OrderRequest):
    """存手动排的顺序。传入 ids：所有收藏的帖子 ID，按左边列表里从上到下的顺序。"""
    LIBRARY.mkdir(parents=True, exist_ok=True)
    ORDER_FILE.write_text(json.dumps(request.ids, ensure_ascii=False))
    sync.wake()
    return {"saved": True}


@app.get("/lib/{note_id}/{name}")
async def library_image(note_id: str, name: str):
    if not re.fullmatch(r"\d+\.[a-z]+", name):
        raise HTTPException(400, "文件名不对")
    path = library_dir(note_id) / name
    if not path.exists():
        raise HTTPException(404, "这张图片不在收藏里")
    return FileResponse(path)


# ---------- 文件夹 ----------
# 收藏可以归类到自己建的文件夹里；每条收藏只在一个文件夹里，没放进任何文件夹的就是"未分类"。
# 存在 FOLDERS_FILE 里（不移动 LIBRARY 里的帖子文件夹），样子是：
#   {"folders": ["穿搭", "学习"],                     ← 所有文件夹的名字，按建立的先后
#    "of": {"xhs-6971a639000000002103c9f1": "穿搭"}}  ← 帖子 ID → 它在哪个文件夹；不在这里的帖子是"未分类"
FOLDERS_FILE = LIBRARY / "folders.json"
UNSORTED = "未分类"


def read_folders() -> dict:
    try:
        data = json.loads(FOLDERS_FILE.read_text())
        return {"folders": list(data.get("folders", [])), "of": dict(data.get("of", {}))}
    except (FileNotFoundError, ValueError):
        return {"folders": [], "of": {}}


def write_folders(data: dict) -> None:
    LIBRARY.mkdir(parents=True, exist_ok=True)
    FOLDERS_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2))
    sync.wake()


def check_folder_name(name: str, folders: list[str]) -> str:
    """检查新文件夹名：去掉首尾空格后
    是空的、叫"未分类"、超过 30 个字、和已有的文件夹重名 → 报错，告诉用户哪里不行
    其余 → 返回去掉首尾空格的名字
    """
    name = name.strip()
    if not name:
        raise HTTPException(400, "文件夹名不能是空的。")
    if name == UNSORTED:
        raise HTTPException(400, "「未分类」是自带的，换一个名字。")
    if len(name) > 30:
        raise HTTPException(400, "文件夹名最多 30 个字。")
    if name in folders:
        raise HTTPException(400, f"已经有叫「{name}」的文件夹了。")
    return name


class FolderRequest(BaseModel):
    name: str
    ids: list[str] = []  # 建文件夹时顺便移进去的帖子 ID（在主界面里先多选、再新建文件夹）
    index: int | None = None  # 排在第几个；不传 → 排在最后。撤销删除文件夹时用，放回原来的位置


class RenameRequest(BaseModel):
    old: str
    new: str


class MoveRequest(BaseModel):
    ids: list[str]
    folder: str  # 空字符串表示移回"未分类"


@app.get("/api/folders")
async def folders():
    """返回所有文件夹的名字，按建立的先后（不含"未分类"）。"""
    return {"folders": read_folders()["folders"]}


@app.post("/api/folders")
async def create_folder(request: FolderRequest):
    """新建文件夹；传了 ids 的话，把这些帖子移进新文件夹。"""
    data = read_folders()
    name = check_folder_name(request.name, data["folders"])
    data["folders"].insert(len(data["folders"]) if request.index is None else request.index, name)
    for note_id in request.ids:
        data["of"][note_id] = name
    write_folders(data)
    return {"folders": data["folders"]}


@app.post("/api/folders/rename")
async def rename_folder(request: RenameRequest):
    """改文件夹名；里面的帖子跟着到新名字下。"""
    data = read_folders()
    if request.old not in data["folders"]:
        raise HTTPException(404, f"没有叫「{request.old}」的文件夹。")
    others = [f for f in data["folders"] if f != request.old]
    new = check_folder_name(request.new, others)
    data["folders"] = [new if f == request.old else f for f in data["folders"]]
    data["of"] = {k: (new if v == request.old else v) for k, v in data["of"].items()}
    write_folders(data)
    return {"folders": data["folders"]}


@app.delete("/api/folders/{name}")
async def delete_folder(name: str):
    """删掉文件夹；里面的帖子不删，回到"未分类"。"""
    data = read_folders()
    data["folders"] = [f for f in data["folders"] if f != name]
    data["of"] = {k: v for k, v in data["of"].items() if v != name}
    write_folders(data)
    return {"folders": data["folders"]}


@app.post("/api/folders/move")
async def move_to_folder(request: MoveRequest):
    """把几条帖子移进一个文件夹：folder 是空字符串 → 移回"未分类"；folder 不存在 → 报错。"""
    data = read_folders()
    if request.folder and request.folder not in data["folders"]:
        raise HTTPException(404, f"没有叫「{request.folder}」的文件夹。")
    for note_id in request.ids:
        if request.folder:
            data["of"][note_id] = request.folder
        else:
            data["of"].pop(note_id, None)
    write_folders(data)
    return {"moved": len(request.ids)}


# ---------- 设置 ----------
# 存在 SETTINGS_FILE 里，不同步，Mac 和 iPhone 各用各的：
#   font       主界面正文的字体："hei" 黑体、"song" 宋体、"kai" 楷体；空字符串 → 黑体（默认）
#   size       主界面正文的字号（像素）；0 → 手机 17，电脑 15（默认）
#   auto_save  读取一条帖子以后要不要自动收藏
#              True  → 自动收藏，放进"未分类"
#              False → 不收藏，点星星才收藏（默认）
# auto_save 在 Mac 上从菜单栏图标的右键菜单里改（xhs_ocr/menubar.py 直接调用 read_settings / write_settings）
SETTINGS_FILE = LIBRARY / "settings.json"
DEFAULT_SETTINGS = {"auto_save": False, "font": "", "size": 0}


def read_settings() -> dict:
    try:
        return DEFAULT_SETTINGS | json.loads(SETTINGS_FILE.read_text())
    except (FileNotFoundError, ValueError):
        return dict(DEFAULT_SETTINGS)


def write_settings(settings: dict) -> None:
    LIBRARY.mkdir(parents=True, exist_ok=True)
    SETTINGS_FILE.write_text(json.dumps(read_settings() | settings, ensure_ascii=False, indent=2))


@app.get("/api/settings")
async def get_settings():
    return read_settings()


@app.post("/api/settings")
async def set_settings(request: Request):
    """改设置：传来的 JSON 里只认 DEFAULT_SETTINGS 里有的项，其余忽略。"""
    body = await request.json()
    write_settings({k: v for k, v in body.items() if k in DEFAULT_SETTINGS})
    return read_settings()


# xhs_ocr/sync.py 要用上面的 app 和这些函数，所以放在最后导入
from . import sync  # noqa: E402
