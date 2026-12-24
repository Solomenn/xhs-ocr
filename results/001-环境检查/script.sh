# 确认测试机开好了：系统版本、Python、仓库代码能导入
sw_vers
uv run python --version
uv run python -c "import xhs_ocr, xhs_ocr.server; print('xhs_ocr 能导入')"
git log --oneline -1
