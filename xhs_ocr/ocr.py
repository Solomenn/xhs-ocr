"""识别一张图片上的文字。

read_text(图片的字节) 返回 (这张图上识别出的文字, 用的是哪种识别)。

钥匙串里存了 DeepSeek 的 API key 时 → 交给 DeepSeek 的 OCR 接口识别
  （POST https://api.deepseek.com/v1/tools/ocr，每 1000 张 1.5 元）
没存 key，或者 DeepSeek 返回出错 → 用 macOS 自带的文字识别，在本机完成（不是 Mac 时返回空文字）
  （和"照片"里长按选中图上文字是同一套）
DeepSeek 返回的文字是空的 → 也用 macOS 自带的文字识别再认一次

API key 先看环境变量 DEEPSEEK_API_KEY（服务器上用这个），再看钥匙串（Mac 上用这个，服务名是 xhs-ocr-deepseek），存法见 README。
每次识别都重新读一次钥匙串，所以存进 key 以后不用重启。
"""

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
KEYCHAIN_SERVICE = "xhs-ocr-deepseek"

# macOS 自带的文字识别一次只识别一张：它本身会用满多个核，同时识别几张不会更快
LOCAL_LOCK = threading.Lock()


def deepseek_key() -> str:
    """先看环境变量 DEEPSEEK_API_KEY（服务器和 GitHub Actions 测试用），再看钥匙串；都没有就返回空字符串。"""
    if key := os.environ.get("DEEPSEEK_API_KEY"):
        return key
    try:
        result = subprocess.run(
            ["security", "find-generic-password", "-s", KEYCHAIN_SERVICE, "-w"],
            capture_output=True,
            text=True,
        )
    except FileNotFoundError:  # 不是 Mac，没有 security 命令
        return ""
    return result.stdout.strip() if result.returncode == 0 else ""


def read_text(image_bytes: bytes) -> tuple[str, str]:
    if key := deepseek_key():
        try:
            text = read_text_deepseek(image_bytes, key)
            if text:
                return text, "deepseek"
            logging.warning("DeepSeek 返回的文字是空的，改用 macOS 自带的文字识别再认一次")
        except Exception as error:
            logging.warning("DeepSeek 识别失败，改用 macOS 自带的文字识别：%s", error)
    with LOCAL_LOCK:
        return read_text_local(image_bytes), "macos"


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
    return "\n".join(text for text, _confidence, _box in lines)
