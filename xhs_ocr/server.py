"""本机网页服务：浏览器里的页面通过下面三个地址拿数据。

POST /api/note        页面传来用户贴进的链接（或整段分享文字）
                      → 调用 XHS-Downloader 读取这条笔记
                      → 下载每张图片，存进内存里的 IMAGES
                      → 返回标题、正文、标签和每张图片的地址
GET  /img/{id}/{i}    返回 IMAGES 里第 i 张图片的字节，给页面显示
GET  /api/ocr/{id}/{i} 识别 IMAGES 里第 i 张图片上的文字，返回这段文字和用的是哪种识别（deepseek 或 macos）
"""

import asyncio
import re
import sys
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "vendor" / "XHS-Downloader"))

from source import XHS  # noqa: E402  （XHS-Downloader 的主类，在 vendor/XHS-Downloader/source 里）

from .ocr import read_text  # noqa: E402

STATIC = Path(__file__).resolve().parent / "static"

# IMAGES[笔记 ID] = [(第 0 张图片的字节, 它的类型), (第 1 张……), ...]
# 只存最近读取的几条笔记，程序关掉就清空
IMAGES: dict[str, list[tuple[bytes, str]]] = {}
KEEP_NOTES = 20

# 每识别一张图片记一次用的是哪种识别，GitHub Actions 自动测试时检查
ENGINES_USED: list[str] = []

xhs: XHS | None = None


@asynccontextmanager
async def lifespan(_app: FastAPI):
    global xhs
    async with XHS(
        image_format="PNG",  # 图片要 PNG 原图，识别文字更准
        avg_delay=0.5,  # XHS-Downloader 每次请求后等的平均秒数，默认 6 秒，这里只读一条笔记，用不着等那么久
        download_record=False,  # 不记录"下载过哪些笔记"，同一条笔记可以反复读
        record_data=False,
        language="zh_CN",
    ) as instance:
        xhs = instance
        yield


app = FastAPI(lifespan=lifespan)


class NoteRequest(BaseModel):
    link: str


@app.get("/")
async def index():
    return FileResponse(STATIC / "index.html")


@app.post("/api/note")
async def note(request: NoteRequest):
    results = await xhs.extract(request.link, download=False, check_record=False)
    data = next((r for r in results if r.get("作品ID")), None)
    if data is None:
        raise HTTPException(
            400,
            "没能读取这条笔记。请确认贴进来的是小红书分享链接，并且这条笔记不用登录也能看到。",
        )
    note_id = data["作品ID"]
    urls = data.get("下载地址") or []
    if isinstance(urls, str):
        urls = urls.split()
    # 视频笔记的"下载地址"是视频，不是图片；视频笔记只显示文字
    if data.get("作品类型") == "视频":
        urls = []

    images = await asyncio.gather(*(download(u) for u in urls))
    IMAGES[note_id] = images
    while len(IMAGES) > KEEP_NOTES:
        IMAGES.pop(next(iter(IMAGES)))

    # 小红书正文里的话题写成 "#变美小技巧[话题]#"，去掉 "[话题]#"，只留 "#变美小技巧"
    desc = re.sub(r"\[话题\]#", "", data.get("作品描述") or "")
    # "作品标签" 是用空格隔开的话题名；正文里已经带着这些话题时不再单独返回，免得重复
    tags = data.get("作品标签") or ""
    if tags and all(f"#{t}" in desc for t in tags.split()):
        tags = ""
    return {
        "id": note_id,
        "title": data.get("作品标题") or "",
        "desc": desc,
        "tags": tags,
        "author": data.get("作者昵称") or "",
        "type": data.get("作品类型") or "",
        "images": [f"/img/{note_id}/{i}" for i in range(len(images))],
    }


async def download(url: str) -> tuple[bytes, str]:
    response = await xhs.manager.download_client.get(
        url, headers=xhs.manager.blank_headers
    )
    response.raise_for_status()
    return response.content, response.headers.get("content-type", "image/png")


def get_image(note_id: str, index: int) -> tuple[bytes, str]:
    try:
        return IMAGES[note_id][index]
    except (KeyError, IndexError):
        raise HTTPException(404, "这张图片已经不在内存里了，请重新读取这条笔记")


@app.get("/img/{note_id}/{index}")
async def image(note_id: str, index: int):
    content, media_type = get_image(note_id, index)
    return Response(content, media_type=media_type)


@app.get("/api/ocr/{note_id}/{index}")
async def ocr(note_id: str, index: int):
    content, _ = get_image(note_id, index)
    text, engine = await asyncio.to_thread(read_text, content)
    ENGINES_USED.append(engine)
    return {"text": text, "engine": engine}
