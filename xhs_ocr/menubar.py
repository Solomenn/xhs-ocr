"""菜单栏程序。点菜单栏图标弹出小窗口（xhs_ocr/static/index.html）；右键点图标弹出菜单。

程序里有四样东西：
  小窗口     点图标弹出，读取剪贴板里的小红书或知乎链接，显示正文、图片和图片上识别出的文字
  主界面     一个普通窗口（xhs_ocr/static/library.html），显示所有收藏
  知乎读取器 一个看不见的网页视图：打开知乎链接，等页面加载完，读出标题、作者、正文和图片地址
  登录窗口   打开知乎的登录页，你用知乎 App 扫码登录；登录状态由 macOS 的网页引擎保存，以后不用再登录

小窗口和主界面里的按钮通过 webkit.messageHandlers.app.postMessage({action: ...}) 让这里做事：
  copy-text     把文字写进系统剪贴板
  copy-image    把一张图片写进系统剪贴板
  open-library  打开主界面
  zhihu-login   打开登录窗口
  open-url      用默认浏览器打开原帖
"""

import json
import os
import re
import socket
import subprocess
import sys
import threading
import time
from concurrent.futures import Future
from io import BytesIO
from pathlib import Path

import objc
import uvicorn
from AppKit import (
    NSApplication,
    NSApplicationActivationPolicyAccessory,
    NSBackingStoreBuffered,
    NSEventMaskLeftMouseUp,
    NSEventMaskRightMouseUp,
    NSEventTypeRightMouseUp,
    NSImage,
    NSMenu,
    NSMenuItem,
    NSMinYEdge,
    NSPasteboard,
    NSPasteboardTypeString,
    NSPopover,
    NSPopoverBehaviorTransient,
    NSStatusBar,
    NSVariableStatusItemLength,
    NSViewController,
    NSWindow,
    NSWindowStyleMaskClosable,
    NSWindowStyleMaskMiniaturizable,
    NSWindowStyleMaskResizable,
    NSWindowStyleMaskTitled,
    NSWorkspace,
)
from Foundation import NSData, NSMakeRect, NSMakeSize, NSObject, NSTimer, NSURL, NSURLRequest
from PIL import Image
from PyObjCTools import AppHelper
from WebKit import WKWebView, WKWebViewConfiguration

from . import server

HOST = "127.0.0.1"
PORT = 5577
BASE = f"http://{HOST}:{PORT}"
LINK = re.compile(r"xhslink\.com|xiaohongshu\.com|rednote\.com|zhihu\.com")
# 知乎读取器和登录窗口用 Safari 的 User-Agent：macOS 网页引擎默认的 User-Agent 里没有 "Safari"，知乎可能不认
SAFARI_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Version/26.0 Safari/605.1.15"
)

WKScriptMessageHandler = objc.protocolNamed("WKScriptMessageHandler")
WKNavigationDelegate = objc.protocolNamed("WKNavigationDelegate")


def port_open() -> bool:
    with socket.socket() as s:
        return s.connect_ex((HOST, PORT)) == 0


def start_server():
    """在后台线程里启动本机网页服务，等它能连上再返回（最多等 30 秒）。"""
    config = uvicorn.Config(server.app, host=HOST, port=PORT, log_level="warning")
    threading.Thread(target=uvicorn.Server(config).run, daemon=True).start()
    for _ in range(300):
        if port_open():
            return
        time.sleep(0.1)


def every(seconds: float, callback):
    """每隔 seconds 秒在主线程调用一次 callback(timer)，直到 callback 里调用 timer.invalidate()。"""
    return NSTimer.scheduledTimerWithTimeInterval_repeats_block_(seconds, True, callback)


def copy_text(text: str):
    pasteboard = NSPasteboard.generalPasteboard()
    pasteboard.clearContents()
    pasteboard.setString_forType_(text, NSPasteboardTypeString)


def clipboard_text() -> str:
    return NSPasteboard.generalPasteboard().stringForType_(NSPasteboardTypeString) or ""


def copy_image(src: str):
    """src 是页面里图片的地址：
    /img/帖子 ID/第几张 → 刚读取的帖子，图片在 server.IMAGES 里
    /lib/帖子 ID/文件名 → 收藏里的帖子，图片是收藏文件夹里的文件
    """
    _, kind, note_id, name = src.split("/")
    if kind == "img":
        content, _ = server.IMAGES[note_id][int(name)]
    else:
        content = (server.library_dir(note_id) / name).read_bytes()
    # 统一转成 PNG 再交给 NSImage，粘贴到微信、备忘录等 app 里都能识别
    buffer = BytesIO()
    Image.open(BytesIO(content)).save(buffer, "PNG")
    png = buffer.getvalue()
    image = NSImage.alloc().initWithData_(NSData.dataWithBytes_length_(png, len(png)))
    pasteboard = NSPasteboard.generalPasteboard()
    pasteboard.clearContents()
    pasteboard.writeObjects_([image])


class MessageHandler(NSObject, protocols=[WKScriptMessageHandler]):
    """收到页面里 webkit.messageHandlers.app.postMessage(...) 发来的消息，交给 self.app.handle(消息)。"""

    def userContentController_didReceiveScriptMessage_(self, _controller, message):
        self.app.handle(dict(message.body()))


class NavigationDelegate(NSObject, protocols=[WKNavigationDelegate]):
    """网页视图每加载完一个页面，调用一次 self.on_finish(网页视图)。"""

    def webView_didFinishNavigation_(self, webview, _navigation):
        self.on_finish(webview)


# make_webview 创建的 NavigationDelegate 存在这里：网页视图不会替我们留着 delegate，不存就会被回收
DELEGATES = []


def make_webview(width, height, handler=None, user_agent=None, on_finish=None):
    config = WKWebViewConfiguration.alloc().init()
    if handler is not None:
        config.userContentController().addScriptMessageHandler_name_(handler, "app")
    webview = WKWebView.alloc().initWithFrame_configuration_(NSMakeRect(0, 0, width, height), config)
    if user_agent:
        webview.setCustomUserAgent_(user_agent)
    if on_finish:
        delegate = NavigationDelegate.alloc().init()
        delegate.on_finish = on_finish
        webview.setNavigationDelegate_(delegate)
        DELEGATES.append(delegate)
    return webview


def make_window(title, width, height, view):
    style = (
        NSWindowStyleMaskTitled
        | NSWindowStyleMaskClosable
        | NSWindowStyleMaskResizable
        | NSWindowStyleMaskMiniaturizable
    )
    window = NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
        NSMakeRect(0, 0, width, height), style, NSBackingStoreBuffered, False
    )
    window.setTitle_(title)
    window.setContentView_(view)
    window.setReleasedWhenClosed_(False)  # 关掉窗口只是隐藏，下次打开还是同一个窗口
    window.center()
    return window


def load(webview, url: str):
    webview.loadRequest_(NSURLRequest.requestWithURL_(NSURL.URLWithString_(url)))


# 知乎读取器在页面里执行的脚本，返回一段 JSON：
#   {"state": "login"}   页面跳到了登录页，或者弹出登录框而且页面上没有正文
#   {"state": "loading"} 页面还没加载出正文（例如知乎的反爬检查还在跑），过一秒再试
#   {"state": "ok", "title", "author", "text", "images"}
ZHIHU_EXTRACT = r"""
(() => {
  const href = location.href;
  if (/\/signin|\/account\/unhuman|\/login/.test(href)) return JSON.stringify({ state: "login" });
  const isArticle = /zhuanlan\.zhihu\.com\/p\//.test(href);
  let content, title, author;
  if (isArticle) {
    content = document.querySelector(".Post-RichText") || document.querySelector("article .RichText");
    title = (document.querySelector(".Post-Title") || document.querySelector("h1") || {}).innerText;
    const a = document.querySelector(".Post-Author .AuthorInfo-name, .AuthorInfo-name");
    author = a ? a.innerText : "";
  } else {
    const item = document.querySelector(".QuestionAnswer-content") || document.querySelector(".AnswerItem");
    content = item && item.querySelector(".RichText");
    title = (document.querySelector(".QuestionHeader-title") || {}).innerText;
    const a = item && (item.querySelector('.AuthorInfo meta[itemprop="name"]') || item.querySelector(".AuthorInfo-name"));
    author = a ? (a.content || a.innerText) : "";
  }
  if (!content) {
    const loginBox = document.querySelector(".signFlowModal, .SignContainer-content");
    return JSON.stringify({ state: loginBox && !isArticle ? "login" : "loading" });
  }
  // 图片地址：原图在 data-original，其次 data-actualsrc，最后才是 src；跳过公式图片和 data: 开头的占位图
  const images = [];
  for (const img of content.querySelectorAll("img")) {
    const src = img.getAttribute("data-original") || img.getAttribute("data-actualsrc") || img.getAttribute("src") || "";
    if (/^https?:/.test(src) && !/equation|\.svg/.test(src) && !images.includes(src)) images.push(src);
  }
  return JSON.stringify({ state: "ok", title: title || "", author: author || "", text: content.innerText.trim(), images });
})()
"""


class ZhihuReader:
    """用一个看不见的网页视图读知乎。一次只读一个链接，后来的排队。"""

    TIMEOUT = 40  # 秒：页面这么久还没出现正文，就算失败

    def __init__(self):
        self.webview = make_webview(1200, 900, user_agent=SAFARI_UA)
        self.queue: list[tuple[str, Future]] = []
        self.current: tuple[str, Future] | None = None

    def submit(self, url: str) -> Future:
        """在网页服务的线程里调用：把链接交给主线程去读，马上返回一个 Future，读完后结果放进去。"""
        future = Future()
        AppHelper.callAfter(self.enqueue, url, future)
        return future

    def enqueue(self, url: str, future: Future):
        self.queue.append((url, future))
        if self.current is None:
            self.next()

    def next(self):
        if not self.queue:
            self.current = None
            return
        self.current = self.queue.pop(0)
        deadline = time.time() + self.TIMEOUT
        load(self.webview, self.current[0])

        def poll(timer):
            if time.time() > deadline:
                self.finish(timer, {"state": "error", "message": f"知乎页面 {self.TIMEOUT} 秒都没加载出正文。"})
                return
            self.webview.evaluateJavaScript_completionHandler_(
                ZHIHU_EXTRACT, lambda result, _error: self.check(timer, result)
            )

        every(1.0, poll)

    def check(self, timer, result):
        if not result or not timer.isValid():
            return
        data = json.loads(result)
        if data["state"] in ("ok", "login"):
            self.finish(timer, data)

    def finish(self, timer, data):
        timer.invalidate()
        _, future = self.current
        if not future.done():
            future.set_result(data)
        self.next()


class ClickTarget(NSObject):
    """菜单栏图标和右键菜单需要一个 Objective-C 对象来接收点击，这里转给 App。"""

    def clicked_(self, _sender):
        if NSApplication.sharedApplication().currentEvent().type() == NSEventTypeRightMouseUp:
            self.app.item.setMenu_(self.app.menu)
            self.app.item.button().performClick_(None)
            self.app.item.setMenu_(None)
        else:
            self.app.toggle()

    def openLibrary_(self, _sender):
        self.app.open_library()

    def zhihuLogin_(self, _sender):
        self.app.zhihu_login()


class App:
    def __init__(self):
        self.last_link = ""
        self.handler = MessageHandler.alloc().init()
        self.handler.app = self

        # 菜单栏图标；左键点弹出小窗口，右键点弹出菜单
        self.item = NSStatusBar.systemStatusBar().statusItemWithLength_(NSVariableStatusItemLength)
        button = self.item.button()
        icon = NSImage.imageWithSystemSymbolName_accessibilityDescription_("text.viewfinder", "小红书 / 知乎图文提取")
        icon.setTemplate_(True)
        button.setImage_(icon)
        self.click_target = ClickTarget.alloc().init()
        self.click_target.app = self
        button.setTarget_(self.click_target)
        button.setAction_("clicked:")
        button.sendActionOn_(NSEventMaskLeftMouseUp | NSEventMaskRightMouseUp)

        self.menu = NSMenu.alloc().init()
        for title, action in [("打开主界面", "openLibrary:"), ("登录知乎", "zhihuLogin:")]:
            entry = self.menu.addItemWithTitle_action_keyEquivalent_(title, action, "")
            entry.setTarget_(self.click_target)
        self.menu.addItem_(NSMenuItem.separatorItem())
        self.menu.addItemWithTitle_action_keyEquivalent_("退出", "terminate:", "q")

        # 小窗口：页面加载完后读一次剪贴板
        self.webview = make_webview(480, 680, handler=self.handler, on_finish=lambda _w: self.read_clipboard())
        controller = NSViewController.alloc().init()
        controller.setView_(self.webview)
        self.popover = NSPopover.alloc().init()
        self.popover.setContentSize_(NSMakeSize(480, 680))
        self.popover.setBehavior_(NSPopoverBehaviorTransient)
        self.popover.setContentViewController_(controller)
        self.popover_loaded = False

        # 主界面和登录窗口，第一次打开时才创建
        self.library_webview = None
        self.library_window = None
        self.login_webview = None
        self.login_window = None

        self.zhihu = ZhihuReader()
        server.ZHIHU_FETCHER = self.zhihu.submit

    # ---------- 小窗口 ----------

    def toggle(self):
        if self.popover.isShown():
            self.popover.performClose_(None)
        else:
            self.show()

    def show(self):
        button = self.item.button()
        self.popover.showRelativeToRect_ofView_preferredEdge_(button.bounds(), button, NSMinYEdge)
        NSApplication.sharedApplication().activateIgnoringOtherApps_(True)
        if not self.popover_loaded:
            self.popover_loaded = True
            load(self.webview, BASE + "/")  # 加载完后 make_webview 里的 on_finish 读剪贴板
        else:
            self.read_clipboard()

    def read_clipboard(self):
        """剪贴板里是一条新的小红书或知乎链接 → 填进小窗口并开始提取；不是链接，或者和上次一样 → 什么都不做。"""
        text = clipboard_text()
        if LINK.search(text) and text != self.last_link:
            self.last_link = text
            self.webview.evaluateJavaScript_completionHandler_(f"window.fromClipboard({json.dumps(text)})", None)

    # ---------- 主界面 ----------

    def open_library(self):
        self.popover.performClose_(None)
        if self.library_window is None:
            self.library_webview = make_webview(1100, 760, handler=self.handler)
            self.library_window = make_window("收藏", 1100, 760, self.library_webview)
            load(self.library_webview, BASE + "/library.html")
        else:
            self.library_webview.evaluateJavaScript_completionHandler_("window.reloadLibrary()", None)
        self.library_window.makeKeyAndOrderFront_(None)
        NSApplication.sharedApplication().activateIgnoringOtherApps_(True)

    # ---------- 登录知乎 ----------

    def zhihu_login(self):
        self.popover.performClose_(None)
        if self.login_window is None:
            self.login_webview = make_webview(480, 680, user_agent=SAFARI_UA, on_finish=self.login_page_loaded)
            self.login_window = make_window("登录知乎", 480, 680, self.login_webview)
        load(self.login_webview, "https://www.zhihu.com/signin?next=%2F")
        self.login_window.makeKeyAndOrderFront_(None)
        NSApplication.sharedApplication().activateIgnoringOtherApps_(True)

    def login_page_loaded(self, webview):
        """登录窗口每加载完一个页面调用一次：
        还在登录页 → 等你扫码
        跳到了知乎的其他页面 → 登录成功：关掉登录窗口，小窗口重新读取刚才要登录的那个链接
        """
        url = str(webview.URL().absoluteString()) if webview.URL() else ""
        if "zhihu.com" in url and "signin" not in url and "unhuman" not in url:
            self.login_window.orderOut_(None)
            self.webview.evaluateJavaScript_completionHandler_("window.zhihuLoggedIn && window.zhihuLoggedIn()", None)

    # ---------- 页面发来的消息 ----------

    def handle(self, message: dict):
        action = message.get("action")
        if action == "copy-text":
            copy_text(str(message["text"]))
        elif action == "copy-image":
            copy_image(str(message["src"]))
        elif action == "open-library":
            self.open_library()
        elif action == "zhihu-login":
            self.zhihu_login()
        elif action == "open-url":
            NSWorkspace.sharedWorkspace().openURL_(NSURL.URLWithString_(str(message["url"])))


def main_menu():
    """给程序装"编辑"和"窗口"菜单。菜单栏程序默认没有它们，没有的话 ⌘V、⌘C、⌘A、⌘W 都没反应。"""
    main = NSMenu.alloc().init()
    for title, items in [
        ("编辑", [("剪切", "cut:", "x"), ("拷贝", "copy:", "c"), ("粘贴", "paste:", "v"), ("全选", "selectAll:", "a")]),
        ("窗口", [("关闭窗口", "performClose:", "w")]),
    ]:
        holder = NSMenuItem.alloc().init()
        main.addItem_(holder)
        submenu = NSMenu.alloc().initWithTitle_(title)
        for name, action, key in items:
            submenu.addItemWithTitle_action_keyEquivalent_(name, action, key)
        holder.setSubmenu_(submenu)
    return main


class SelfTest:
    """GitHub Actions 里自动测试，按顺序做三件事，每件都截图：
    1. 小红书：把链接放进剪贴板 → 打开小窗口 → 等识别完 → 点"复制全部文字""复制图片"检查剪贴板 → 点"收藏"检查收藏文件夹
    2. 主界面：打开，检查里面有刚才收藏的帖子
    3. 知乎：把专栏文章链接放进剪贴板 → 打开小窗口 → 等识别完
    结果写进 输出文件夹/selftest.json，通过时退出码是 0，否则是 1。
    """

    def __init__(self, app, xhs_link, zhihu_link, out):
        self.app, self.xhs_link, self.zhihu_link = app, xhs_link, zhihu_link
        self.out = Path(out)
        self.out.mkdir(parents=True, exist_ok=True)
        self.result = {}
        self.steps = self.run()

    def start(self):
        every(0.5, self.tick)

    def tick(self, timer):
        try:
            next(self.steps)
        except StopIteration:
            timer.invalidate()
            self.finish()
        except Exception as error:
            timer.invalidate()
            self.result["出错"] = repr(error)
            self.finish()

    # 下面几个是 run() 里用的小工具，都是生成器：用 yield from 调用，等待时把控制权交还给 tick
    def eval(self, webview, code):
        box = {}

        def done(result, _error):  # 传给 macOS 的回调必须返回 None
            box["r"] = result

        webview.evaluateJavaScript_completionHandler_(code, done)
        while "r" not in box:
            yield
        return box["r"]

    def sleep(self, seconds):
        end = time.time() + seconds
        while time.time() < end:
            yield

    def wait_state(self, seconds):
        end = time.time() + seconds
        while time.time() < end:
            state = yield from self.eval(self.app.webview, "window.__state")
            if state in ("done", "error", "login"):
                return state
            yield from self.sleep(1)
        return "超时"

    def screenshot(self, name):
        subprocess.run(["screencapture", "-x", str(self.out / name)])

    def popover_top(self):
        # 测试机上没有人点过图标，程序不在前台，小窗口可能已经自己关了；截图前重新打开，滚到最上面
        if not self.app.popover.isShown():
            self.app.show()
        yield from self.eval(self.app.webview, "window.scrollTo(0, 0)")
        yield from self.sleep(3)

    def run(self):
        R, W = self.result, self.app.webview

        # 1. 小红书
        copy_text(self.xhs_link)
        self.app.show()
        R["小红书"] = yield from self.wait_state(300)
        R["小红书状态文字"] = yield from self.eval(W, "document.getElementById('status').textContent")
        yield from self.eval(W, "document.querySelector(\"button[title^='复制全部文字']\").click()")
        yield from self.sleep(1)
        R["复制全部文字"] = clipboard_text()[:300]
        yield from self.eval(W, "document.querySelector(\"button[title='复制图片']\").click()")
        yield from self.sleep(1)
        R["复制图片后剪贴板里的类型"] = [str(t) for t in NSPasteboard.generalPasteboard().types() or []]
        yield from self.eval(W, "document.querySelector(\"button[title='收藏']\").click()")
        yield from self.sleep(3)
        R["收藏文件夹"] = sorted(p.name for p in server.LIBRARY.iterdir()) if server.LIBRARY.exists() else []
        for path in server.LIBRARY.glob("xhs-*/note.json"):
            R["收藏里每张图片识别出的字数"] = [len(i["text"]) for i in json.loads(path.read_text())["images"]]
        yield from self.popover_top()
        self.screenshot("1-小红书-小窗口.png")

        # 2. 主界面
        self.app.open_library()
        yield from self.sleep(4)
        R["主界面里的收藏数"] = yield from self.eval(self.app.library_webview, "window.__libraryCount")
        self.screenshot("2-主界面.png")
        self.app.library_window.orderOut_(None)

        # 3. 知乎专栏文章
        copy_text(self.zhihu_link)
        self.app.show()
        R["知乎"] = yield from self.wait_state(400)
        R["知乎状态文字"] = yield from self.eval(W, "document.getElementById('status').textContent")
        R["知乎全部文字的前 300 字"] = (yield from self.eval(W, "window.allText ? window.allText().slice(0, 300) : ''")) or ""
        yield from self.popover_top()
        self.screenshot("3-知乎-小窗口.png")

    def finish(self):
        R = self.result
        R["每张图片用的识别"] = server.ENGINES_USED
        ok = (
            R.get("小红书") == "done"
            and len(R.get("复制全部文字", "")) > 10
            and any("tiff" in t or "png" in t for t in R.get("复制图片后剪贴板里的类型", []))
            and any(name.startswith("xhs-") for name in R.get("收藏文件夹", []))
            and all(R.get("收藏里每张图片识别出的字数", [0]))
            and (R.get("主界面里的收藏数") or 0) >= 1
            and R.get("知乎") == "done"
            and len(R.get("知乎全部文字的前 300 字", "")) > 50
        )
        # 设置了 DEEPSEEK_API_KEY 时，每张图片都应该是 DeepSeek 识别的
        if os.environ.get("DEEPSEEK_API_KEY"):
            ok = ok and set(server.ENGINES_USED) == {"deepseek"}
        R["结论"] = "通过" if ok else "失败"
        (self.out / "selftest.json").write_text(json.dumps(R, ensure_ascii=False, indent=2))
        print(json.dumps(R, ensure_ascii=False, indent=2), flush=True)
        os._exit(0 if ok else 1)


def main():
    if port_open():
        print("已经在运行了：点菜单栏里的图标打开。")
        return
    start_server()
    application = NSApplication.sharedApplication()
    application.setActivationPolicy_(NSApplicationActivationPolicyAccessory)  # 不在程序坞里显示图标
    application.setMainMenu_(main_menu())
    app = App()
    if "--preview-library" in sys.argv:
        out = Path(sys.argv[sys.argv.index("--preview-library") + 1])
        out.mkdir(parents=True, exist_ok=True)
        app.open_library()
        shots = iter([
            (5, None, "主界面-1.png"),
            (3, "window.scrollTo(0, 2200)", "主界面-2.png"),
            (3, "window.scrollTo(0, 3300)", "主界面-3.png"),
        ])
        state = {"next": time.time()}

        def step(timer):
            if time.time() < state["next"]:
                return
            if "shot" in state:
                subprocess.run(["screencapture", "-x", str(out / state.pop("shot"))])
            try:
                wait, js, name = next(shots)
            except StopIteration:
                os._exit(0)
            if js:
                app.library_webview.evaluateJavaScript_completionHandler_(js, None)
            state.update(next=time.time() + wait, shot=name)

        every(0.5, step)
    if "--selftest" in sys.argv:
        import logging

        logging.basicConfig(level=logging.INFO)  # 自动测试时把 DeepSeek 的原始返回也打印出来
        i = sys.argv.index("--selftest")
        SelfTest(app, sys.argv[i + 1], sys.argv[i + 2], sys.argv[i + 3]).start()
    AppHelper.runEventLoop()
