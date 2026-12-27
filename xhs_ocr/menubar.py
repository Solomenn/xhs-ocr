"""菜单栏程序。点菜单栏图标弹出小窗口（xhs_ocr/static/index.html）；右键点图标弹出菜单（见 App.show_menu）。

程序里有五样东西：
  小窗口     点图标弹出，读取剪贴板里的小红书或知乎链接，显示正文、图片和图片上识别出的文字
  主界面     一个普通窗口（xhs_ocr/static/library.html），显示所有收藏
  知乎读取器 一个看不见的网页视图：打开知乎链接，等页面加载完，读出标题、作者、正文和图片地址
  评论读取器 知乎和小红书各一个：在看不见的窗口里打开帖子的网页，在后台把评论和回复读下来（见 CommentReader）
  登录窗口   打开知乎或小红书的登录页，你用手机 App 扫码登录；登录状态由 macOS 的网页引擎保存，以后不用再登录

小窗口和主界面里的按钮通过 webkit.messageHandlers.app.postMessage({action: ...}) 让这里做事：
  copy-text     把文字写进系统剪贴板
  copy-image    把一张图片写进系统剪贴板
  copy-rich     把一个帖子的标题、正文、所有图片和图上的文字按顺序一次写进系统剪贴板（见 copy_rich）
  open-library  打开主界面
  library-changed 在小窗口里收藏或取消收藏了一条帖子：主界面开着的话，更新它的列表
  zhihu-login   打开知乎的登录窗口
  xhs-login     打开小红书的登录窗口
  open-url      用默认浏览器打开原帖
"""

import base64
import html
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
    NSAlert,
    NSAlertFirstButtonReturn,
    NSApplication,
    NSApplicationActivationPolicyAccessory,
    NSBackingStoreBuffered,
    NSEventMaskLeftMouseUp,
    NSEventMaskRightMouseUp,
    NSEventTypeRightMouseUp,
    NSFileWrapper,
    NSFont,
    NSFontAttributeName,
    NSImage,
    NSMenu,
    NSMenuItem,
    NSMinYEdge,
    NSPasteboard,
    NSPasteboardTypeHTML,
    NSPasteboardTypeRTFD,
    NSPasteboardTypeString,
    NSPopover,
    NSPopoverBehaviorTransient,
    NSScreen,
    NSSecureTextField,
    NSStatusBar,
    NSTextAttachment,
    NSVariableStatusItemLength,
    NSViewController,
    NSWindow,
    NSWindowStyleMaskBorderless,
    NSWindowStyleMaskClosable,
    NSWindowStyleMaskMiniaturizable,
    NSWindowStyleMaskResizable,
    NSWindowStyleMaskTitled,
    NSWorkspace,
)
from Foundation import NSAttributedString, NSData, NSDate, NSMutableAttributedString, NSMakeRect, NSMakeSize, NSObject, NSProcessInfo, NSRunLoop, NSRunLoopCommonModes, NSTimer, NSURL, NSURLRequest
from PIL import Image
from PyObjCTools import AppHelper
from WebKit import WKWebsiteDataStore, WKWebsiteDataTypeDiskCache, WKWebsiteDataTypeMemoryCache, WKWebView, WKWebViewConfiguration

from . import server
from .ocr import KEYCHAIN_SERVICE, deepseek_key

HOST = "127.0.0.1"
PORT = 5577
BASE = f"http://{HOST}:{PORT}"
LINK = re.compile(r"xhslink\.com|xiaohongshu\.com|rednote\.com|zhihu\.com")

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


def image_bytes(src: str) -> bytes:
    """src 是页面里图片的地址：
    /img/帖子 ID/第几张 → 刚读取的帖子，图片在 server.IMAGES 里
    /lib/帖子 ID/文件名 → 收藏里的帖子，图片是收藏文件夹里的文件
    """
    _, kind, note_id, name = src.split("/")
    if kind == "img":
        return server.IMAGES[note_id][int(name)][0]
    return (server.library_dir(note_id) / name).read_bytes()


def copy_rich(blocks: list[dict]):
    """把页面传来的图文（common.js 的 richBlocks 排好的，每项是 {"text": 一段文字} 或 {"image": 图片地址}）
    按顺序写进系统剪贴板，同时放三种格式，粘贴到哪个 app 就用它认得的那一种：
      RTFD  带图片的富文本：备忘录、Pages、Word、文本编辑
      HTML  网页格式，图片直接嵌在里面：Obsidian、Notion、网页编辑器
      纯文字 只有文字，没有图片：微信、终端等只收文字的地方
    每张图片转成 JPEG；在 RTFD 和 HTML 里显示宽度最多 480 点，原图不缩小，粘贴后仍是原图。
    """
    rich = NSMutableAttributedString.alloc().init()
    body = {NSFontAttributeName: NSFont.systemFontOfSize_(14)}
    title = {NSFontAttributeName: NSFont.boldSystemFontOfSize_(20)}
    pages, texts = [], []
    for n, block in enumerate(blocks):
        if "image" in block:
            try:
                picture = Image.open(BytesIO(image_bytes(str(block["image"])))).convert("RGB")
            except Exception:  # 这张图片没下载下来：跳过它，其余照常复制
                continue
            width = min(480, picture.width)
            # 文本编辑等 app 不看 setBounds_，按图片里记的 DPI 决定显示多大：
            # 记成 72 × 原宽 / 480，原图 1080 像素宽时显示成 480 点宽，像素不变
            dpi = 72 * picture.width / width
            buffer = BytesIO()
            picture.save(buffer, "JPEG", quality=90, dpi=(dpi, dpi))
            jpeg = buffer.getvalue()
            height = round(picture.height * width / picture.width)
            wrapper = NSFileWrapper.alloc().initRegularFileWithContents_(NSData.dataWithBytes_length_(jpeg, len(jpeg)))
            wrapper.setPreferredFilename_(f"图片{n + 1}.jpg")
            attachment = NSTextAttachment.alloc().initWithFileWrapper_(wrapper)
            attachment.setBounds_(NSMakeRect(0, 0, width, height))
            rich.appendAttributedString_(NSAttributedString.attributedStringWithAttachment_(attachment))
            rich.appendAttributedString_(NSAttributedString.alloc().initWithString_attributes_("\n\n", body))
            pages.append(f'<p><img src="data:image/jpeg;base64,{base64.b64encode(jpeg).decode()}" width="{width}"></p>')
        else:
            text = str(block["text"])
            style = title if block.get("title") else body
            rich.appendAttributedString_(NSAttributedString.alloc().initWithString_attributes_(text + "\n\n", style))
            tag = "h1" if block.get("title") else "p"
            pages.append(f"<{tag}>{html.escape(text).replace(chr(10), '<br>')}</{tag}>")
            texts.append(text)
    rtfd = rich.RTFDFromRange_documentAttributes_((0, rich.length()), {})
    pasteboard = NSPasteboard.generalPasteboard()
    pasteboard.declareTypes_owner_([NSPasteboardTypeRTFD, NSPasteboardTypeHTML, NSPasteboardTypeString], None)
    pasteboard.setData_forType_(rtfd, NSPasteboardTypeRTFD)
    pasteboard.setString_forType_("\n".join(pages), NSPasteboardTypeHTML)
    pasteboard.setString_forType_("\n\n".join(texts), NSPasteboardTypeString)


def copy_image(src: str):
    """src 是页面里图片的地址，见 image_bytes。"""
    content = image_bytes(src)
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


# 打开小红书时用的浏览器名字：和 Mac 上的 Safari 一样（网页引擎本来就是同一个）。
# 不写的话网页视图报的名字里没有 "Safari"，有些网站会提示换浏览器
SAFARI = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/26.0 Safari/605.1.15"


def make_webview(width, height, handler=None, user_agent=None, on_finish=None):
    config = WKWebViewConfiguration.alloc().init()
    config.setMediaTypesRequiringUserActionForPlayback_(0xFFFFFFFFFFFFFFFF)  # 网页里的视频和声音都不自动播放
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


# 知乎读取器在页面里执行的脚本，返回什么见 xhs_ocr/zhihu_extract.js 开头的注释
ZHIHU_EXTRACT = (Path(__file__).resolve().parent / "zhihu_extract.js").read_text()


class ZhihuReader:
    """用一个看不见的网页视图读知乎。一次只读一个链接，后来的排队。"""

    TIMEOUT = 40  # 秒：页面这么久还没出现正文，就算失败

    def __init__(self):
        self.webview = make_webview(1200, 900)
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


class CommentReader:
    """在后台读一个网站的帖子评论：每个帖子开一个看不见的窗口，打开帖子的网页，每隔 0.5 秒在里面执行一次 script，读完关掉窗口。
    script 是 xhs_ocr/zhihu_comments.js 或 xhs_ocr/xhs_comments.js 的内容，它返回什么见那个文件开头的注释。
    最多同时读 2 个帖子，其余的排队，最后提交的先读（它是小窗口里正在看的）；读评论时照样可以读下一个帖子的正文。
    submit 返回的 Future 被取消（xhs_ocr/server.py 的 stop_unsaved_comments） → 正在读的关掉窗口，排队的不再读。
    """

    OPENING = 40  # 秒：网页这么久还没打开，就算失败
    SLOTS = 2

    def __init__(self, script: str, user_agent=None):
        self.script, self.user_agent = script, user_agent
        self.queue: list[tuple] = []
        self.running = 0

    def submit(self, url: str, on_update) -> Future:
        """在网页服务的线程里调用：交给主线程去读，马上返回一个 Future，读完后结果放进去。
        读的过程中每收到一批评论，在主线程里调用一次 on_update(这一批)。"""
        future = Future()
        AppHelper.callAfter(self.enqueue, url, on_update, future)
        return future

    def enqueue(self, *job):
        self.queue.append(job)
        self.next()

    def next(self):
        self.queue = [job for job in self.queue if not job[2].cancelled()]
        if self.queue and self.running < self.SLOTS:
            self.running += 1
            self.read(*self.queue.pop())

    def read(self, url: str, on_update, future: Future):
        # 小红书要滚动页面才会接着给评论，而网页引擎发现窗口看不见时会停掉滚动和定时器。所以：
        #   网页放进一个真的窗口里，窗口放在屏幕外面
        #   关掉网页引擎的"窗口被挡住就停下"（_setWindowOcclusionDetectionEnabled_）
        #   告诉 macOS 正在干活，别因为应用在后台就放慢它（beginActivityWithOptions，读完 endActivity）
        webview = make_webview(1200, 900, user_agent=self.user_agent)
        if webview.respondsToSelector_("_setWindowOcclusionDetectionEnabled:"):
            webview._setWindowOcclusionDetectionEnabled_(False)
        window = NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
            NSMakeRect(-20000, -20000, 1200, 900), NSWindowStyleMaskBorderless, NSBackingStoreBuffered, False
        )
        window.setReleasedWhenClosed_(False)
        window.setContentView_(webview)
        window.orderFrontRegardless()
        working = NSProcessInfo.processInfo().beginActivityWithOptions_reason_(0x00FFFFFF & ~(1 << 20), "读评论")
        load(webview, url)
        state = {"deadline": time.time() + self.OPENING, "done": False}

        def finish(timer, data):
            if state["done"]:
                return
            state["done"] = True
            timer.invalidate()
            webview.stopLoading()
            window.setContentView_(None)
            window.close()
            NSProcessInfo.processInfo().endActivity_(working)
            if future.set_running_or_notify_cancel():  # 已经取消了 → 返回 False，不放结果
                future.set_result(data)
            self.running -= 1
            self.next()

        def poll(timer):
            def got(result, _error):
                if state["done"]:
                    return
                data = json.loads(result) if result else {"state": "loading"}
                if data["state"] in ("done", "login"):
                    finish(timer, data)
                elif data["state"] == "reading":
                    state["deadline"] = time.time() + self.OPENING
                    if "comments" in data:
                        on_update(data)

            if future.cancelled():
                finish(timer, {})
            elif time.time() > state["deadline"]:
                finish(timer, {"state": "done", "error": f"帖子的网页 {self.OPENING} 秒都没反应"})
            else:
                webview.evaluateJavaScript_completionHandler_(self.script, got)

        every(0.5, poll)


class ClickTarget(NSObject):
    """菜单栏图标和右键菜单需要一个 Objective-C 对象来接收点击，这里转给 App。"""

    def clicked_(self, _sender):
        if NSApplication.sharedApplication().currentEvent().type() == NSEventTypeRightMouseUp:
            # 先查知乎登没登录（要从网页引擎里读 cookie，是异步的），查完再弹出菜单
            self.app.check_zhihu_login(self.app.show_menu)
        else:
            self.app.toggle()

    def openLibrary_(self, _sender):
        self.app.open_library()

    def openFolder_(self, _sender):
        server.LIBRARY.mkdir(parents=True, exist_ok=True)
        NSWorkspace.sharedWorkspace().openURL_(NSURL.fileURLWithPath_(str(server.LIBRARY)))

    def zhihuLogin_(self, _sender):
        self.app.show_after_login = False
        self.app.zhihu_login()

    def xhsLogin_(self, _sender):
        self.app.show_after_login = False
        self.app.xhs_login()

    def deepseekKey_(self, _sender):
        self.app.ask_deepseek_key()

    def autoSave_(self, _sender):
        # 开着 → 关掉；关着 → 开
        server.write_settings({"auto_save": not server.read_settings()["auto_save"]})


class App:
    def __init__(self):
        # 清掉网页引擎里存着的旧页面和旧脚本：应用更新以后，它可能还用旧版本的 common.js（收藏页空白、图标显示成 undefined）。
        # 只清这两种缓存，知乎的登录 cookie 不动
        WKWebsiteDataStore.defaultDataStore().removeDataOfTypes_modifiedSince_completionHandler_(
            {WKWebsiteDataTypeDiskCache, WKWebsiteDataTypeMemoryCache},
            NSDate.distantPast(),
            lambda: load(self.webview, BASE + "/"),  # 清完就把小窗口的页面加载好，第一次点图标时不用等
        )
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

        self.zhihu_logged_in = False  # 右键点图标时由 check_zhihu_login 更新

        # 小窗口：页面在应用启动时加载（见上面清缓存那里）；加载完时小窗口已经打开了 → 读一次剪贴板
        self.webview = make_webview(480, 680, handler=self.handler, on_finish=lambda _w: self.popover_ready())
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
        self.xhs_login_webview = None
        self.xhs_login_window = None
        self.show_after_login = False  # 登录窗口是从小窗口的登录按钮打开的 → True，登录成功后重新弹出小窗口

        self.zhihu = ZhihuReader()
        server.ZHIHU_FETCHER = self.zhihu.submit
        here = Path(__file__).resolve().parent
        self.comments = {
            "zhihu": CommentReader((here / "zhihu_comments.js").read_text()),
            "xhs": CommentReader((here / "xhs_comments.js").read_text(), user_agent=SAFARI),
        }
        server.COMMENT_READERS = {site: reader.submit for site, reader in self.comments.items()}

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
        if self.popover_loaded:  # 页面还没加载完 → 不读，等加载完时 popover_ready 读
            self.read_clipboard()

    def popover_ready(self):
        self.popover_loaded = True
        if self.popover.isShown():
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
            # 窗口默认 1100×760；屏幕放不下时缩到屏幕可用区域以内（四周各留 20 像素）
            visible = NSScreen.mainScreen().visibleFrame().size
            width, height = min(1100, visible.width - 40), min(760, visible.height - 40)
            self.library_webview = make_webview(width, height, handler=self.handler)
            self.library_window = make_window("收藏", width, height, self.library_webview)
            load(self.library_webview, BASE + "/library.html")
        else:
            self.library_webview.evaluateJavaScript_completionHandler_("window.reloadLibrary()", None)
        self.library_window.makeKeyAndOrderFront_(None)
        NSApplication.sharedApplication().activateIgnoringOtherApps_(True)

    # ---------- 右键菜单 ----------

    def show_menu(self):
        """右键菜单，每次弹出时重新生成，里面的"已登录""已设置"是当时的状态：
          打开主界面
          打开收藏文件夹             （在访达里打开 server.LIBRARY）
          ──
          知乎：已登录，点这里重新登录 / 未登录，点这里登录（点了都打开登录窗口）
          小红书：已登录（灰的，不能点） / 未登录，点这里登录（登录了才能读评论）
          DeepSeek API key：已设置 / 未设置（点了弹出输入框）
          ──
          读取后自动收藏到「未分类」  （前面打勾 = 开着；点一下开、再点一下关，存在 server.SETTINGS_FILE 里）
          ──
          退出
        """
        menu = NSMenu.alloc().init()
        groups = [
            [("打开主界面", "openLibrary:"), ("打开收藏文件夹", "openFolder:")],
            [
                ("知乎：已登录，点这里重新登录" if self.zhihu_logged_in else "知乎：未登录，点这里登录", "zhihuLogin:"),
                ("小红书：已登录", None) if server.read_settings()["xhs_login"] else ("小红书：未登录，点这里登录（读评论用）", "xhsLogin:"),
                ("DeepSeek API key：已设置" if deepseek_key() else "DeepSeek API key：未设置，点这里设置", "deepseekKey:"),
            ],
        ]
        for group in groups:
            for title, action in group:
                menu.addItemWithTitle_action_keyEquivalent_(title, action, "").setTarget_(self.click_target)
            menu.addItem_(NSMenuItem.separatorItem())
        auto = menu.addItemWithTitle_action_keyEquivalent_("读取后自动收藏到「未分类」", "autoSave:", "")
        auto.setTarget_(self.click_target)
        auto.setState_(1 if server.read_settings()["auto_save"] else 0)
        menu.addItem_(NSMenuItem.separatorItem())
        menu.addItemWithTitle_action_keyEquivalent_("退出", "terminate:", "q")
        self.current_menu = menu  # 自动测试截图后用它关掉菜单
        self.item.setMenu_(menu)
        self.item.button().performClick_(None)
        self.item.setMenu_(None)

    def check_zhihu_login(self, then):
        """从 macOS 网页引擎的 cookie 里找知乎的登录 cookie（名字叫 z_c0）：有 → 已登录。查完调用 then()。"""

        def got(cookies):
            self.zhihu_logged_in = any(c.name() == "z_c0" and "zhihu.com" in c.domain() for c in cookies or [])
            then()

        WKWebsiteDataStore.defaultDataStore().httpCookieStore().getAllCookies_(got)

    def ask_deepseek_key(self):
        """弹出输入框，让你粘贴 DeepSeek API key，存进钥匙串（服务名 xhs-ocr-deepseek，和 README 里终端命令存的是同一个）：
          粘贴了 key，点"保存"（或按回车） → 存进钥匙串（已经有的话覆盖）
          输入框留空，点"保存"（或按回车） → 什么都不改，已经存的 key 还在
          点"取消"（或按 Esc） → 什么都不改
          点"删除已存的 key"（已经存了 key 时才有这个按钮） → 删掉钥匙串里的 key（以后改用 macOS 自带的文字识别）
        """
        NSApplication.sharedApplication().activateIgnoringOtherApps_(True)
        alert = NSAlert.alloc().init()
        alert.setMessageText_("DeepSeek API key")
        saved = bool(deepseek_key())
        alert.setInformativeText_("粘贴你的 key。key 存进 macOS 的钥匙串，不会写进任何文件。" + ("\n已经存了一个 key；输入框留空点「保存」不会改它。" if saved else ""))
        alert.addButtonWithTitle_("保存")
        alert.addButtonWithTitle_("取消")
        if saved:
            alert.addButtonWithTitle_("删除已存的 key")
        field = NSSecureTextField.alloc().initWithFrame_(NSMakeRect(0, 0, 320, 24))
        alert.setAccessoryView_(field)
        alert.window().setInitialFirstResponder_(field)
        answer = alert.runModal()
        key = str(field.stringValue()).strip()
        if answer == NSAlertFirstButtonReturn and key:
            subprocess.run(["security", "add-generic-password", "-U", "-s", KEYCHAIN_SERVICE, "-a", "deepseek", "-w", key])
        elif answer == NSAlertFirstButtonReturn + 2:  # 第三个按钮"删除已存的 key"
            subprocess.run(["security", "delete-generic-password", "-s", KEYCHAIN_SERVICE], capture_output=True)

    # ---------- 登录知乎 ----------

    def zhihu_login(self):
        self.popover.performClose_(None)
        if self.login_window is None:
            self.login_webview = make_webview(480, 680, on_finish=self.login_page_loaded)
            self.login_window = make_window("登录知乎", 480, 680, self.login_webview)
        load(self.login_webview, "https://www.zhihu.com/signin?next=%2F")
        self.login_window.makeKeyAndOrderFront_(None)
        NSApplication.sharedApplication().activateIgnoringOtherApps_(True)

    def login_page_loaded(self, webview):
        """登录窗口每加载完一个页面调用一次：
        还在登录页 → 等你扫码
        跳到了知乎的其他页面 → 登录成功：关掉登录窗口，重新读取刚才要登录的内容（见 logged_in）
        """
        url = str(webview.URL().absoluteString()) if webview.URL() else ""
        if "zhihu.com" in url and "signin" not in url and "unhuman" not in url:
            self.zhihu_logged_in = True
            self.login_window.orderOut_(None)
            self.logged_in()

    def logged_in(self):
        """登录知乎或小红书成功、登录窗口关掉以后：
        小窗口和主界面都重新读一次刚才因为没登录而没读到的内容
        登录窗口是从小窗口的登录按钮打开的 → 重新弹出小窗口，看得到正在接着读
        从右键菜单或主界面打开的 → 不弹小窗口
        """
        for webview in (self.webview, self.library_webview):
            if webview is not None:
                webview.evaluateJavaScript_completionHandler_("window.loggedIn && window.loggedIn()", None)
        if self.show_after_login:
            self.show_after_login = False
            self.show()

    # ---------- 登录小红书 ----------

    def xhs_login(self):
        """打开小红书首页，你用小红书 App 扫二维码。窗口开着时每秒看一次登录了没有：
        还没登录，二维码没有自己弹出来（从国外的网络打开时是这样） → 替你点一次网页上的"登录"按钮，让它弹出来
        还没登录，二维码已经弹出来了 → 接着等
        登录了 → 关掉登录窗口，重新读取刚才那条笔记的评论（见 logged_in）
        你自己关掉了窗口 → 不再看
        """
        self.popover.performClose_(None)
        if self.xhs_login_window is None:
            self.xhs_login_webview = make_webview(1000, 720, user_agent=SAFARI)
            self.xhs_login_window = make_window("登录小红书", 1000, 720, self.xhs_login_webview)
        load(self.xhs_login_webview, "https://www.xiaohongshu.com/explore")
        already = self.xhs_login_window.isVisible()  # 窗口本来就开着 → 上次的定时器还在走，不再加一个
        self.xhs_login_window.makeKeyAndOrderFront_(None)
        NSApplication.sharedApplication().activateIgnoringOtherApps_(True)
        if already:
            return
        check = """(() => { const s = window.__INITIAL_STATE__, v = s && s.user && s.user.loggedIn;
            if (v && typeof v === "object" ? v._rawValue ?? v._value : v) return true;
            window.__waited = (window.__waited || 0) + 1;
            const b = document.querySelector("#login-btn, .login-btn");
            if (window.__waited === 4 && b && !document.querySelector(".login-container, .login-modal")) b.click();
            return false; })()"""

        def poll(timer):
            if not self.xhs_login_window.isVisible() and not self.xhs_login_window.isMiniaturized():
                timer.invalidate()
                return

            def got(logged_in, _error):
                if logged_in and timer.isValid():
                    timer.invalidate()
                    server.write_settings({"xhs_login": True})
                    self.xhs_login_window.orderOut_(None)
                    self.logged_in()

            self.xhs_login_webview.evaluateJavaScript_completionHandler_(check, got)

        every(1.0, poll)

    # ---------- 页面发来的消息 ----------

    def handle(self, message: dict):
        action = message.get("action")
        if action == "copy-text":
            copy_text(str(message["text"]))
        elif action == "copy-image":
            copy_image(str(message["src"]))
        elif action == "copy-rich":
            copy_rich([dict(b) for b in message["blocks"]])
        elif action == "open-library":
            self.open_library()
        elif action == "library-changed":
            if self.library_webview is not None:
                self.library_webview.evaluateJavaScript_completionHandler_("window.reloadLibrary && window.reloadLibrary()", None)
        elif action in ("zhihu-login", "xhs-login"):
            self.show_after_login = self.popover.isShown()  # 小窗口开着时才点得到它里面的按钮；开着主界面时小窗口是关着的
            self.zhihu_login() if action == "zhihu-login" else self.xhs_login()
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


def check_rich_clipboard(out: Path, name: str) -> dict:
    """自动测试用：看剪贴板里"复制全部图文"放进去的东西。
    返回剪贴板里有哪几种格式、网页格式里有几张图片、纯文字有多少字；
    再把带图片的富文本存成 out/name.rtfd，用 macOS 的快速查看生成一张预览图 out/name.rtfd.png，看粘贴出来是什么样
    """
    pasteboard = NSPasteboard.generalPasteboard()
    types = [str(t) for t in pasteboard.types() or []]
    page = pasteboard.stringForType_(NSPasteboardTypeHTML) or ""
    info = {"类型": types, "网页格式里的图片数": page.count("<img"), "纯文字字数": len(clipboard_text())}
    rtfd = pasteboard.dataForType_(NSPasteboardTypeRTFD)
    if rtfd is not None:
        rich = NSAttributedString.alloc().initWithRTFD_documentAttributes_(rtfd, None)[0]
        wrapper = rich.RTFDFileWrapperFromRange_documentAttributes_((0, rich.length()), {})
        target = out / f"{name}.rtfd"
        wrapper.writeToURL_options_originalContentsURL_error_(NSURL.fileURLWithPath_(str(target)), 0, None, None)
        subprocess.run(["qlmanage", "-t", "-s", "1000", "-o", str(out), str(target)], capture_output=True)
        info["富文本里的图片数"] = sum(1 for p in target.iterdir() if p.suffix == ".jpg") if target.exists() else 0
    return info


class SelfTest:
    """GitHub Actions 里自动测试，按顺序做三件事，每件都截图：
    1. 小红书：把链接放进剪贴板 → 打开小窗口 → 正文一出来就点"收藏"，检查收藏里马上有这条 → 等识别完 → 点"复制全部文字"、"复制全部图文"、右键点图片，检查剪贴板
    2. 知乎：打开"读取后自动收藏" → 把链接放进剪贴板 → 打开小窗口 → 等识别完 → 不点星星，检查已经自动收藏、正文里有图片位置的标记
    3. 主界面：打开，检查里面有刚才收藏的两条，逐屏截主界面窗口（知乎和小红书各几屏）；
       再多选这两条、新建文件夹"测试文件夹"，检查两条都进了这个文件夹
    4. 右键菜单：弹出来截图
    图片上的文字用哪种识别只记录（每张图片用的识别），不算进通过与否：DeepSeek 余额不足时会退回用 macOS 自带的文字识别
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
        yield from self.sleep(5)  # 和平时一样：应用已经开着，再点图标
        copy_text(self.xhs_link)
        began = time.time()
        self.app.show()
        # 正文一出来就点星星（这时图片和文字还没好），收藏里应该马上有这条帖子
        while time.time() - began < 60:
            if (yield from self.eval(W, "!!document.querySelector(\"button[title='收藏']\")")):
                break
            yield from self.sleep(0.2)
        R["几秒后显示正文"] = round(time.time() - began, 1)
        R["从输入链接到显示正文的秒数（页面自己量的）"] = yield from self.eval(W, "window.__readSeconds")
        clicked = time.time()
        yield from self.eval(W, "document.querySelector(\"button[title='收藏']\").click(); 1")
        while time.time() - clicked < 60 and not any(server.LIBRARY.glob("xhs-*/note.json")):
            yield
        R["点星星几秒后收藏里有这条"] = round(time.time() - clicked, 1)
        yield from self.sleep(1)
        R["点星星后的星星"] = yield from self.eval(W, "document.querySelector(\"button[title='取消收藏']\") ? '实心（已收藏）' : '空心'")
        R["小红书"] = yield from self.wait_state(300)
        R["几秒后文字全部识别完"] = round(time.time() - began, 1)
        R["小红书状态文字"] = yield from self.eval(W, "document.getElementById('status').textContent")
        yield from self.eval(W, "document.querySelector(\"button[title^='复制全部文字']\").click()")
        yield from self.sleep(1)
        R["复制全部文字"] = clipboard_text()[:300]
        yield from self.eval(W, "document.querySelector(\"button[title^='复制全部图文']\").click()")
        yield from self.sleep(3)
        R["小窗口复制全部图文"] = check_rich_clipboard(self.out, "13-复制全部图文-小红书")
        R["小红书图片数"] = yield from self.eval(W, "document.querySelectorAll('.pic img').length")
        # 右键点第一张图片（发一个 contextmenu 事件），应该直接把图片复制进剪贴板
        yield from self.eval(W, "document.querySelector('.pic img').dispatchEvent(new MouseEvent('contextmenu', {bubbles: true, cancelable: true})); 1")
        yield from self.sleep(1)
        R["复制图片后剪贴板里的类型"] = [str(t) for t in NSPasteboard.generalPasteboard().types() or []]
        yield from self.sleep(1)
        R["收藏文件夹"] = sorted(p.name for p in server.LIBRARY.iterdir()) if server.LIBRARY.exists() else []
        for path in server.LIBRARY.glob("xhs-*/note.json"):
            R["收藏里每张图片识别出的字数"] = [len(i["text"] or "") for i in json.loads(path.read_text())["images"]]
        yield from self.popover_top()
        self.screenshot("1-小红书-小窗口.png")

        # 2. 知乎：先打开"读取后自动收藏"，这条不点星星，应该自己收藏进"未分类"
        server.write_settings({"auto_save": True})
        copy_text(self.zhihu_link)
        self.app.show()
        R["知乎"] = yield from self.wait_state(400)
        R["知乎状态文字"] = yield from self.eval(W, "document.getElementById('status').textContent")
        R["知乎全部文字的前 300 字"] = (yield from self.eval(W, "window.allText ? window.allText().slice(0, 300) : ''")) or ""
        yield from self.popover_top()
        self.screenshot("2-知乎-小窗口.png")
        R["知乎星星"] = yield from self.eval(W, "document.querySelector(\"button[title='取消收藏']\") ? '实心（已收藏）' : '空心'")
        yield from self.sleep(3)
        waited = time.time()  # 评论在后台读，最多等 2 分钟
        while time.time() - waited < 120 and (yield from self.eval(W, "window.__commentsState")) == "reading":
            yield from self.sleep(1)
        R["知乎评论读了几秒"] = round(time.time() - waited, 1)
        R["知乎自动收藏了"] = any(server.LIBRARY.glob("zhihu-*/note.json"))
        for path in server.LIBRARY.glob("zhihu-*/note.json"):
            record = json.loads(path.read_text())
            R["知乎正文里的图片标记数"] = record["desc"].count("[[图片")
            R["知乎评论"] = {
                "知乎显示的总数": record.get("comments_total"),
                "读到的评论数": len(record.get("comments", [])),
                "读到的回复数": sum(len(c["replies"]) for c in record.get("comments", [])),
                "出错": record.get("comments_error"),
                "第一条": (record.get("comments") or [None])[0],
            }

        # 3. 主界面：只截主界面窗口本身（screencapture -l 窗口编号），原尺寸，一屏一张
        self.app.open_library()
        yield from self.sleep(4)
        L = self.app.library_webview
        R["主界面里的收藏数"] = yield from self.eval(L, "window.__libraryCount")
        # 主界面开着时，在小窗口里取消收藏、再收藏（小窗口里现在是知乎那条），主界面的列表应该自己跟着变
        counts = []
        for title in ("取消收藏", "收藏"):
            yield from self.eval(W, f"document.querySelector(\"button[title='{title}']\").click(); 1")
            yield from self.sleep(2)
            counts.append((yield from self.eval(L, "document.querySelectorAll('#toc li a').length")))
        R["主界面开着时取消收藏、再收藏后列表里的条数"] = counts
        # 每一屏：(先在主界面里执行的脚本, 截图文件名)；按来源点左边列表里的那一条（列表里的小字以"知乎"或"小红书"开头）
        top = "[...document.querySelectorAll('#toc li a')].find(a => a.querySelector('span').textContent.startsWith('{}')).click(); window.scrollTo(0, 0)"
        to_figure = "document.querySelectorAll('figure')[{}].scrollIntoView(); window.scrollBy(0, -70)"
        screens = [
            (top.format("知乎"), "3-主界面-知乎-开头.png"),
            (to_figure.format(0), "4-主界面-知乎-第1张图在原文里的位置.png"),
            ("const d = document.querySelector('figure details'); d.open = true; d.closest('figure').scrollIntoView(); window.scrollBy(0, -70)", "5-主界面-知乎-展开图上的文字.png"),
            (to_figure.format(3), "6-主界面-知乎-往下.png"),
            ("(document.querySelector('.comments') || document.body).scrollIntoView(); window.scrollBy(0, -70)", "6b-主界面-知乎-评论.png"),
            (top.format("小红书"), "7-主界面-小红书-开头.png"),
            (to_figure.format(1), "8-主界面-小红书-图片和图上的文字.png"),
            (to_figure.format(2), "9-主界面-小红书-第3张图.png"),
            (to_figure.format(4), "10-主界面-小红书-往下.png"),
        ]
        for script, name in screens:
            yield from self.eval(L, script + "; 1")
            yield from self.sleep(2)
            subprocess.run(["screencapture", "-x", "-o", "-l", str(self.app.library_window.windowNumber()), str(self.out / name)])

        # 主界面里点"复制全部图文"（现在显示的是最后一屏的小红书）
        yield from self.eval(L, "document.querySelector(\"button[title^='复制全部图文']\").click(); 1")
        yield from self.sleep(3)
        R["主界面复制全部图文"] = check_rich_clipboard(self.out, "14-复制全部图文-主界面")

        # 文件夹：点"多选"，选上列表里的两条，点"用选中的 2 条新建文件夹"，输"测试文件夹"按回车
        yield from self.eval(L, "document.getElementById('selectBtn').click(); document.querySelectorAll('#toc li a').forEach(a => a.click()); 1")
        yield from self.sleep(1)
        yield from self.eval(L, "document.querySelector('#folders li.add').click(); 1")
        yield from self.sleep(1)
        yield from self.eval(L, "const i = document.querySelector('#folders input'); i.value = '测试文件夹'; i.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter'})); 1")
        yield from self.sleep(2)
        yield from self.eval(L, "[...document.querySelectorAll('#folders li')].find(li => li.textContent.includes('测试文件夹')).click(); 1")
        yield from self.sleep(2)
        subprocess.run(["screencapture", "-x", "-o", "-l", str(self.app.library_window.windowNumber()), str(self.out / "12-主界面-文件夹.png")])
        R["文件夹"] = server.read_folders()

        # 4. 右键菜单：弹出后 1.5 秒截屏，再关掉菜单。
        # 菜单弹出时程序在菜单自己的循环里，普通的定时器不走，所以截屏用一个在所有模式下都走的定时器（NSRunLoopCommonModes）
        self.app.library_window.orderOut_(None)

        def shoot_menu(_timer):
            subprocess.run(["screencapture", "-x", str(self.out / "11-右键菜单.png")])
            R["右键菜单"] = [str(i.title()) for i in self.app.current_menu.itemArray() if not i.isSeparatorItem()]
            self.app.current_menu.cancelTracking()

        timer = NSTimer.timerWithTimeInterval_repeats_block_(1.5, False, shoot_menu)
        NSRunLoop.currentRunLoop().addTimer_forMode_(timer, NSRunLoopCommonModes)
        self.app.check_zhihu_login(self.app.show_menu)
        yield from self.sleep(3)

    def finish(self):
        R = self.result
        R["每张图片用的识别"] = server.ENGINES_USED
        ok = (
            R.get("小红书") == "done"
            and len(R.get("复制全部文字", "")) > 10
            and any("tiff" in t or "png" in t for t in R.get("复制图片后剪贴板里的类型", []))
            and R.get("点星星几秒后收藏里有这条", 60) < 3
            and R.get("点星星后的星星", "").startswith("实心")
            and R.get("主界面开着时取消收藏、再收藏后列表里的条数") == [1, 2]
            and any(name.startswith("xhs-") for name in R.get("收藏文件夹", []))
            and all(R.get("收藏里每张图片识别出的字数", [0]))
            and R.get("知乎") == "done"
            and len(R.get("知乎全部文字的前 300 字", "")) > 50
            and (R.get("知乎正文里的图片标记数") or 0) > 0
            and R.get("知乎自动收藏了")
            # 测试机没登录知乎，评论接口会拒绝；读到了评论，或者明确提示要登录，都算对
            and (R.get("知乎评论", {}).get("读到的评论数", 0) > 0 or "登录" in (R.get("知乎评论", {}).get("出错") or ""))
            and (R.get("主界面里的收藏数") or 0) >= 2
            and R.get("小窗口复制全部图文", {}).get("富文本里的图片数") == R.get("小红书图片数")
            and R.get("小窗口复制全部图文", {}).get("网页格式里的图片数") == R.get("小红书图片数")
            and (R.get("主界面复制全部图文", {}).get("富文本里的图片数") or 0) > 0
            and len(R.get("文件夹", {}).get("of", {})) == 2
            and len(R.get("右键菜单", [])) == 7
        )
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
    if "--selftest" in sys.argv:
        import logging

        logging.basicConfig(level=logging.INFO)  # 自动测试时把 DeepSeek 的原始返回也打印出来
        i = sys.argv.index("--selftest")
        SelfTest(app, sys.argv[i + 1], sys.argv[i + 2], sys.argv[i + 3]).start()
    AppHelper.runEventLoop()
