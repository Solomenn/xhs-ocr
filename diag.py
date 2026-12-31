import asyncio, json, time
from pathlib import Path
from xhs_ocr.zhihu_browser import ZhihuBrowser, EXTRACT
Path("out").mkdir(exist_ok=True)
async def main():
    b = ZhihuBrowser(); await b.start()
    for name, url in [("文章", "https://zhuanlan.zhihu.com/p/28852607"), ("回答", "https://www.zhihu.com/question/2117593105037893837/answer/2117982404795286015"), ("登录页", "https://www.zhihu.com/signin?next=%2F")]:
        print("=====", name, url, flush=True)
        p = await b.context.new_page(); t0 = time.time()
        async def resp(r):
            q = r.request
            if "zhihu.com" in r.url and (q.resource_type in ("document", "xhr", "fetch") or r.status >= 400):
                body = ""
                if r.status >= 400:
                    try: body = (await r.text())[:300].replace("\n", " ")
                    except Exception as e: body = repr(e)[:80]
                print(f"  {time.time()-t0:5.1f}s {r.status} {q.resource_type} {r.url[:130]} {body}", flush=True)
        p.on("response", lambda r: asyncio.create_task(resp(r)))
        p.on("pageerror", lambda e: print("  脚本错误", str(e)[:200]))
        p.on("framenavigated", lambda f: f == p.main_frame and print(f"  {time.time()-t0:5.1f}s 主页面地址 {f.url[:150]}"))
        try: await p.goto(url, wait_until="domcontentloaded", timeout=40000)
        except Exception as e: print("  打开出错", str(e)[:200])
        for i in range(4):
            await asyncio.sleep(5)
            try:
                s = json.loads(await p.evaluate(EXTRACT))
                print("  状态", s["state"], "| 标题", await p.title(), "| 正文", (await p.evaluate("document.body.innerText"))[:250].replace("\n", " / "), flush=True)
            except Exception as e: print("  执行脚本出错", str(e)[:150])
        (Path("out") / f"{name}.html").write_text(await p.content()); await p.screenshot(path=f"out/{name}.png"); await p.close()
asyncio.run(main())
