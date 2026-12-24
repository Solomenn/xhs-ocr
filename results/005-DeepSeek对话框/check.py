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
