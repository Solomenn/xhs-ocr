"""在 GitHub Actions 的 Linux 机器上测服务器模式（python -m xhs_ocr --server-only），按顺序：

1. 小红书笔记：POST /api/note，逐张 GET /api/ocr，检查每张图片都识别出了文字，再收藏
2. 知乎专栏文章：同上
3. 知乎回答：没登录，应该返回 401 并提示要登录
4. 主界面 GET /api/library：应该有上面收藏的两条
5. 用 iPhone 的屏幕尺寸（390×844，WebKit，就是 Safari 用的网页引擎）打开页面截图：
   提取页（用 /?link= 打开，和快捷指令一样）、主界面、主界面的 ☰ 目录、扫码登录页

运行前要先启动服务。运行：uv run python tests/server_e2e.py 小红书链接 知乎专栏文章链接 知乎回答链接 输出文件夹
结果写进 输出文件夹/server_e2e.json，全部通过时退出码是 0。
"""

import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

BASE = "http://127.0.0.1:5577"
xhs_link, article_link, answer_link, out = sys.argv[1:5]
out = Path(out)
out.mkdir(parents=True, exist_ok=True)
R = {}


def call(method, path, body=None, timeout=300):
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(BASE + path, data=data, method=method, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, json.load(response)
    except urllib.error.HTTPError as error:
        return error.code, json.load(error)


def read_and_save(name, link):
    status, note = call("POST", "/api/note", {"link": link})
    if status != 200:
        R[name] = {"状态码": status, "返回": note}
        return
    texts = [call("GET", f"/api/ocr/{note['id']}/{i}")[1]["text"] for i in range(len(note["images"]))]
    call("POST", f"/api/library/{note['id']}")
    R[name] = {
        "帖子 ID": note["id"],
        "标题": note["title"],
        "作者": note["author"],
        "正文字数": len(note["desc"]),
        "图片数": len(note["images"]),
        "每张图片识别出的字数": [len(t) for t in texts],
    }


read_and_save("小红书", xhs_link)
read_and_save("知乎专栏文章", article_link)
status, body = call("POST", "/api/note", {"link": answer_link})
R["知乎回答（没登录）"] = {"状态码": status, "返回": body}
status, library = call("GET", "/api/library")
R["主界面里的收藏"] = [n["id"] for n in library]

# 用 iPhone 的屏幕尺寸截图
from playwright.sync_api import sync_playwright  # noqa: E402

with sync_playwright() as p:
    browser = p.webkit.launch()
    phone = browser.new_context(**p.devices["iPhone 15"])
    page = phone.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))

    page.goto(BASE + "/?link=" + urllib.parse.quote(xhs_link, safe=""))
    time.sleep(1.5)
    page.screenshot(path=out / "iphone-1-提取中.png")
    page.wait_for_function("window.__state === 'done' || window.__state === 'error'", timeout=300_000)
    R["iPhone 提取页最后的状态"] = page.evaluate("document.getElementById('status').textContent")
    page.screenshot(path=out / "iphone-2-提取完.png")
    page.evaluate("window.scrollTo(0, 420)")
    time.sleep(1)
    page.screenshot(path=out / "iphone-3-往下滚.png")

    page.click("button[title^='打开主界面']")
    page.wait_for_url("**/library.html")
    time.sleep(2)
    page.screenshot(path=out / "iphone-4-主界面.png")
    page.click("#menu")
    time.sleep(1)
    page.screenshot(path=out / "iphone-5-主界面目录.png")

    page.goto(BASE + "/zhihu/login")
    time.sleep(8)
    page.screenshot(path=out / "iphone-6-扫码登录页（应在电脑上打开）.png")
    R["页面上的脚本错误"] = errors
    browser.close()

ok = (
    R["小红书"].get("图片数", 0) > 0
    and all(R["小红书"]["每张图片识别出的字数"])
    and R["知乎专栏文章"].get("图片数", 0) > 0
    and all(R["知乎专栏文章"]["每张图片识别出的字数"])
    and R["知乎回答（没登录）"]["状态码"] == 401
    and len(R["主界面里的收藏"]) == 2
    and "识别完" in R["iPhone 提取页最后的状态"]
    and not R["页面上的脚本错误"]
)
R["结论"] = "通过" if ok else "失败"
(out / "server_e2e.json").write_text(json.dumps(R, ensure_ascii=False, indent=2))
print(json.dumps(R, ensure_ascii=False, indent=2))
sys.exit(0 if ok else 1)
