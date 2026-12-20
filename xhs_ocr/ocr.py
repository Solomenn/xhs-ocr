"""识别一张图片上的文字。

read_text(图片的字节) 返回这张图上识别出的文字，每一行文字占一行。
识别用的是 macOS 自带的文字识别（和"照片"里长按选中图上文字是同一套），
在本机完成，不联网。
"""

from io import BytesIO

from PIL import Image

LANGUAGES = ["zh-Hans", "en-US"]


def read_text(image_bytes: bytes) -> str:
    from ocrmac import ocrmac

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
