"""测评论读取用的两个假网页和一个小服务器，不联网、不用登录。

假网页的样子照着真网页写（2026-12-26 在 Chrome 里看到的）：
  /explore/<24 位编号>  假的小红书笔记：60 条评论，每次滚到底多给 10 条；第 3 条评论有 400 条回复，点一次"展开"多给 10 条；
                        回复全部展开后"展开"按钮消失，但网页数据里的 subCommentHasMore 仍然是 true
  /answer/1             假的知乎回答：300 条评论，每页 20 条；第 5 条评论有 400 条回复；每 7 次请求有一次失败（HTTP 500）
  /explore/<24 位编号>?nologin  同一条假笔记，没登录
运行：python tests/comments_mock.py 端口
"""

import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

NOTE = "0123456789abcdef01234567"
XHS_TOTAL = 60 + 400 + 59 * 3
ZHIHU_TOTAL = 300 + 400 + 299 * 2

XHS = """<!doctype html><meta charset=utf-8><style>.note-scroller{height:500px;overflow:auto}.comment-item{height:60px}</style>
<div class=note-scroller><div class=comments-container><div class=total> 共 %TOTAL% 条评论 </div><div id=list></div></div></div>
<script>
const DELAY = 60;
const user = (n) => ({ nickname: "用户" + n, userId: "u" + n });
const reply = (r, i) => ({ id: `r${r}-${i}`, content: `第 ${r} 条评论的回复 ${i}`, likeCount: "1", createTime: 1798218994000, ipLocation: "北京", pictures: [],
  userInfo: user(i), targetComment: { id: i % 2 ? `r${r}-${i - 1}` : `c${r}`, userInfo: user(i - 1) } });
const size = (r) => (r === 2 ? 400 : 3);
const root = (r) => ({ id: "c" + r, content: "评论 " + r, likeCount: r === 2 ? "1.2万" : String(r), createTime: 1798218994000, ipLocation: "湖北", pictures: r === 1 ? [{}] : [],
  userInfo: user(r), subCommentCount: String(size(r)), subCommentHasMore: true, subComments: [reply(r, 0)], loading: false });
const comments = { list: [], hasMore: true, loading: false, firstRequestFinish: false };
window.__INITIAL_STATE__ = { user: { loggedIn: { _value: %LOGIN% } }, note: { noteDetailMap: { _rawValue: { "%NOTE%": { note: { interactInfo: { commentCount: "%TOTAL%" } }, comments } } } } };
const box = document.querySelector(".note-scroller"), list = document.getElementById("list");
function more(c, r, div) {
  let b = div.querySelector(".show-more");
  if (c.subComments.length >= size(r)) { if (b) b.remove(); return; }
  if (!b) { b = document.createElement("div"); b.className = "show-more"; div.append(b); }
  b.textContent = c.subComments.length === 1 ? `展开 ${size(r) - 1} 条回复` : "展开更多回复";
  b.onclick = () => { if (c.loading) return; c.loading = true; setTimeout(() => {
    const n = c.subComments.length; for (let i = n; i < Math.min(n + 10, size(r)); i++) c.subComments.push(reply(r, i));
    c.loading = false; more(c, r, div); }, DELAY); };
}
function load() {
  if (comments.loading || !comments.hasMore) return;
  comments.loading = true;
  setTimeout(() => {
    for (let k = 0; k < 10; k++) {
      const r = comments.list.length, c = root(r); comments.list.push(c);
      const div = document.createElement("div"); div.className = "parent-comment";
      div.innerHTML = `<div class=comment-item id="comment-${c.id}">${c.content}</div>`; list.append(div); more(c, r, div);
    }
    comments.hasMore = comments.list.length < 60; comments.loading = false; comments.firstRequestFinish = true;
  }, DELAY);
}
// 真的滚动才会收到：下一次画屏幕时才检查有没有到底（窗口看不见时网页引擎不画屏幕，这里就不会执行）
box.addEventListener("scroll", () => requestAnimationFrame(() => { if (box.scrollTop + box.clientHeight >= box.scrollHeight - 5) load(); }));
load();
</script>"""

ZHIHU = """<!doctype html><meta charset=utf-8><div class=RichText>正文</div><script>
let n = 0;
const size = (r) => (r === 4 ? 400 : 2);
const c = (id, text, likes) => ({ id, content: `<p>${text}<br>第二行</p>`, like_count: likes, created_time: 1798218994, author: { name: "作者" + id }, comment_tag: [{ type: "ip_info", text: "广东" }] });
const kid = (r, i) => ({ ...c(`r${r}-${i}`, "回复 " + i, 1), reply_to_author: { name: "某某" } });
window.fetch = async (url) => {
  n++;
  await new Promise((done) => setTimeout(done, 20));
  if (n % 7 === 0) return new Response("", { status: 500 });
  const u = new URL(url), at = Number(u.searchParams.get("offset") || 0), child = u.pathname.match(/comment\\/(\\d+)\\/child_comment/);
  const all = child ? size(Number(child[1])) : 300, end = Math.min(at + 20, all), data = [];
  for (let i = at; i < end; i++) data.push(child ? kid(child[1], i) : { ...c(String(i), "评论 " + i, i === 4 ? 9000 : 300 - i), child_comment_count: size(i), child_comments: i % 2 ? [kid(i, 0), kid(i, 1)] : [kid(i, 1)] });
  u.searchParams.set("offset", end);
  return new Response(JSON.stringify({ data, paging: { is_end: end >= all, next: u.href.replace("https:", "http:"), totals: 300 }, counts: { total_counts: %TOTAL% } }));
};
</script>"""


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path.startswith("/answer/"):
            page = ZHIHU.replace("%TOTAL%", str(ZHIHU_TOTAL))
        else:
            login = "false" if "nologin" in self.path else "true"
            page = XHS.replace("%TOTAL%", str(XHS_TOTAL)).replace("%NOTE%", NOTE).replace("%LOGIN%", login)
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(page.encode())

    def log_message(self, *_args):
        pass


def serve(port: int) -> ThreadingHTTPServer:
    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


if __name__ == "__main__":
    serve(int(sys.argv[1])).serve_forever()
