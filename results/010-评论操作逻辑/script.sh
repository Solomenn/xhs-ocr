# 1. 取消读评论 → 看不见的窗口关掉、位置让出来  2. 从小窗口点登录 → 登录成功（假装）→ 小窗口重新弹出；从右键菜单登录 → 不弹  3. SelfTest
git fetch -q origin comments && git checkout -q -f FETCH_HEAD
cat > "$OUT/check.py" <<'PY'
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
def main(f):
    box = []
    AppHelper.callAfter(lambda: box.append(f()))
    while not box: time.sleep(.05)
    return box[0]
def go():
    time.sleep(4)
    R = app.comments["xhs"]
    U = f"http://127.0.0.1:5601/explore/{M.NOTE}"
    seen = {i: 0 for i in range(4)}
    def up(i):
        def f(d): seen[i] += 1
        return f
    fs = [R.submit(U, up(i)) for i in range(4)]
    time.sleep(6)
    print("开始 4 个，在读", R.running, "排队", len(R.queue), "谁有进度", seen, flush=True)
    fs[0].cancel(); fs[2].cancel(); time.sleep(6)
    print("取消第 0、2 个，在读", R.running, "排队", len(R.queue), "谁有进度", seen, flush=True)
    fs[1].cancel(); fs[3].cancel(); time.sleep(2)
    print("全部取消，在读", R.running, "排队", len(R.queue), flush=True)
    for start in ("小窗口", "右键菜单"):
        if start == "小窗口":
            main(app.show); time.sleep(1)
            main(lambda: app.handle({"action": "xhs-login"}))
        else:
            main(lambda: app.popover.performClose_(None)); time.sleep(1)
            main(lambda: app.click_target.xhsLogin_(None))
        time.sleep(8)
        print(start, "点登录后：登录窗口开着", main(app.xhs_login_window.isVisible), "小窗口开着", main(app.popover.isShown), flush=True)
        main(lambda: app.xhs_login_webview.evaluateJavaScript_completionHandler_("window.__INITIAL_STATE__ = {user: {loggedIn: true}}; 1", None))
        time.sleep(4)
        print(start, "登录成功后：登录窗口开着", main(app.xhs_login_window.isVisible), "小窗口开着", main(app.popover.isShown), flush=True)
        subprocess.run(["screencapture", "-x", f"{OUT}/{start}.png"])
    os._exit(0)
threading.Thread(target=go, daemon=True).start()
AppHelper.runEventLoop()
PY
PYTHONPATH="$PWD" uv run python "$OUT/check.py"
echo "检查脚本退出码 $?"
uv run python -m xhs_ocr --selftest "https://xhslink.com/o/Ab6jVYsCN1m" "https://zhuanlan.zhihu.com/p/28852607" "$OUT/selftest" | grep -E '结论|读到的|出错|总数'
