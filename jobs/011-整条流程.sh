# 用空的收藏文件夹跑一遍 SelfTest（机器上以前的测试留下了收藏和设置，会影响结果）
git fetch -q origin comments && git checkout -q -f FETCH_HEAD
export XHS_OCR_LIBRARY="$(mktemp -d)/收藏"
uv run python -m xhs_ocr --selftest "https://xhslink.com/o/Ab6jVYsCN1m" "https://zhuanlan.zhihu.com/p/28852607" "$OUT/selftest" | grep -E '结论|读到的|"出错|总数|几秒后显示正文|文件夹"|状态文字'
