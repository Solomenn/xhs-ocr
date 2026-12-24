# 检查右键菜单里"DeepSeek API key"弹出的对话框（xhs_ocr/menubar.py 的 App.ask_deepseek_key）：
# 005 那次 check.py 放在 $OUT 里，python 找不到仓库里的 xhs_ocr；这次用 PYTHONPATH 指向仓库根目录
#   按钮有哪些；空着点"保存"、填了 key 点"保存"、点"删除已存的 key"三种情况各会不会去改钥匙串
# 不真的弹框等人点：把 NSAlert 换成一个子类，runModal 时截一张对话框的图，再返回要模拟点的那个按钮；
# 也不真的改钥匙串：把 subprocess.run 换成只记下命令
cat > "$OUT/check.py" <<'PY'
import os, subprocess, sys
from AppKit import NSAlert, NSApplication, NSAlertFirstButtonReturn
from xhs_ocr import menubar
OUT = os.environ["OUT"]
NSApplication.sharedApplication()
calls = []
menubar.subprocess = type("S", (), {"run": staticmethod(lambda cmd, **k: calls.append(cmd[1]))})
menubar.deepseek_key = lambda: "sk-已经存了"
plan = {}
class FakeAlert(NSAlert):
    def runModal(self):
        self.layout()
        w = self.window(); w.orderFront_(None)
        self.accessoryView().setStringValue_(plan["field"])
        subprocess.run(["screencapture", "-x", "-o", "-l", str(w.windowNumber()), f"{OUT}/{plan['name']}.png"])
        print(plan["name"], "按钮：", [str(b.title()) for b in self.buttons()])
        w.orderOut_(None)
        return NSAlertFirstButtonReturn + plan["button"]
menubar.NSAlert = FakeAlert
app = menubar.App.__new__(menubar.App)
for name, field, button in [("空着点保存", "", 0), ("填了key点保存", "sk-new", 0), ("点删除已存的key", "", 2), ("点取消", "sk-new", 1)]:
    plan.update(name=name, field=field, button=button)
    calls.clear()
    menubar.App.ask_deepseek_key(app)
    print("  去改钥匙串的命令：", calls or "没有")
PY
PYTHONPATH="$PWD" uv run python "$OUT/check.py"
