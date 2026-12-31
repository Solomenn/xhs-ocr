# 1. 两个网页服务互相同步的测试  2. 真的菜单栏程序：在输入框里填服务器地址和密码，看两边的收藏合没合在一起
export WORK="$(mktemp -d)"
export XHS_OCR_LIBRARY="$WORK/mac"
cat > "$WORK/t.py" <<'PY'
import json, os, subprocess, sys, time
from pathlib import Path
sys.path.insert(0, os.getcwd())
W, OUT = Path(os.environ["WORK"]), Path(os.environ["OUT"])
def add(lib, i, title):
    from PIL import Image
    d = lib / i; d.mkdir(parents=True)
    Image.new("RGB", (900, 1200), (210, 225, 205)).save(d / "0.jpg")
    (d / "note.json").write_text(json.dumps(dict(id=i, source="xhs", link="x", title=title, desc="正文", tags="", author="测试", type="图文", saved_at="2026-12-31 10:00", images=[dict(file="0.jpg", text="图上的字")]), ensure_ascii=False))
add(W / "mac", "xhs-mac", "Mac 上收藏的"); add(W / "server", "xhs-phone", "iPhone 上收藏的")
env = os.environ | {"XHS_OCR_LIBRARY": str(W / "server"), "XHS_OCR_PASSWORD": "right-pass"}
srv = subprocess.Popen([sys.executable, "-c", "import uvicorn; from xhs_ocr import server; uvicorn.run(server.app, port=5602, log_level='warning')"], env=env)
time.sleep(8)
from xhs_ocr import menubar as m, sync
from AppKit import NSApplication, NSEvent, NSRunLoop, NSRunLoopCommonModes, NSTimer
sync.EVERY = 2
m.start_server()
a = NSApplication.sharedApplication(); a.setActivationPolicy_(1); a.setMainMenu_(m.main_menu())
app = m.App()
R = {}
def shot(n): subprocess.run(["screencapture", "-x", str(OUT / n)])
def later(s, f):
    t = NSTimer.timerWithTimeInterval_repeats_block_(s, False, lambda _t: (f(), None)[1]); NSRunLoop.currentRunLoop().addTimer_forMode_(t, NSRunLoopCommonModes)
def fill(url, pw, button, name):
    al = app.sync_alert; box = al.accessoryView().subviews()
    R[name + "-框里的说明"] = str(al.informativeText()); R[name + "-按钮"] = [str(b.title()) for b in al.buttons()]; R[name + "-地址框里原来的字"] = str(box[0].stringValue())
    if url is not None: box[0].setStringValue_(url)
    if pw is not None: box[1].setStringValue_(pw)
    def go():
        shot(name + ".png"); al.buttons()[button].performClick_(None)
        # 真的点鼠标会有后续事件，让弹框的循环往下走；这里补一个空事件
        a.postEvent_atStart_(NSEvent.otherEventWithType_location_modifierFlags_timestamp_windowNumber_context_subtype_data1_data2_(15, (0, 0), 0, 0, 0, None, 0, 0, 0), False)
    later(.5, go)
ids = lambda l: sorted(p.parent.name for p in (W / l).glob("*/note.json"))
def s0(): R["菜单-设置前"] = app.sync_title(); app.open_library()
def s1(): later(1.5, lambda: fill("http://127.0.0.1:5602/", "wrong", 0, "1-第一次填，密码填错")); app.ask_sync()
def s2(): R["密码错时菜单"] = app.sync_title(); fill(None, "right-pass", 0, "2-密码不对时又弹出")
def s3():
    R["菜单-同步后"] = app.sync_title(); R["Mac"] = ids("mac"); R["服务器"] = ids("server")
    app.library_webview.evaluateJavaScript_completionHandler_("document.querySelectorAll('#toc li a').length", lambda r, e: R.__setitem__("主界面列表条数", r))
    def menu():
        shot("3-右键菜单.png"); app.current_menu.cancelTracking()
    later(1.5, menu); app.show_menu()
def s4(): later(1.5, lambda: fill(None, None, 2, "4-停止同步")); app.ask_sync()
def s5():
    R["菜单-停止后"] = app.sync_title(); R["停止后 Mac"] = ids("mac"); R["停止后服务器"] = ids("server")
    ok = R["Mac"] == R["服务器"] == R["停止后 Mac"] == R["停止后服务器"] == ["xhs-mac", "xhs-phone"] and R.get("主界面列表条数") == 2 and "已同步" in R["菜单-同步后"] and "未设置" in R["菜单-停止后"] and R["密码错时菜单"].endswith("密码不对")
    R["结论"] = "通过" if ok else "失败"
    print(json.dumps(R, ensure_ascii=False, indent=1), flush=True); srv.kill(); os._exit(0 if ok else 1)
later(4, s0); later(8, s1); later(18, s2); later(28, s3); later(35, s4); later(42, s5)
later(120, lambda: (print("超时", R, flush=True), srv.kill(), os._exit(2)))
m.AppHelper.runEventLoop()
PY
uv run python "$WORK/t.py"
