// 读小红书评论的脚本，在登录过小红书的笔记网页里执行。
// xhs_ocr/menubar.py 的 CommentReader 每隔 0.5 秒执行一次；每次执行只做一小步，马上返回一段 JSON：
//   {"state": "loading"}  笔记页还没加载出来，过 0.5 秒再执行
//   {"state": "login"}    没登录小红书，网页不给评论
//   {"state": "reading", "comments", "total", "error"}  正在读，comments 是到现在读到的（每 2 秒给一次，其余几次没有 comments）
//   {"state": "done", "comments", "total", "error"}     读完了
//     comments  每条的样子见 xhs_ocr/zhihu_comments.js 开头的注释，两边一样
//     total     小红书显示的评论总数（含回复）
//     error     没读完的原因，读完了是空字符串
//
// 怎么读：评论由网页自己向小红书要，脚本只做人会做的两件事，再从网页存数据的地方（window.__INITIAL_STATE__）把评论取出来：
//   滚到评论最下面       → 网页要下一批 10 条评论
//   点"展开 N 条回复"    → 网页要这条评论的下一批 10 条回复；先点赞和回复最多的那条评论
// 这两件事同时进行，各自等上一批到了再要下一批。
// 总共最多读 5000 条（评论加回复），最多花 8 分钟；到了就停，error 写明原因。
(() => {
  const MAX_COMMENTS = 5000, MAX_MS = 8 * 60 * 1000;
  const reply = (o) => JSON.stringify(o);
  // 网页用 Vue 把数据包了一层：有 _rawValue 或 _value 的取里面的，没有的就是它自己
  const raw = (v) => (v && v._rawValue !== undefined ? v._rawValue : v && v._value !== undefined ? v._value : v);

  const S = (window.__xhsRead = window.__xhsRead || { began: Date.now(), sentAt: 0, rootTries: 0, rootCount: -1, rootAt: 0, threads: {}, clicked: null });
  // 视频笔记打开网页会自动播放，这里只读评论：静音并暂停
  document.querySelectorAll("video").forEach((v) => { v.muted = true; v.pause(); });
  if (/captcha|verify/.test(location.pathname)) return reply({ state: "done", comments: [], total: 0, error: "小红书要求验证，请过一会儿再读" });
  const state = window.__INITIAL_STATE__;
  if (!state || !state.note || !state.user) return reply({ state: "loading" });
  const id = (location.pathname.match(/[0-9a-f]{24}/) || [])[0];
  const entry = id && (raw(state.note.noteDetailMap) || {})[id];
  const waited = Date.now() - S.began;
  // 刚打开时登录状态可能还没更新，等 6 秒还是没登录才算没登录
  if (raw(state.user.loggedIn) === false) return reply({ state: waited > 6000 ? "login" : "loading" });
  if (!entry || !entry.comments) {
    return reply(waited > 20000 ? { state: "done", comments: [], total: 0, error: "小红书没有打开这条笔记的网页" } : { state: "loading" });
  }
  const data = entry.comments;
  const roots = data.list || [];

  // ---- 数字：小红书把大数写成 "1.2万" ----
  const number = (t) => {
    const m = String(t || "").match(/([\d.]+)\s*(万|亿)?/);
    return m ? Math.round(Number(m[1]) * (m[2] === "万" ? 1e4 : m[2] === "亿" ? 1e8 : 1)) : 0;
  };
  const subs = (c) => c.subComments || [];
  const read = roots.reduce((n, c) => n + 1 + subs(c).length, 0);
  const shownTotal = document.querySelector(".comments-container .total");
  const total = number(shownTotal && shownTotal.textContent) || number(((entry.note || {}).interactInfo || {}).commentCount);

  const now = Date.now();
  let error = "";
  if (waited > MAX_MS) error = "读了 8 分钟，先停在这里";
  else if (read >= MAX_COMMENTS) error = "已经读到 5000 条，先停在这里";

  // ---- 第一件事：滚到最下面，要下一批评论 ----
  // 滚了 5 秒评论没变多 → 再滚一次；连续 4 次都没变多 → 不再要评论
  let rootsLeft = Boolean(data.hasMore) || data.firstRequestFinish === false;
  if (roots.length !== S.rootCount) { S.rootCount = roots.length; S.rootTries = 0; S.rootAt = 0; }
  if (S.rootTries >= 4 && now - S.rootAt > 5000) rootsLeft = false;
  if (!error && rootsLeft && !data.loading && now - S.rootAt > 5000) {
    const box = document.querySelector(".note-scroller") || document.scrollingElement;
    box.scrollTop = 0;  // 先回到上面再滚到底，保证位置真的变了，网页才会收到"滚动了"
    box.scrollTop = box.scrollHeight;
    box.dispatchEvent(new Event("scroll"));
    S.rootAt = now;
    S.rootTries += 1;
  }

  // ---- 第二件事：点"展开回复"，赞和回复最多的评论先点 ----
  // 还有没有回复没读，看"展开"按钮在不在：回复全部展开以后按钮会消失，而网页数据里的 subCommentHasMore 一直是 true，不能用
  // S.threads[评论 ID] = { count: 点的时候读到了几条回复, at: 什么时候点的, tries: 点了几次还没变多 }
  //   点了 5 秒回复没变多 → 再点一次；连续 3 次都没变多 → 跳过这条评论
  const moreButton = (c) => {
    const el = document.getElementById("comment-" + c.id);
    const thread = el && el.closest(".parent-comment");
    return thread && [...thread.querySelectorAll(".show-more")].find((b) => b.textContent.includes("展开"));
  };
  const stuck = (c) => {
    const t = S.threads[c.id];
    return t && t.count === subs(c).length ? { ...t, over: now - t.at > 5000 } : null;
  };
  const left = roots.filter((c) => {
    const t = stuck(c);
    return c.loading || (moreButton(c) && !(t && t.tries >= 3 && t.over));
  });
  const active = left.find((c) => c.id === S.clicked);
  const pending = active && (active.loading || (stuck(active) && !stuck(active).over));
  if (!error && left.length && !pending) {
    left.sort((a, b) => number(b.likeCount) + number(b.subCommentCount) - number(a.likeCount) - number(a.subCommentCount));
    const c = active || left[0];  // 一条评论的回复全读完，再读下一条
    const t = stuck(c);
    S.threads[c.id] = { count: subs(c).length, at: now, tries: t ? t.tries + 1 : 1 };
    S.clicked = c.id;
    const more = moreButton(c);
    if (more) more.click();
  }

  const done = Boolean(error) || (!rootsLeft && !left.length);
  if (!done && now - S.sentAt < 2000) return reply({ state: "reading" });
  S.sentAt = now;

  // ---- 把网页里的评论换成和知乎一样的样子 ----
  const time = (ms) => {
    if (!ms) return "";
    const d = new Date(ms), two = (n) => String(n).padStart(2, "0");
    return `${d.getFullYear()}-${two(d.getMonth() + 1)}-${two(d.getDate())} ${two(d.getHours())}:${two(d.getMinutes())}`;
  };
  const one = (c) => ({
    author: (c.userInfo && c.userInfo.nickname) || "",
    text: [c.content || "", "[图片]".repeat((c.pictures || []).length)].filter(Boolean).join("\n"),
    likes: number(c.likeCount),
    time: time(c.createTime),
    ip: c.ipLocation ? `IP 属地${c.ipLocation}` : "",
  });
  // 回复的是另一条回复时，replyTo 是那个人的名字；回复的就是这条评论时是空字符串
  const answer = (r, root) => ({
    ...one(r),
    replyTo: r.targetComment && r.targetComment.id !== root.id ? (r.targetComment.userInfo || {}).nickname || "" : "",
  });
  const unique = (list, seen = new Set()) => list.filter((c) => !seen.has(c.id) && seen.add(c.id));
  const comments = unique(roots).map((c) => ({ ...one(c), replies: unique(subs(c)).map((r) => answer(r, c)) }));
  return reply({ state: done ? "done" : "reading", comments, total, error });
})()
