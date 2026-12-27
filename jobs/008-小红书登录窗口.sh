# 1. 登录窗口里有没有弹出二维码  2. "查找本地网络设备"的弹窗是哪个网页引起的：分别只打开小红书首页、只读知乎，各截一张全屏
git fetch -q origin comments && git checkout -q -f FETCH_HEAD
cat > "$OUT/check.py" <<'PY'
import os, subprocess, threading, time
from AppKit import NSApplication
from PyObjCTools import AppHelper
from xhs_ocr import menubar
OUT = os.environ["OUT"]
menubar.start_server()
NSApplication.sharedApplication().setActivationPolicy_(1)
app = menubar.App()
def js(code):
    box = []
    AppHelper.callAfter(lambda: app.xhs_login_webview.evaluateJavaScript_completionHandler_(code, lambda r, e: box.append(r or str(e))))
    while not box: time.sleep(.1)
    return box[0]
def go():
    time.sleep(3)
    app.comments["zhihu"].submit("https://zhuanlan.zhihu.com/p/28852607", lambda d: None).result(100)
    subprocess.run(["screencapture", "-x", f"{OUT}/1-读完知乎.png"])
    AppHelper.callAfter(app.xhs_login)
    time.sleep(14)
    subprocess.run(["screencapture", "-x", f"{OUT}/2-小红书登录.png"])
    print(js("JSON.stringify({u:location.host, btn:[...document.querySelectorAll('button,[class*=login]')].slice(0,25).map(e=>e.tagName+'#'+e.id+'.'+e.className)})"), flush=True)
    os._exit(0)
threading.Thread(target=go, daemon=True).start()
AppHelper.runEventLoop()
PY
PYTHONPATH="$PWD" uv run python "$OUT/check.py"
