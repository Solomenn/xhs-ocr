"""收藏同步：让 Mac 上的收藏和服务器上的收藏（iPhone 用的那一份）保持一样。

谁来做：Mac 上的程序每隔 EVERY 秒、以及 Mac 上的收藏有变动时，连一次服务器，比较两边，把不一样的地方补齐（sync_once）。
        服务器自己不主动连 Mac，只提供下面这些地址；Mac 没开时，iPhone 照常使用，Mac 开了再补上。

服务器提供的地址（和别的地址一样要登录）：
GET    /api/sync                      这一份收藏现在的样子：每条帖子的校验值、图片文件的大小、文件夹、手动排的顺序
GET    /api/sync/note/{id}            这条帖子的 note.json 原文
PUT    /api/sync/image/{id}/{文件名}  存一张图片
PUT    /api/sync/note/{id}            存 note.json（图片都存好以后才存它，所以中途断网不会留下缺图的帖子）
DELETE /api/sync/note/{id}            取消收藏这条帖子
PUT    /api/sync/layout               存文件夹和手动排的顺序

怎么分清"这边新收藏的"和"那边取消收藏的"：Mac 记着上一次同步完时两边的样子（SYNC_FILE 里的 notes）。
一条帖子只在一边有时：
  上次同步时两边都没有           → 有的这边新收藏的 → 复制到另一边
  上次同步时两边都有，内容没改过 → 没有的那边取消收藏了 → 有的这边也取消收藏
  上次同步时两边都有，内容改过   → 有的这边又重新收藏了 → 复制到另一边
例子：iPhone 上收藏了一条 → 服务器上有、Mac 上没有、上次也没有 → Mac 下载它
      Mac 上取消收藏一条   → 服务器上有、Mac 上没有、上次两边都有 → 服务器上也取消收藏

SYNC_FILE 里存的东西：
  {"url": "https://xhs.example.com",   ← 服务器的地址
   "library_id": "...",                ← 服务器上那份收藏的编号；服务器重装后编号会变，这时不看上次的记录，
                                          两边的帖子合在一起，不会因为新服务器是空的就把 Mac 上的收藏删掉
   "notes": {帖子 ID: 校验值}, "folders": [...], "of": {...}, "order": [...]}   ← 上一次同步完时的样子
服务器的网页密码存在 macOS 的钥匙串里（服务名 xhs-ocr-sync），不写进文件。
"""

import asyncio
import hashlib
import json
import os
import re
import time
import uuid

from curl_cffi.requests import AsyncSession
from fastapi import HTTPException, Request, Response
from pydantic import BaseModel

from . import server
from .ocr import read_keychain

EVERY = 30  # 秒
SYNC_FILE = server.LIBRARY / "sync.json"
LIBRARY_ID_FILE = server.LIBRARY / "library-id"
SYNC_KEYCHAIN = "xhs-ocr-sync"

# 同步进行到哪了，Mac 右键菜单里显示（xhs_ocr/menubar.py 的 sync_title）：
#   state 是 "off"      → 没设置服务器地址（默认）
#   state 是 "waiting"  → 刚设置好，还没连上
#   state 是 "syncing"  → 连上了，正在传，text 是传到第几条，例如 "3/20"
#   state 是 "ok"       → 两边一样了，text 是几点同步完的，例如 "14:02"
#   state 是 "error"    → 没同步成，text 是原因
STATUS = {"state": "off", "text": ""}
# 同步改动了这台 Mac 上的收藏时调用它；xhs_ocr/menubar.py 把它设成"更新主界面的列表"
ON_CHANGED = None

LOOP: asyncio.AbstractEventLoop | None = None  # 网页服务的事件循环，run 开始时存进来
WAKE: asyncio.Event | None = None  # 设上以后，run 不等满 EVERY 秒，马上同步一次


class SyncError(Exception):
    """没同步成，内容是给用户看的原因。"""


# ---------- 这一份收藏现在的样子 ----------


def digest(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def note_state(note_id: str) -> dict | None:
    """一条帖子的样子；没收藏 → None。note.json 坏了，或者这条还在后台补图片和文字 → {"busy": True}，这次先不同步它。"""
    folder = server.library_dir(note_id)
    try:
        content = (folder / "note.json").read_bytes()
    except FileNotFoundError:
        return None
    if any(task.get_name() == note_id for task in server.SAVES):
        return {"busy": True}
    try:
        record = json.loads(content)
    except ValueError:
        return {"busy": True}
    names = [image["file"] for image in record["images"] if image["file"]]
    return {
        "hash": digest(content),
        "saved_at": record["saved_at"],
        "texts": sum(image["text"] is not None for image in record["images"]),
        "files": {name: (folder / name).stat().st_size for name in names if (folder / name).exists()},
    }


def layout() -> dict:
    return server.read_folders() | {"order": server.read_order()}


def snapshot() -> dict:
    ids = [path.parent.name for path in server.LIBRARY.glob("*/note.json")]
    return {"notes": {i: state for i in ids if (state := note_state(i))}, "layout": layout()}


def same_hash(note_id: str, expected: str) -> bool:
    """这条帖子现在的校验值是不是 expected；expected 是空字符串 → 看它是不是没有收藏。"""
    state = note_state(note_id)
    return state is None if not expected else bool(state) and state.get("hash") == expected


# ---------- 服务器提供的地址 ----------


@server.app.get("/api/sync")
async def get_sync():
    server.LIBRARY.mkdir(parents=True, exist_ok=True)
    if not LIBRARY_ID_FILE.exists():
        LIBRARY_ID_FILE.write_text(uuid.uuid4().hex)
    return snapshot() | {"library_id": LIBRARY_ID_FILE.read_text()}


@server.app.get("/api/sync/note/{note_id}")
async def get_sync_note(note_id: str):
    path = server.library_dir(note_id) / "note.json"
    if not path.exists():
        raise HTTPException(404, "没有收藏这条帖子")
    return Response(path.read_bytes(), media_type="application/json")


@server.app.put("/api/sync/image/{note_id}/{name}")
async def put_sync_image(note_id: str, name: str, request: Request):
    if not re.fullmatch(r"\d+\.[a-z]+", name):
        raise HTTPException(400, "文件名不对")
    content = await request.body()
    server.library_dir(note_id).mkdir(parents=True, exist_ok=True)
    (server.library_dir(note_id) / name).write_bytes(content)
    return {"saved": True}


# expect：Mac 比较两边时，服务器上这条帖子的校验值（空字符串 = 当时没有这条）。
#   和现在的一样 → 照常执行
#   不一样，说明这几秒里 iPhone 又改了它 → 返回 409，什么都不改，Mac 下一次重新比较
@server.app.put("/api/sync/note/{note_id}")
async def put_sync_note(note_id: str, request: Request, expect: str = ""):
    content = await request.body()
    try:
        valid = json.loads(content)["id"] == note_id
    except (ValueError, KeyError, TypeError):
        valid = False
    if not valid:
        raise HTTPException(400, "note.json 的内容不对")
    if not same_hash(note_id, expect):
        raise HTTPException(409, "这条帖子刚刚变了")
    server.library_dir(note_id).mkdir(parents=True, exist_ok=True)
    (server.library_dir(note_id) / "note.json").write_bytes(content)
    return {"saved": True}


@server.app.delete("/api/sync/note/{note_id}")
async def delete_sync_note(note_id: str, expect: str = ""):
    if not same_hash(note_id, expect):
        raise HTTPException(409, "这条帖子刚刚变了")
    return await server.unsave(note_id)


class Layout(BaseModel):
    folders: list[str]
    of: dict[str, str]
    order: list[str]


@server.app.put("/api/sync/layout")
async def put_sync_layout(request: Layout):
    write_layout(request.model_dump())
    return {"saved": True}


def write_layout(new: dict) -> None:
    server.write_folders({"folders": new["folders"], "of": new["of"]})
    server.ORDER_FILE.write_text(json.dumps(new["order"], ensure_ascii=False))


# ---------- 设置（Mac 上）----------


def read_config() -> dict:
    try:
        return json.loads(SYNC_FILE.read_text())
    except (FileNotFoundError, ValueError):
        return {}


def write_config(config: dict) -> None:
    server.LIBRARY.mkdir(parents=True, exist_ok=True)
    SYNC_FILE.write_text(json.dumps(config, ensure_ascii=False, indent=2))


def set_url(url: str) -> None:
    """设置服务器地址，马上同步一次；url 是空字符串 → 停止同步，两边的收藏都不动。
    地址前面没写 https://，或者写成了 http:// → 换成 https://，免得密码不加密就发出去（自动测试用的 127.0.0.1 除外）
    地址后面的 / 和路径 → 去掉
    """
    url = url.strip()
    if not url:
        SYNC_FILE.unlink(missing_ok=True)
        STATUS.update(state="off", text="")
        return
    if not url.startswith("http://127.0.0.1"):
        url = "https://" + url.split("://")[-1]
    url = "/".join(url.split("/")[:3])
    if url != read_config().get("url"):
        write_config({"url": url})
    STATUS.update(state="waiting", text="")
    wake()


def sync_password() -> str:
    """服务器的网页密码：先看环境变量 XHS_OCR_SYNC_PASSWORD（自动测试用），再看钥匙串。"""
    return os.environ.get("XHS_OCR_SYNC_PASSWORD") or read_keychain(SYNC_KEYCHAIN)


def wake() -> None:
    """让 run 马上同步一次。菜单栏在主线程、网页服务在另一个线程，所以用 call_soon_threadsafe。"""
    if LOOP is not None and not LOOP.is_closed():
        LOOP.call_soon_threadsafe(WAKE.set)


# ---------- 同步 ----------


class Remote:
    """连服务器用：每个请求都带上登录 cookie，出错时抛出 SyncError，写明原因。"""

    def __init__(self, session: AsyncSession, url: str, password: str):
        self.session, self.url = session, url
        self.headers = {"Cookie": f"{server.LOGIN_COOKIE}={server.login_token(password)}"}

    async def __call__(self, method: str, path: str, **kwargs):
        headers = self.headers | kwargs.pop("headers", {})
        try:
            response = await self.session.request(
                method, self.url + path, headers=headers, timeout=60, allow_redirects=False, **kwargs
            )
        except Exception as error:
            raise SyncError("连不上服务器") from error
        if response.status_code == 401:
            raise SyncError("密码不对")
        if response.status_code == 404 and path == "/api/sync":
            raise SyncError("服务器上的程序要更新")
        if response.status_code != 409 and response.status_code != 200:
            raise SyncError(f"服务器出错（HTTP {response.status_code}）")
        return response


async def upload(remote: Remote, note_id: str, theirs: dict | None) -> str | None:
    """把 Mac 上的这条帖子传到服务器：先传服务器上没有的图片，再传 note.json。返回传上去的校验值；两边有一边刚变了 → None。"""
    folder = server.library_dir(note_id)
    mine = note_state(note_id)
    if not mine or mine.get("busy"):
        return None
    content = (folder / "note.json").read_bytes()
    there = theirs["files"] if theirs else {}
    for name, size in mine["files"].items():
        if there.get(name) != size:
            await remote("PUT", f"/api/sync/image/{note_id}/{name}", data=(folder / name).read_bytes())
    expect = theirs["hash"] if theirs else ""
    response = await remote(
        "PUT", f"/api/sync/note/{note_id}?expect={expect}", data=content, headers={"Content-Type": "application/json"}
    )
    return digest(content) if response.ok else None


async def download(remote: Remote, note_id: str, theirs: dict, mine: dict | None) -> str | None:
    """把服务器上的这条帖子存到 Mac：图片和 note.json 全部下载完再一起写。返回存下来的校验值；两边有一边刚变了 → None。"""
    content = (await remote("GET", f"/api/sync/note/{note_id}")).content
    if digest(content) != theirs["hash"]:
        return None
    here = mine["files"] if mine else {}
    images = {
        name: (await remote("GET", f"/lib/{note_id}/{name}")).content
        for name, size in theirs["files"].items()
        if here.get(name) != size
    }
    if not same_hash(note_id, mine["hash"] if mine else ""):
        return None
    folder = server.library_dir(note_id)
    folder.mkdir(parents=True, exist_ok=True)
    for name, image in images.items():
        (folder / name).write_bytes(image)
    (folder / "note.json").write_bytes(content)
    return digest(content)


def merge_layout(mine: dict, theirs: dict, last: dict) -> dict:
    """合并两边的文件夹和顺序，last 是上一次同步完时的样子。
    文件夹：两边都有 → 留下；只有一边有 → 上次没有（新建的）就留下，上次有（另一边删掉或改名了）就不要
    帖子在哪个文件夹：Mac 上改过 → 用 Mac 的；没改过 → 用服务器的；那个文件夹已经不在了 → "未分类"
    手动排的顺序：Mac 上改过 → 用 Mac 的；没改过 → 用服务器的
    """
    old = set(last["folders"])
    folders = [f for f in mine["folders"] if f in theirs["folders"] or f not in old]
    folders += [f for f in theirs["folders"] if f not in mine["folders"] and f not in old]
    of = {}
    for note_id in mine["of"].keys() | theirs["of"].keys():
        here = mine["of"].get(note_id)
        name = here if here != last["of"].get(note_id) else theirs["of"].get(note_id)
        if name in folders:
            of[note_id] = name
    order = mine["order"] if mine["order"] != last["order"] else theirs["order"]
    return {"folders": folders, "of": of, "order": order}


async def all_marks(remote: Remote, note_id: str) -> list[dict]:
    """这条帖子两边的划线合在一起（一样的只留一份）。"""
    theirs = (await remote("GET", f"/api/sync/note/{note_id}")).json()
    marks = list((server.saved_record(note_id) or {}).get("marks", []))
    return marks + [m for m in theirs.get("marks", []) if m not in marks]


def add_marks(note_id: str, marks: list[dict] | None) -> None:
    """把合在一起的划线写进 Mac 上的这条帖子；marks 是 None（不是两边都改过），或者和现在的一样 → 不动。"""
    record = server.saved_record(note_id)
    if marks and record and record.get("marks", []) != marks:
        server.write_record(note_id, record | {"marks": marks})


async def sync_once(session: AsyncSession) -> bool:
    """同步一次，返回 Mac 上的收藏有没有因此变动。"""
    config = read_config()
    remote = Remote(session, config["url"], await asyncio.to_thread(sync_password))
    try:
        there = (await remote("GET", "/api/sync")).json()
    except ValueError as error:  # 返回的不是 JSON：这个网址上是别的网站
        raise SyncError("这个网址上不是图文提取") from error
    if config.get("library_id") != there["library_id"]:  # 第一次同步，或者服务器重装过
        config = {"url": config["url"], "library_id": there["library_id"]}
    last = config.setdefault("notes", {})
    here = snapshot()
    changed = False

    todo = []
    for note_id in sorted(here["notes"].keys() | there["notes"].keys() | last.keys()):
        mine, theirs, before = here["notes"].get(note_id), there["notes"].get(note_id), last.get(note_id)
        if (mine and mine.get("busy")) or (theirs and theirs.get("busy")):
            continue
        if not mine and not theirs:
            del last[note_id]
        elif mine and theirs and mine["hash"] == theirs["hash"]:
            last[note_id] = mine["hash"]
        else:
            todo.append((note_id, mine, theirs, before))

    try:
        for n, (note_id, mine, theirs, before) in enumerate(todo, 1):
            STATUS.update(state="syncing", text=f"{n}/{len(todo)}")
            both = None
            if mine and theirs:
                # 两边都有但不一样：只有一边改过 → 用改过的那边；两边都改过 → 用后收藏的，同时收藏的用识别出文字多的
                if theirs["hash"] == before:
                    use_mine = True
                elif mine["hash"] == before:
                    use_mine = False
                else:
                    use_mine = (mine["saved_at"], mine["texts"]) >= (theirs["saved_at"], theirs["texts"])
                    both = await all_marks(remote, note_id)  # 两边各划了线 → 两边的划线都留下
                action = "upload" if use_mine else "download"
            elif mine:
                action = "delete here" if mine["hash"] == before else "upload"
            else:
                action = "delete there" if theirs["hash"] == before else "download"

            if action == "upload":
                add_marks(note_id, both)
                if result := await upload(remote, note_id, theirs):
                    last[note_id] = result
            elif action == "download":
                if result := await download(remote, note_id, theirs, mine):
                    last[note_id] = result
                    add_marks(note_id, both)  # 比服务器上多了划线的话，下一次同步传上去
                    changed = True
            elif action == "delete here":
                if same_hash(note_id, mine["hash"]):
                    await server.unsave(note_id)
                    del last[note_id]
                    changed = True
            elif same_hash(note_id, ""):
                if (await remote("DELETE", f"/api/sync/note/{note_id}?expect={theirs['hash']}")).ok:
                    del last[note_id]

        # 文件夹和顺序：传帖子可能花了几分钟，这时重新问一次服务器再合并
        theirs = (await remote("GET", "/api/sync")).json()["layout"] if todo else there["layout"]
        mine = layout()
        merged = merge_layout(mine, theirs, {"folders": [], "of": {}, "order": []} | config)
        if merged != mine:
            write_layout(merged)
            changed = True
        if merged != theirs:
            await remote("PUT", "/api/sync/layout", json=merged)
        config |= merged
    finally:
        # 中途断网时，已经传完的帖子也记下来；同步途中用户换了地址或停止了同步 → 不写
        if read_config().get("url") == config["url"]:
            write_config(config)
        if changed and ON_CHANGED:
            ON_CHANGED()
    return changed


async def run():
    """网页服务启动时开始，一直运行（xhs_ocr/server.py 的 lifespan）：
    没设置服务器地址（服务器自己就是这样） → 什么都不做，等设置好
    设置了 → 同步一次，然后等 EVERY 秒，或者等到 wake() 被调用，再同步下一次
    """
    global LOOP, WAKE
    LOOP, WAKE = asyncio.get_running_loop(), asyncio.Event()
    async with AsyncSession() as session:
        while True:
            WAKE.clear()
            if url := read_config().get("url"):
                try:
                    await sync_once(session)
                    result = {"state": "ok", "text": time.strftime("%H:%M")}
                except SyncError as error:
                    result = {"state": "error", "text": str(error)}
                except Exception as error:
                    result = {"state": "error", "text": f"出错了：{error!r}"}
                if read_config().get("url") == url:
                    STATUS.update(result)
            try:
                await asyncio.wait_for(WAKE.wait(), EVERY)
                await asyncio.sleep(1)  # 连着改几下时，合成一次同步
            except TimeoutError:
                pass
