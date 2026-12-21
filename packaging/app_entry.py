"""打包成 .app 时 PyInstaller 从这个文件开始运行，和 uv run python -m xhs_ocr 做的事一样（见 xhs_ocr/__main__.py）。"""

from xhs_ocr.__main__ import main

main()
