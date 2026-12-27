import os, subprocess, sys, threading, time
from AppKit import NSApplication
from PyObjCTools import AppHelper
from xhs_ocr import menubar
OUT = os.environ["OUT"]
menubar.start_server()
NSApplication.sharedApplication().setActivationPolicy_(1)
app = menubar.App()
def shot(n): subprocess.run(["screencapture", "-x", f"{OUT}/{n}.png"]); print(n, time.strftime("%T"), flush=True)
def go():
    time.sleep(8); shot("1-只启动")
    app.comments["zhihu"].submit("https://zhuanlan.zhihu.com/p/28852607", lambda d: None).result(100)
    time.sleep(3); shot("2-读完知乎")
    print(app.comments["xhs"].submit("https://www.xiaohongshu.com/explore/6aa647da000000002a026238", lambda d: None).result(100), flush=True)
    time.sleep(5); shot("3-读小红书")
    os._exit(0)
threading.Thread(target=go, daemon=True).start()
AppHelper.runEventLoop()
