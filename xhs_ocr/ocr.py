"""识别一张图片上的文字。

read_text(图片的字节) 返回 (这张图上识别出的文字, 用的是哪种识别)。

钥匙串里存了 DeepSeek 的 API key 时 → 交给 DeepSeek 的 OCR 接口识别
  （POST https://api.deepseek.com/v1/tools/ocr，每 1000 张 1.5 元）
没存 key，或者 DeepSeek 返回出错 → 用 macOS 自带的文字识别，在本机完成（不是 Mac 时返回空文字）
  （和"照片"里长按选中图上文字是同一套）
DeepSeek 返回的文字是空的 → 也用 macOS 自带的文字识别再认一次
识别完以后，有 key 时再用 DeepSeek 的对话模型把被图片宽度折断的行接回去，见 fix_line_breaks

read_post_texts(一个帖子里连着的几张图片) 是更好的做法：有 key 时把这几张图片一次交给 DeepSeek 的对话模型，
同时认字、接回折断的行、省掉每张图重复的标题；失败时返回 None，由调用的地方改用 read_text 一张一张识别。

API key 先看环境变量 DEEPSEEK_API_KEY（服务器上用这个），再看钥匙串（Mac 上用这个，服务名是 xhs-ocr-deepseek），存法见 README。
每次识别都重新读一次钥匙串，所以存进 key 以后不用重启。
"""

import base64
import json
import logging
import os
import re
import subprocess
import threading
import time
from io import BytesIO

from curl_cffi import CurlMime, requests
from PIL import Image

LANGUAGES = ["zh-Hans", "en-US"]
DEEPSEEK_OCR = "https://api.deepseek.com/v1/tools/ocr"
DEEPSEEK_CHAT = "https://api.deepseek.com/chat/completions"
KEYCHAIN_SERVICE = "xhs-ocr-deepseek"

# macOS 自带的文字识别一次只识别一张：它本身会用满多个核，同时识别几张不会更快
LOCAL_LOCK = threading.Lock()


def deepseek_key() -> str:
    """先看环境变量 DEEPSEEK_API_KEY（服务器和 GitHub Actions 测试用），再看钥匙串；都没有就返回空字符串。"""
    return os.environ.get("DEEPSEEK_API_KEY") or read_keychain(KEYCHAIN_SERVICE)


def read_keychain(service: str) -> str:
    """读 macOS 钥匙串里服务名是 service 的密码；没存过，或者不是 Mac → 返回空字符串。"""
    try:
        result = subprocess.run(
            ["security", "find-generic-password", "-s", service, "-w"],
            capture_output=True,
            text=True,
        )
    except FileNotFoundError:  # 不是 Mac，没有 security 命令
        return ""
    return result.stdout.strip() if result.returncode == 0 else ""


def read_text(image_bytes: bytes) -> tuple[str, str]:
    key = deepseek_key()
    text, engine = "", "macos"
    if key:
        try:
            text, engine = read_text_deepseek(image_bytes, key), "deepseek"
            if not text:
                logging.warning("DeepSeek 返回的文字是空的，改用 macOS 自带的文字识别再认一次")
        except Exception as error:
            logging.warning("DeepSeek 识别失败，改用 macOS 自带的文字识别：%s", error)
    if not text:
        with LOCAL_LOCK:
            text, engine = read_text_local(image_bytes), "macos"
    # 有 key 时，再让 DeepSeek 把被图片宽度折断的行接回去（只删换行，不改字）
    if key and text:
        text = fix_line_breaks(text, key)
    return join_after_commas(text), engine


POST_BATCH = 10  # 一次最多交给 DeepSeek 几张图片（xhs_ocr/server.py 每次传来 OCR_GROUP 张，不会超过）


def read_post_texts(images: list[bytes]) -> list[str] | None:
    """把一个帖子里连着的几张图片按顺序交给 DeepSeek 的对话模型，一次认出每张图上的文字，
    并且让它同时做两件事：把排版时被折断的行接回去；和前一张图开头重复的标题不再写一遍。

    返回每张图上的文字，张数和 images 一样；没有 key、请求出错、或者返回的张数不对 → 返回 None，
    调用的地方（xhs_ocr/server.py 的 ocr_text）就改用 read_text 一张一张识别。
    图片超过 POST_BATCH 张时分几次交，每次 POST_BATCH 张。
    """
    key = deepseek_key()
    if not key or not images:
        return None
    texts: list[str] = []
    for start in range(0, len(images), POST_BATCH):
        batch = read_post_batch(images[start : start + POST_BATCH], start, key)
        if batch is None:
            return None
        texts += batch
    return [join_after_commas(t) for t in texts]


def to_jpeg_data_url(image_bytes: bytes) -> str:
    """把图片压成 JPEG（最长边不超过 1600 像素），返回 data:image/jpeg;base64,... 这样的地址，交给 DeepSeek 用。"""
    image = Image.open(BytesIO(image_bytes)).convert("RGB")
    image.thumbnail((1600, 1600))
    buffer = BytesIO()
    image.save(buffer, "JPEG", quality=88)
    return "data:image/jpeg;base64," + base64.b64encode(buffer.getvalue()).decode()


def read_post_batch(images: list[bytes], start: int, key: str) -> list[str] | None:
    count = len(images)
    prompt = (
        f"下面按顺序是一个帖子里的第 {start + 1} 到第 {start + count} 张图片，共 {count} 张。"
        "请把每张图片上的文字抄出来，规则：\n"
        "1. 原样照抄，不改字、不加字、不总结、不翻译。\n"
        "2. 图片排版时一句话被折成几行的，接回成一行；本来就分开的句子、标题、条目（例如\"1.头发\"），各占一行。\n"
        "3. 每张图开头和前一张图开头重复的标题（例如每张图上都印着的同一个大标题），从第二次出现起不再写。\n"
        "4. 图片上没有文字，就写空字符串。\n"
        f'只输出 JSON，不要别的内容，格式：{{"images": ["第 1 张图上的文字", ...]}}，数组里正好 {count} 项，顺序和图片一样。'
    )
    content = [{"type": "text", "text": prompt}]
    for image in images:
        content.append({"type": "image_url", "image_url": {"url": to_jpeg_data_url(image), "detail": "high"}})
    try:
        # 几组图片同时交，超过 DeepSeek 允许的同时请求数时返回 429：等 2 秒再发，最多发 15 次
        for _ in range(15):
            response = requests.post(
                DEEPSEEK_CHAT,
                headers={"Authorization": f"Bearer {key}"},
                json={
                    "model": "deepseek-flash",
                    "messages": [{"role": "user", "content": content}],
                    "thinking": {"type": "disabled"},
                    "temperature": 0,
                    "stream": False,
                },
                timeout=120,
            )
            if response.status_code != 429:
                break
            time.sleep(2)
        body = response.json()
        answer = body["choices"][0]["message"]["content"]
        # 模型偶尔会在 JSON 外面包一层 ```json ... ```，取第一个 { 到最后一个 } 之间的部分
        texts = json.loads(answer[answer.index("{") : answer.rindex("}") + 1])["images"]
    except Exception as error:
        logging.warning("把整个帖子的图片交给 DeepSeek 失败，改成一张一张识别：%s %s", error, str(locals().get("body", ""))[:300])
        return None
    if not isinstance(texts, list) or len(texts) != count:
        logging.warning("DeepSeek 返回了 %s 项，图片有 %s 张，对不上，改成一张一张识别", len(texts) if isinstance(texts, list) else "?", count)
        return None
    return [str(t).strip() for t in texts]


def join_after_commas(text: str) -> str:
    """一行以逗号或顿号结尾，说明这句话还没说完：下一行接在后面（下一行是"1.""ps"这类条目开头时除外）。
    例子："ps:日常多刷刷博主的穿搭分享，" + "找几个适合自己风格的，多培养美感" → 接成一行
    """
    out: list[str] = []
    for line in text.split("\n"):
        if out and out[-1].rstrip().endswith(("，", "、", ",")) and line.strip() and not NEW_ITEM.match(line.strip()):
            out[-1] = out[-1].rstrip() + line.strip()
        else:
            out.append(line)
    return "\n".join(out)


def fix_line_breaks(text: str, key: str) -> str:
    """图片排版时一句话常被折成几行，识别出来也是几行（例："上身蓬松衣" / "物搭配清爽干练发型"）。
    只看文字分不清"被折断的一句话"和"本来就分开的两句话"，所以交给 DeepSeek 的对话模型判断。

    让模型只删换行、不改字；拿回结果后检查：去掉所有空白以后，和原文一字不差 → 用模型的结果；
    有任何不同（模型改了字、加了字、漏了字），或者请求出错 → 用原文，不冒改错字的风险。
    """
    if "\n" not in text:
        return text
    prompt = (
        "下面是从一张图片上识别出的文字。图片排版时，一句话常被折成几行。\n"
        "请只做一件事：把在词语或句子中间被折断的行接回去。\n"
        "例如\"上身蓬松衣\"下一行是\"物搭配清爽干练发型\"，\"衣物\"被拆开了，要接成一行。\n"
        "如果上一行本身已经是完整的一句话或一个短语，即使行尾没有标点，也保持分行。"
        "例如\"学会提升自己的衣品、搭配技巧\"和\"身高不够，鞋子来凑\"是两句话，不要接。\n"
        "标题、条目（例如\"1.头发\"）保持单独一行。\n"
        "不要改动、增加或删除任何字和标点，只能删除换行。直接输出结果，不要解释。\n\n" + text
    )
    try:
        response = requests.post(
            DEEPSEEK_CHAT,
            headers={"Authorization": f"Bearer {key}"},
            json={
                "model": "deepseek-flash",
                "messages": [{"role": "user", "content": prompt}],
                "thinking": {"type": "disabled"},
                "temperature": 0,  # 每次给出同样的结果
                "stream": False,
            },
            timeout=60,
        )
        fixed = response.json()["choices"][0]["message"]["content"].strip()
    except Exception as error:
        logging.warning("让 DeepSeek 接回折断的行失败，用原文：%s", error)
        return text
    if re.sub(r"\s", "", fixed) != re.sub(r"\s", "", text):
        logging.warning("DeepSeek 接行时改了字，用原文")
        return text
    logging.info("DeepSeek 接回折断的行：%r → %r", text[:80], fixed[:80])
    return fixed


def read_text_deepseek(image_bytes: bytes, key: str) -> str:
    # DeepSeek 限制同时识别几张：账户余额多时最多 15 张，余额少时只有 1 张。
    # 超过时返回 429：等 2 秒再发，最多等 90 秒；90 秒后还是 429 就报错，交给 macOS 自带的文字识别。
    for _ in range(45):
        form = CurlMime()
        form.addpart("purpose", data=b"text_recognition")
        form.addpart("file", filename="image.png", content_type="image/png", data=image_bytes)
        response = requests.post(
            DEEPSEEK_OCR,
            headers={"Authorization": f"Bearer {key}"},
            multipart=form,
            timeout=180,
        )
        form.close()
        if response.status_code != 429:
            break
        time.sleep(2)
    # 识别过程中服务端一直发换行符保持连接，识别完再发一个 JSON；开头的换行符不影响解析
    body = json.loads(response.text)
    if response.status_code != 200 or "error" in body:
        raise RuntimeError(f"HTTP {response.status_code}：{body.get('error', body)}")
    text = "\n".join(page["text"] for page in body["pages"])
    logging.info("DeepSeek 原始返回的前 200 字：%r", text[:200])
    # 逐页识别的结果里可能带着 <｜ref｜>、<｜box｜> 这样的标记和 [[x1, y1, x2, y2]] 这样的坐标，去掉
    text = re.sub(r"<｜[^｜]*｜>", "", text)
    text = re.sub(r"\[\[[\d.,\s]+\]\]", "", text)
    # DeepSeek 有时按 Markdown 格式返回：去掉行首表示标题的 "# "，把 "\*" 还原成 "*"
    text = re.sub(r"^#+\s+", "", text, flags=re.M).replace("\\*", "*")
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def read_text_local(image_bytes: bytes) -> str:
    try:
        from ocrmac import ocrmac
    except ImportError:
        # 不是 Mac（例如部署在 Linux 服务器上），没有 macOS 自带的文字识别：这张图返回空文字，不让整个请求失败
        logging.warning("这台机器不是 Mac，没有 macOS 自带的文字识别；请设置 DEEPSEEK_API_KEY")
        return ""

    image = Image.open(BytesIO(image_bytes)).convert("RGB")
    # 先用实况文本（livetext，macOS 13 起才有）识别。
    # 出错或一行都没识别出来时，再用 Vision 框架识别一次：
    #   livetext 识别出了文字 → 直接用它的结果
    #   livetext 出错（例如系统太老没有它） → 用 Vision 的结果
    #   livetext 返回空（例如这张图本来就没有字） → 用 Vision 的结果，Vision 也是空就返回空字符串
    try:
        lines = ocrmac.OCR(
            image,
            framework="livetext",
            language_preference=LANGUAGES,
            unit="line",
        ).recognize()
    except Exception:
        lines = []
    if not lines:
        lines = ocrmac.OCR(
            image,
            framework="vision",
            recognition_level="accurate",
            language_preference=LANGUAGES,
        ).recognize()
    # recognize() 返回 [(这一行的文字, 置信度, 位置框), ...]，按从上到下的阅读顺序排好
    return merge_lines([(text, box) for text, _confidence, box in lines])


# 一行以这些开头 → 是新的一条，另起一段（例："1.头发" "2、穿搭" "• 好问题" "ps：……" "①……" "一、……"）
NEW_ITEM = re.compile(r"^(\d+[.、．)）]|[•·●▪\-–—*]|ps|PS|Ps|[①-⑳]|[一二三四五六七八九十]+[、.．])")
# 上一行以这些结尾 → 一句话已经说完，下一行另起一段
SENTENCE_END = tuple("。！？!?：:；;…」』）)")


def merge_lines(lines: list[tuple[str, list]]) -> str:
    """macOS 的文字识别按图上的一行一行返回；图片排版时一段话常被折成好几行。
    这里把同一段的几行接回一段，每段占一行返回。

    lines：[(这一行的文字, 位置框 [x, y, 宽, 高]), ...]，从上到下排好；位置框的数都是占整张图的比例（0 到 1）
    下一行满足下面全部条件 → 接在上一行后面（同一段）；有一条不满足 → 另起一段：
      上一行不是以"。！？：；…"这类句末标点结尾
      下一行不是以"1." "2、" "•" "ps" 这类条目开头
      两行字一样大（行高相差不到三分之一）
      两行挨得近（上下的空隙小于行高的 0.8 倍）
      两行左边对齐（左边相差不到图宽的 8%）
    例子：
      "发质很影响一个人的形象，每隔" + "一个月修剪一次，不要随便烫染" → 接成一段
      "女生去土味的"（大字） + "1.头发" → "1.头发" 另起一段
    """
    paragraphs: list[str] = []
    prev = None  # 上一行的 (文字, 位置框)
    for text, box in lines:
        text = text.strip()
        if not text:
            continue
        if prev is not None and same_paragraph(prev, (text, box)):
            last = paragraphs[-1]
            # 中文直接接上；上一行结尾和这一行开头都是英文字母或数字时，中间加一个空格
            space = " " if last[-1:].isascii() and last[-1:].isalnum() and text[:1].isascii() and text[:1].isalnum() else ""
            paragraphs[-1] = last + space + text
        else:
            paragraphs.append(text)
        prev = (text, box)
    return "\n".join(paragraphs)


def same_paragraph(prev: tuple[str, list], cur: tuple[str, list]) -> bool:
    (prev_text, (px, py, pw, ph)), (cur_text, (cx, cy, cw, ch)) = prev, cur
    if prev_text.endswith(SENTENCE_END) or NEW_ITEM.match(cur_text):
        return False
    if not ph or not ch or not 0.75 < ch / ph < 1.33:
        return False
    # 位置框的 y 有的从图片底边量起、有的从顶边量起；两种算法里取较大的那个，就是两行之间的空隙
    gap = max(py - (cy + ch), cy - (py + ph))
    return gap < 0.8 * min(ph, ch) and abs(cx - px) < 0.08
