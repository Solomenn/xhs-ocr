# 在真 Mac 上看动画：Safari 的网页引擎（WebKit）打开小窗口页面，放一个假帖子，每 0.25 秒截一张，连截 8 张
# 截图放进 $OUT/frames/，再拼成一张 $OUT/strip.png
# 检查改过的三处：图片下载完之前按 3:4 占位、复制按钮藏着；下载完以后高度平滑变化、复制按钮出现。每张截图时把每张图片的高度和按钮状态写进输出
# 用 8766 端口：003 留下的网页服务还占着 8765
H=$(mktemp -d)
cat > "$H/srv.py" <<'PY'
import http.server, json, time, sys, os
STATIC = sys.argv[1]; T0 = time.time()
class H(http.server.SimpleHTTPRequestHandler):
    def __init__(s,*a,**k): super().__init__(*a, directory=STATIC, **k)
    def log_message(s,*a): pass
    def do_GET(s):
        if s.path.startswith("/api/progress/"):
            t = time.time() - T0
            items = [{"image": t > 0.3 + i*0.3, "text": ("第一行文字\n第二行文字 %d" % i) if t > 1.2 + i*0.4 else None, "error": None} for i in range(3)]
            b = json.dumps(items).encode(); s.send_response(200); s.send_header("Content-Type","application/json"); s.end_headers(); s.wfile.write(b); return
        if s.path.startswith("/slow.png"):
            time.sleep(0.4)
            s.path = "/icon.png"
        if s.path == "/h.html":
            b = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "h.html"),"rb").read()
            s.send_response(200); s.send_header("Content-Type","text/html; charset=utf-8"); s.end_headers(); s.wfile.write(b); return
        super().do_GET()
http.server.ThreadingHTTPServer(("127.0.0.1", 8766), H).serve_forever()
PY
cat > "$H/h.html" <<'HT'
<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">
<link rel="stylesheet" href="/common.css"><link rel="stylesheet" href="/motion.css">
<style>main{max-width:1080px;margin:0 auto;padding:4px 12px 40px}</style></head><body><main>
<div id="status" class="status"></div><div id="result"></div></main>
<script src="/common.js"></script><script>
const result=document.getElementById("result");
setTimeout(()=>{renderNote(result,{id:"x",source:"xhs",title:"测试标题",author:"作者",desc:"正文第一段\n正文第二段",images:["/slow.png?1","/slow.png?2","/slow.png?3"]},[button(ICON.star,"收藏",()=>{},false)]);},300);
</script></body></html>
HT
cat > "$H/shot.py" <<'PY'
import asyncio, os, sys
from playwright.async_api import async_playwright
OUT = os.environ["OUT"]; os.makedirs(f"{OUT}/frames", exist_ok=True)
async def main():
    async with async_playwright() as p:
        b = await p.webkit.launch()
        pg = await b.new_page(viewport={"width": 900, "height": 900})
        errs = []; pg.on("pageerror", lambda e: errs.append(str(e)))
        await pg.goto("http://127.0.0.1:8766/h.html", wait_until="domcontentloaded")
        for i in range(8):
            await pg.screenshot(path=f"{OUT}/frames/{i}.png")
            print(i, await pg.evaluate("[...document.querySelectorAll('#result .pic')].map(p=>{const m=p.querySelector('img'),b=p.querySelector('button');return Math.round(m.offsetHeight)+(m.classList.contains('loaded')?' 已下载 ':' 未下载 ')+(b&&b.style.display==='none'?'按钮藏着':'按钮显示')})"))
            await asyncio.sleep(0.15)
        print("页面报错：", errs)
        await b.close()
    from PIL import Image
    ims = [Image.open(f"{OUT}/frames/{i}.png").resize((300, 300)) for i in range(8)]
    W = Image.new("RGB", (1200, 600), "white")
    for i, im in enumerate(ims): W.paste(im, ((i % 4) * 300, (i // 4) * 300))
    W.save(f"{OUT}/strip.png")
asyncio.run(main())
PY
uv run --with playwright --with pillow playwright install webkit
python3 "$H/srv.py" "$PWD/xhs_ocr/static" > "$OUT/server.log" 2>&1 &
SRV=$!
for i in $(seq 1 30); do curl -s -o /dev/null -w "%{http_code} " --max-time 3 http://127.0.0.1:8766/h.html && break; sleep 1; done
echo
curl -s --max-time 3 -o /dev/null -w "common.js %{http_code}\n" http://127.0.0.1:8766/common.js
curl -s --max-time 3 -o /dev/null -w "motion.css %{http_code}\n" http://127.0.0.1:8766/motion.css
uv run --with playwright --with pillow python "$H/shot.py"
kill $SRV || true
