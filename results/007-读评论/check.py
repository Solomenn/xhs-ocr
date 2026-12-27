import os, subprocess, sys, threading, time
sys.path.insert(0, "tests")
import comments_mock as M
from AppKit import NSApplication
from PyObjCTools import AppHelper
from xhs_ocr import menubar, server
OUT = os.environ["OUT"]
threading.Thread(target=M.serve(5601).serve_forever, daemon=True).start()
menubar.start_server()
NSApplication.sharedApplication().setActivationPolicy_(1)
app = menubar.App()
def go():
    time.sleep(3)
    for name, site, url, want in [
        ("假小红书", "xhs", f"http://127.0.0.1:5601/explore/{M.NOTE}", M.XHS_TOTAL),
        ("假小红书没登录", "xhs", f"http://127.0.0.1:5601/explore/{M.NOTE}?nologin", 0),
        ("假知乎", "zhihu", "http://127.0.0.1:5601/answer/1", M.ZHIHU_TOTAL),
        ("真知乎文章", "zhihu", "https://zhuanlan.zhihu.com/p/28852607", "约 66"),
    ]:
        began, seen = time.time(), []
        r = app.comments[site].submit(url, lambda d: seen.append(server.count_comments(d["comments"]))).result(300)
        print(name, r["state"], "读到", server.count_comments(r.get("comments") or []), "应有", want, "错误", r.get("error"), "秒", round(time.time() - began, 1), "过程", seen[:12], flush=True)
    AppHelper.callAfter(app.xhs_login)
    time.sleep(12)
    AppHelper.callAfter(lambda: (subprocess.run(["screencapture", "-x", "-o", "-l", str(app.xhs_login_window.windowNumber()), f"{OUT}/小红书登录窗口.png"]), print("登录窗口地址", app.xhs_login_webview.URL().absoluteString(), flush=True)) and None)
    time.sleep(4)
    os._exit(0)
threading.Thread(target=go, daemon=True).start()
AppHelper.runEventLoop()
