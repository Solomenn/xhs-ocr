# 检查评论读取器（xhs_ocr/menubar.py 的 CommentReader）在真的 Mac 网页引擎里能不能用，代码在 comments 分支：
#   1. 假小红书笔记（要滚动才给下一批评论）：窗口在屏幕外时能不能滚动、能不能读全
#   2. 假知乎回答：能不能读全
#   3. 真的知乎文章：能不能读到
#   4. 小红书登录窗口：截图看有没有二维码
#   5. 整条流程的自动测试 SelfTest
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
PY
PYTHONPATH="$PWD" uv run python "$OUT/check.py"
echo "检查脚本退出码 $?"
uv run python -m xhs_ocr --selftest "https://xhslink.com/o/Ab6jVYsCN1m" "https://zhuanlan.zhihu.com/p/28852607" "$OUT/selftest"
echo "SelfTest 退出码 $?"
