"""在 GitHub Actions 的 Mac 上把整条流程跑一遍：

1. 识别文字：生成一张写着中文的图片，交给 xhs_ocr.ocr.read_text，检查认出了这些字
2. 读取笔记：对已经启动的本机服务 POST /api/note，检查拿到了正文和图片
3. 页面：用浏览器打开页面、粘贴链接，等文字全部识别完后截图

运行：PYTHONPATH=. uv run --with playwright python tests/e2e.py "小红书链接" 输出文件夹
"""

import json
import sys
import urllib.request
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from xhs_ocr.ocr import read_text

BASE = "http://127.0.0.1:5577"
FONTS = [
    "/System/Library/Fonts/Hiragino Sans GB.ttc",
    "/System/Library/Fonts/STHeiti Medium.ttc",
    "/System/Library/Fonts/PingFang.ttc",
    "/Library/Fonts/Arial Unicode.ttf",
]


def check_ocr(out: Path):
    font_path = next(p for p in FONTS if Path(p).exists())
    image = Image.new("RGB", (900, 300), "white")
    draw = ImageDraw.Draw(image)
    font = ImageFont.truetype(font_path, 56)
    draw.text((40, 60), "女生悄悄变美的习惯", fill="black", font=font)
    draw.text((40, 160), "Hello 小红书 2026", fill="black", font=font)
    image.save(out / "ocr-sample.png")
    buffer = BytesIO()
    image.save(buffer, "PNG")
    text = read_text(buffer.getvalue())
    print("[识别文字]", repr(text))
    assert "变美" in text and "小红书" in text, text


def check_note(link: str, out: Path):
    request = urllib.request.Request(
        f"{BASE}/api/note",
        data=json.dumps({"link": link}).encode(),
        headers={"Content-Type": "application/json"},
    )
    note = json.load(urllib.request.urlopen(request, timeout=120))
    print("[读取笔记]", json.dumps({k: v for k, v in note.items() if k != "images"}, ensure_ascii=False))
    print("[图片数]", len(note["images"]))
    assert note["title"] or note["desc"], note
    assert note["images"], note
    texts = []
    for i in range(len(note["images"])):
        d = json.load(urllib.request.urlopen(f"{BASE}/api/ocr/{note['id']}/{i}", timeout=120))
        print(f"[第 {i + 1} 张图片的文字]", repr(d["text"][:200]))
        texts.append(d["text"])
    (out / "note.json").write_text(json.dumps(note | {"ocr": texts}, ensure_ascii=False, indent=2))
    assert any(texts), "所有图片都没有识别出文字"


def check_page(link: str, out: Path):
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1280, "height": 900})
        page.context.grant_permissions(["clipboard-read", "clipboard-write"], origin=BASE)
        page.goto(BASE)
        page.screenshot(path=out / "page-empty.png")
        page.fill("#link", link)
        page.press("#link", "Enter")
        page.wait_for_selector("text=文字已识别完", timeout=180_000)
        page.screenshot(path=out / "page-result.png", full_page=True)
        # 点"复制全部文字"，检查剪贴板里有正文
        page.click("button[title^='复制全部文字']")
        copied = page.evaluate("navigator.clipboard.readText()")
        print("[复制全部文字]", repr(copied[:200]))
        assert len(copied) > 10
        browser.close()


if __name__ == "__main__":
    link, out = sys.argv[1], Path(sys.argv[2])
    out.mkdir(parents=True, exist_ok=True)
    check_ocr(out)
    check_note(link, out)
    check_page(link, out)
    print("全部通过")
