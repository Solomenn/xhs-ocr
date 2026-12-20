"""临时：把 tests/zhihu_answer_sample.json 里的知乎回答直接存进收藏（下载图片、识别文字），给主界面截图用。"""
import json
import sys
import time

from curl_cffi import requests

from xhs_ocr import server
from xhs_ocr.ocr import read_text

note = json.load(open(sys.argv[1]))
folder = server.LIBRARY / note["id"]
folder.mkdir(parents=True, exist_ok=True)
images = []
for i, url in enumerate(note.pop("image_urls")):
    r = requests.get(url, impersonate="chrome", headers={"referer": "https://www.zhihu.com/"})
    r.raise_for_status()
    (folder / f"{i}.jpg").write_bytes(r.content)
    text, engine = read_text(r.content)
    print(i, engine, len(text), repr(text[:80]))
    images.append({"file": f"{i}.jpg", "text": text})
note |= {"saved_at": time.strftime("%Y-%m-%d %H:%M"), "images": images}
(folder / "note.json").write_text(json.dumps(note, ensure_ascii=False, indent=2))
