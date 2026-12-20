import re, json
from curl_cffi import requests
urls = [
  "https://www.zhihu.com/answer/2117607922125510000",
  "https://www.zhihu.com/question/2117593105037893837/answer/2117607922125510000",
  "https://www.zhihu.com/api/v4/answers/2117607922125510000?include=content,question,author",
  "https://www.zhihu.com/api/v4/columns/beasleynation/items?limit=1",
]
for u in urls:
    for imp in ["chrome", "safari"]:
        try:
            r = requests.get(u, impersonate=imp, timeout=20, allow_redirects=True)
            t = r.text
            m = re.search(r'<script id="js-initialData"[^>]*>(.*?)</script>', t, re.S)
            info = ""
            if m:
                d = json.loads(m.group(1))
                ents = d.get("initialState", {}).get("entities", {})
                info = {k: len(v) for k, v in ents.items() if v}
                ans = ents.get("answers", {})
                for k, v in ans.items():
                    info["answer_content_len"] = len(v.get("content", "") or "")
            print(imp, u, r.status_code, r.url[:90], len(t), info, t[:160].replace("\n", " ") if not m else "")
        except Exception as e:
            print(imp, u, "ERR", e)
