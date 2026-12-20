"""菜单栏图标：点一下弹出一个小窗口，窗口里显示的就是 xhs_ocr/static/index.html 这个页面。

点图标时，如果剪贴板里是一条新的小红书链接（和上次读过的不一样），
就把它填进页面的输入框并开始提取。
页面上的复制按钮通过 webkit.messageHandlers.copy 把要复制的东西交给这里，
这里写进 macOS 的剪贴板（NSPasteboard）。
右键点图标弹出菜单，里面只有"退出"。
"""

import json
import os
import re
import socket
import subprocess
import sys
import threading
import time
from io import BytesIO
from pathlib import Path

import objc
import uvicorn
from AppKit import (
    NSApplication,
    NSApplicationActivationPolicyAccessory,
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
)
from Foundation import NSData, NSMakeRect, NSMakeSize, NSObject, NSTimer, NSURL, NSURLRequest
from PIL import Image
from WebKit import WKWebView, WKWebViewConfiguration

from . import server

HOST = "127.0.0.1"
PORT = 5577
WIDTH, HEIGHT = 480, 680
LINK = re.compile(r"xhslink\.com|xiaohongshu\.com|rednote\.com")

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


def copy_text(text: str):
    pasteboard = NSPasteboard.generalPasteboard()
    pasteboard.clearContents()
    pasteboard.setString_forType_(text, NSPasteboardTypeString)


def copy_image(src: str):
    """src 是页面里图片的地址，例如 /img/6971a639000000002103c9f1/0；从 server.IMAGES 里取出这张图片写进剪贴板。"""
    _, _, note_id, index = src.split("/")
    content, _ = server.IMAGES[note_id][int(index)]
    # 统一转成 PNG 再交给 NSImage，粘贴到微信、备忘录等 app 里都能识别
    buffer = BytesIO()
    Image.open(BytesIO(content)).save(buffer, "PNG")
    png = buffer.getvalue()
    image = NSImage.alloc().initWithData_(NSData.dataWithBytes_length_(png, len(png)))
    pasteboard = NSPasteboard.generalPasteboard()
    pasteboard.clearContents()
    pasteboard.writeObjects_([image])


class CopyHandler(NSObject, protocols=[WKScriptMessageHandler]):
    """页面调用 webkit.messageHandlers.copy.postMessage({text: ...}) 或 ({image: 图片地址}) 时，这里收到。"""

    def userContentController_didReceiveScriptMessage_(self, _controller, message):
        body = message.body()
        if body.get("text") is not None:
            copy_text(str(body["text"]))
        elif body.get("image"):
            copy_image(str(body["image"]))


class App(NSObject, protocols=[WKNavigationDelegate]):
    def init(self):
        self = objc.super(App, self).init()
        self.last_link = ""
        self.loaded = False

        # 菜单栏图标
        self.item = NSStatusBar.systemStatusBar().statusItemWithLength_(NSVariableStatusItemLength)
        button = self.item.button()
        icon = NSImage.imageWithSystemSymbolName_accessibilityDescription_("text.viewfinder", "小红书图文提取")
        icon.setTemplate_(True)
        button.setImage_(icon)
        button.setTarget_(self)
        button.setAction_("clicked:")
        button.sendActionOn_(NSEventMaskLeftMouseUp | NSEventMaskRightMouseUp)

        # 右键菜单
        self.menu = NSMenu.alloc().init()
        self.menu.addItemWithTitle_action_keyEquivalent_("退出", "terminate:", "q")

        # 弹出的小窗口，里面放一个网页视图
        config = WKWebViewConfiguration.alloc().init()
        self.copy_handler = CopyHandler.alloc().init()
        config.userContentController().addScriptMessageHandler_name_(self.copy_handler, "copy")
        self.webview = WKWebView.alloc().initWithFrame_configuration_(NSMakeRect(0, 0, WIDTH, HEIGHT), config)
        self.webview.setNavigationDelegate_(self)
        controller = NSViewController.alloc().init()
        controller.setView_(self.webview)
        self.popover = NSPopover.alloc().init()
        self.popover.setContentSize_(NSMakeSize(WIDTH, HEIGHT))
        self.popover.setBehavior_(NSPopoverBehaviorTransient)
        self.popover.setContentViewController_(controller)
        return self

    def clicked_(self, _sender):
        if NSApplication.sharedApplication().currentEvent().type() == NSEventTypeRightMouseUp:
            self.item.setMenu_(self.menu)
            self.item.button().performClick_(None)
            self.item.setMenu_(None)
        elif self.popover.isShown():
            self.popover.performClose_(None)
        else:
            self.show()

    def show(self):
        button = self.item.button()
        self.popover.showRelativeToRect_ofView_preferredEdge_(button.bounds(), button, NSMinYEdge)
        NSApplication.sharedApplication().activateIgnoringOtherApps_(True)
        if not self.loaded:
            self.loaded = True
            url = NSURL.URLWithString_(f"http://{HOST}:{PORT}/")
            # 页面加载完后，WebKit 调用下面的 webView_didFinishNavigation_，在那里读剪贴板
            self.webview.loadRequest_(NSURLRequest.requestWithURL_(url))
        else:
            self.readClipboard_(None)

    def webView_didFinishNavigation_(self, _webview, _navigation):
        self.readClipboard_(None)

    def readClipboard_(self, _timer):
        """剪贴板里是一条新的小红书链接 → 填进页面并开始提取；不是链接，或者和上次一样 → 什么都不做。"""
        text = NSPasteboard.generalPasteboard().stringForType_(NSPasteboardTypeString) or ""
        if LINK.search(text) and text != self.last_link:
            self.last_link = text
            self.webview.evaluateJavaScript_completionHandler_(f"window.fromClipboard({json.dumps(text)})", None)


def edit_menu():
    """给程序装一个"编辑"菜单。菜单栏程序默认没有它，没有它的话在输入框里按 ⌘V、⌘C、⌘A 都没反应。"""
    main = NSMenu.alloc().init()
    holder = NSMenuItem.alloc().init()
    main.addItem_(holder)
    edit = NSMenu.alloc().initWithTitle_("编辑")
    for title, action, key in [
        ("剪切", "cut:", "x"),
        ("拷贝", "copy:", "c"),
        ("粘贴", "paste:", "v"),
        ("全选", "selectAll:", "a"),
    ]:
        edit.addItemWithTitle_action_keyEquivalent_(title, action, key)
    holder.setSubmenu_(edit)
    return main


class SelfTest(NSObject):
    """GitHub Actions 里用：把测试链接放进剪贴板 → 打开小窗口 → 等文字识别完 → 点复制按钮检查剪贴板 → 截屏 → 退出。"""

    def initWithApp_link_out_(self, app, link, out):
        self = objc.super(SelfTest, self).init()
        self.app, self.link, self.out = app, link, Path(out)
        self.out.mkdir(parents=True, exist_ok=True)
        self.started = time.time()
        self.step = "wait"
        self.result = {}
        return self

    def start(self):
        copy_text(self.link)
        self.app.show()
        NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(1.0, self, "tick:", None, True)

    def tick_(self, timer):
        if time.time() - self.started > 240:
            subprocess.run(["screencapture", "-x", str(self.out / "menubar.png")])
            self.finishTimer_verdict_(timer, "超时")
            return
        if self.step == "wait":
            self.app.webview.evaluateJavaScript_completionHandler_(
                "document.getElementById('status').textContent",
                lambda status, _error: self.onStatus_(status),
            )
        elif self.step == "copied_text":
            self.result["复制全部文字"] = NSPasteboard.generalPasteboard().stringForType_(NSPasteboardTypeString) or ""
            self.app.webview.evaluateJavaScript_completionHandler_(
                "document.querySelector(\"button[title='复制图片']\").click()", None
            )
            self.step = "copied_image"
        elif self.step == "copied_image":
            types = NSPasteboard.generalPasteboard().types() or []
            self.result["复制图片后剪贴板里的类型"] = [str(t) for t in types]
            # 测试机上没有人点过图标，程序不在前台，小窗口可能已经自己关了；截图前重新打开，等一秒再截
            self.result["截图前小窗口是否开着"] = bool(self.app.popover.isShown())
            if not self.app.popover.isShown():
                self.app.show()
            self.shoot_at = time.time() + 3
            self.step = "shoot_top"
        elif self.step == "shoot_top" and time.time() >= self.shoot_at:
            # 先截一张小窗口最上面（输入框、正文卡片）
            subprocess.run(["screencapture", "-x", str(self.out / "menubar-top.png")])
            # 往下滚一点，让截图里能看到第一张图片和它下面识别出的文字；再等 3 秒让页面画完
            self.app.webview.evaluateJavaScript_completionHandler_("window.scrollTo(0, 260)", None)
            self.shoot_at = time.time() + 3
            self.step = "shoot"
        elif self.step == "shoot" and time.time() >= self.shoot_at:
            subprocess.run(["screencapture", "-x", str(self.out / "menubar.png")])
            self.result["每张图片用的识别"] = server.ENGINES_USED
            ok = len(self.result["复制全部文字"]) > 10 and any("tiff" in t or "png" in t for t in self.result["复制图片后剪贴板里的类型"])
            # 设置了 DEEPSEEK_API_KEY 时，每张图片都应该是 DeepSeek 识别的
            if os.environ.get("DEEPSEEK_API_KEY"):
                ok = ok and set(server.ENGINES_USED) == {"deepseek"}
            self.finishTimer_verdict_(timer, "通过" if ok else "失败")

    def onStatus_(self, status):
        self.result["状态"] = str(status)
        if status and ("识别完" in status or "失败" in status or "没能" in status):
            self.app.webview.evaluateJavaScript_completionHandler_(
                "document.querySelector(\"button[title^='复制全部文字']\").click()", None
            )
            self.step = "copied_text"

    def finishTimer_verdict_(self, timer, verdict):
        timer.invalidate()
        self.result["结论"] = verdict
        (self.out / "selftest.json").write_text(json.dumps(self.result, ensure_ascii=False, indent=2))
        print(json.dumps(self.result, ensure_ascii=False, indent=2), flush=True)
        os._exit(0 if verdict == "通过" else 1)


def main():
    if port_open():
        print("已经在运行了：点菜单栏里的图标打开。")
        return
    start_server()
    application = NSApplication.sharedApplication()
    application.setActivationPolicy_(NSApplicationActivationPolicyAccessory)  # 不在程序坞里显示图标
    application.setMainMenu_(edit_menu())
    app = App.alloc().init()
    if "--selftest" in sys.argv:
        i = sys.argv.index("--selftest")
        test = SelfTest.alloc().initWithApp_link_out_(app, sys.argv[i + 1], sys.argv[i + 2])
        test.start()
    application.run()
