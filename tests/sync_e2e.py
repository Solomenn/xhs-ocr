"""测 Mac 和服务器之间的收藏同步（xhs_ocr/sync.py），不联网，Linux 和 Mac 上都能跑：
在本机同时开两个网页服务，一个当服务器（有密码），一个当 Mac（设置了服务器地址），各用各的收藏文件夹；
按顺序改动其中一边，等另一边变成一样，再检查结果。
运行：uv run python tests/sync_e2e.py
"""

import hashlib
import hmac
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from io import BytesIO
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
WORK = Path(tempfile.mkdtemp())
MAC, SERVER = WORK / "mac", WORK / "server"
MAC_PORT, SERVER_PORT, PASSWORD = 5601, 5602, "test-password-123"
SERVER_URL = f"http://127.0.0.1:{SERVER_PORT}"
COOKIE = "xhs_ocr_login=" + hmac.new(PASSWORD.encode(), b"xhs-ocr-login", hashlib.sha256).hexdigest()
opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
START = "import uvicorn; from xhs_ocr import server, sync; sync.EVERY = 1; uvicorn.run(server.app, port={}, log_level='warning')"


def call(port, method, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}", data=data, method=method, headers={"Content-Type": "application/json", "Cookie": COOKIE}
    )
    with opener.open(request, timeout=20) as response:
        return json.load(response)


def start(port, library, **env):
    base = {k: v for k, v in os.environ.items() if not k.lower().endswith("_proxy") and not k.startswith("XHS_OCR")}
    process = subprocess.Popen([sys.executable, "-c", START.format(port)], cwd=ROOT, env=base | {"XHS_OCR_LIBRARY": str(library)} | env)
    for _ in range(100):
        try:
            opener.open(f"http://127.0.0.1:{port}/icon.png", timeout=2)
            return process
        except OSError:
            time.sleep(0.2)
    raise SystemExit("服务没起来")


def add(library, note_id, saved_at="2026-12-30 10:00", text="图上的字", images=2):
    """直接在收藏文件夹里放一条帖子，图片是随便画的。"""
    folder = library / note_id
    folder.mkdir(parents=True, exist_ok=True)
    for i in range(images):
        buffer = BytesIO()
        Image.new("RGB", (600, 800), (200 - 40 * i, 120 + 40 * i, 160)).save(buffer, "JPEG")
        (folder / f"{i}.jpg").write_bytes(buffer.getvalue())
    record = {
        "id": note_id, "source": "xhs", "link": "https://www.xiaohongshu.com/explore/1", "title": f"测试帖子 {note_id[4:]}",
        "desc": "这是正文。", "tags": "", "author": "测试作者", "type": "图文", "saved_at": saved_at,
        "images": [{"file": f"{i}.jpg", "text": f"{text} {i + 1}"} for i in range(images)],
    }  # fmt: skip
    (folder / "note.json").write_text(json.dumps(record, ensure_ascii=False, indent=2))


def files(library):
    """收藏文件夹里每条帖子的每个文件的内容。"""
    return {str(p.relative_to(library)): p.read_bytes() for p in library.glob("*/*")}


def ids(library):
    return sorted(p.parent.name for p in library.glob("*/note.json"))


def state(library):
    folders = library / "folders.json"
    order = library / "order.json"
    return (
        files(library),
        json.loads(folders.read_text()) if folders.exists() else {"folders": [], "of": {}},
        json.loads(order.read_text()) if order.exists() else [],
    )


def check(name, condition, seconds=15):
    """等到两边完全一样并且 condition() 成立；seconds 秒还不行就算失败。"""
    end = time.time() + seconds
    while time.time() < end:
        try:
            if state(MAC) == state(SERVER) and condition():
                print("通过 ", name, flush=True)
                return
        except (FileNotFoundError, ValueError):
            pass  # 正好在写这个文件
        time.sleep(0.2)
    print("失败 ", name, "\n  Mac:", ids(MAC), state(MAC)[1:], "\n  服务器:", ids(SERVER), state(SERVER)[1:], flush=True)
    raise SystemExit(1)


def read(library, note_id):
    return json.loads((library / note_id / "note.json").read_text())


processes = []
try:
    add(MAC, "xhs-a"), add(MAC, "xhs-b"), add(SERVER, "xhs-c")
    (MAC / "folders.json").write_text(json.dumps({"folders": ["学习"], "of": {"xhs-a": "学习"}}, ensure_ascii=False))
    (SERVER / "folders.json").write_text(json.dumps({"folders": ["穿搭"], "of": {"xhs-c": "穿搭"}}, ensure_ascii=False))
    (MAC / "sync.json").write_text(json.dumps({"url": SERVER_URL}))
    server_process = start(SERVER_PORT, SERVER, XHS_OCR_PASSWORD=PASSWORD)
    mac_process = start(MAC_PORT, MAC, XHS_OCR_SYNC_PASSWORD=PASSWORD)
    processes += [server_process, mac_process]

    check("第一次同步：两边原有的帖子和文件夹合在一起", lambda: ids(MAC) == ["xhs-a", "xhs-b", "xhs-c"]
          and state(MAC)[1] == {"folders": ["学习", "穿搭"], "of": {"xhs-a": "学习", "xhs-c": "穿搭"}})
    add(SERVER, "xhs-d")
    check("iPhone 上新收藏 → Mac 上出现", lambda: "xhs-d" in ids(MAC))
    add(MAC, "xhs-e")
    check("Mac 上新收藏 → iPhone 上出现", lambda: "xhs-e" in ids(SERVER))
    call(SERVER_PORT, "DELETE", "/api/library/xhs-a")
    check("iPhone 上取消收藏 → Mac 上也取消", lambda: "xhs-a" not in ids(MAC))
    call(MAC_PORT, "DELETE", "/api/library/xhs-b")
    check("Mac 上取消收藏 → iPhone 上也取消", lambda: "xhs-b" not in ids(SERVER))
    call(MAC_PORT, "POST", "/api/folders/rename", {"old": "穿搭", "new": "衣服"})
    check("Mac 上给文件夹改名", lambda: state(SERVER)[1] == {"folders": ["学习", "衣服"], "of": {"xhs-c": "衣服"}})
    call(SERVER_PORT, "POST", "/api/folders/move", {"ids": ["xhs-d"], "folder": "学习"})
    check("iPhone 上移到文件夹", lambda: state(MAC)[1]["of"] == {"xhs-c": "衣服", "xhs-d": "学习"})
    call(SERVER_PORT, "DELETE", "/api/folders/%E8%A1%A3%E6%9C%8D")
    check("iPhone 上删掉文件夹，帖子还在", lambda: state(MAC)[1] == {"folders": ["学习"], "of": {"xhs-d": "学习"}} and "xhs-c" in ids(MAC))
    call(MAC_PORT, "POST", "/api/library-order", {"ids": ["xhs-e", "xhs-c", "xhs-d"]})
    check("Mac 上手动排序", lambda: state(SERVER)[2] == ["xhs-e", "xhs-c", "xhs-d"])
    add(SERVER, "xhs-c", text="重新识别的字")
    check("iPhone 上补了图上的文字 → Mac 上更新", lambda: read(MAC, "xhs-c")["images"][0]["text"] == "重新识别的字 1")

    line = lambda text: {"id": text, "at": "b0", "start": 0, "end": len(text), "text": text}
    call(SERVER_PORT, "POST", "/api/marks/xhs-d", {"marks": [line("这是")]})
    check("iPhone 上高亮 → Mac 上也有", lambda: read(MAC, "xhs-d")["marks"] == [line("这是")])
    call(MAC_PORT, "POST", "/api/marks/xhs-d", {"marks": []})
    check("Mac 上取消高亮 → iPhone 上也取消", lambda: read(SERVER, "xhs-d")["marks"] == [])

    # 断网：关掉服务器，两边各改各的，再打开服务器
    server_process.terminate(), server_process.wait()
    time.sleep(2)
    call(MAC_PORT, "DELETE", "/api/library/xhs-c")
    add(MAC, "xhs-f"), add(SERVER, "xhs-g")
    add(MAC, "xhs-e", saved_at="2026-12-30 11:00", text="Mac"), add(SERVER, "xhs-e", saved_at="2026-12-30 12:00", text="iPhone")
    for library, text in ((MAC, "这是"), (SERVER, "正文")):
        (library / "xhs-d" / "note.json").write_text(json.dumps(read(library, "xhs-d") | {"marks": [line(text)]}, ensure_ascii=False))
    time.sleep(2)
    server_process = start(SERVER_PORT, SERVER, XHS_OCR_PASSWORD=PASSWORD)
    processes.append(server_process)
    check("断网时两边各改各的，连上后对上", lambda: ids(MAC) == ["xhs-d", "xhs-e", "xhs-f", "xhs-g"]
          and read(MAC, "xhs-e")["images"][0]["text"] == "iPhone 1")

    check("断网时两边各有高亮，连上后两条都在", lambda: {m["text"] for m in read(MAC, "xhs-d")["marks"]} == {"这是", "正文"})

    # note.json 写坏了：另一边的不能跟着删
    good = (MAC / "xhs-f" / "note.json").read_bytes()
    (MAC / "xhs-f" / "note.json").write_bytes(b"{")
    time.sleep(4)
    assert "xhs-f" in ids(SERVER) and read(SERVER, "xhs-f")
    (MAC / "xhs-f" / "note.json").write_bytes(good)
    check("Mac 上一条 note.json 坏了，服务器上的没被删", lambda: "xhs-f" in ids(SERVER))

    # 服务器重装：收藏文件夹空了，Mac 上的不能跟着删，要重新传上去
    server_process.terminate(), server_process.wait()
    shutil.rmtree(SERVER)
    SERVER.mkdir()
    server_process = start(SERVER_PORT, SERVER, XHS_OCR_PASSWORD=PASSWORD)
    processes.append(server_process)
    check("服务器重装后，Mac 把收藏全部重新传上去", lambda: ids(SERVER) == ["xhs-d", "xhs-e", "xhs-f", "xhs-g"])

    # 密码不对：什么都不变
    mac_process.terminate(), mac_process.wait()
    mac_process = start(MAC_PORT, MAC, XHS_OCR_SYNC_PASSWORD="wrong")
    processes.append(mac_process)
    add(MAC, "xhs-h")
    time.sleep(3)
    assert "xhs-h" not in ids(SERVER) and len(ids(MAC)) == 5
    print("通过  密码不对时两边都不动")
    print("结论：通过")
finally:
    for process in processes:
        process.kill()
    shutil.rmtree(WORK, ignore_errors=True)
