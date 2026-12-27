// 读知乎评论的脚本，在打开着回答或专栏文章的知乎网页里执行。
// Mac 菜单栏（xhs_ocr/menubar.py 的 CommentReader）和服务器（xhs_ocr/zhihu_browser.py 的 read_comments）每隔 0.5 秒执行一次，马上返回一段 JSON：
//   {"state": "loading"}  网页还没打开好（例如知乎的反爬检查还在跑），过 0.5 秒再执行
//   {"state": "login"}    网页跳到了登录页，或者评论接口要求登录
//   {"state": "reading", "comments", "total", "error"}  正在读，comments 是到现在读到的（每 2 秒给一次，其余几次没有 comments）
//   {"state": "done", "comments", "total", "error"}     读完了
//     comments  评论按知乎的"默认"排序（赞多的在前），每条是
//               { author, text, likes, time（发表时间，"2026-12-20 14:03"）, ip（"IP 属地广东"，没有时是空字符串）,
//                 replies: [ { author, replyTo（回复的是谁，没有时是空字符串）, text, likes, time, ip }, … ] }
//     total     知乎显示的评论总数（含回复）
//     error     没读完的原因，读完了是空字符串
//
// 怎么读：调用知乎网页自己用的评论接口（www.zhihu.com/api/v4/comment_v5/…），带着这个网页的登录 cookie：
//   一边一页一页地读评论，每页 20 条
//   一边读回复：最多同时读 3 条评论的回复，赞和回复最多的那条评论先读，每条评论的回复一直读到最后一条
// 总共最多读 5000 条（评论加回复），最多花 5 分钟；到了就停，error 写明原因。
// 某一次请求失败 → 等 1 秒、再等 2 秒各重试一次；还失败 → 跳过这条评论剩下的回复，其余照常读，最后 error 写明原因。
// 评论里的图片不下载，写成"[图片]"；知乎表情本来就是 [捂脸] 这样的文字。
(() => {
  const MAX_COMMENTS = 5000, MAX_MS = 5 * 60 * 1000, REPLY_READERS = 3;
  const API = "https://www.zhihu.com/api/v4/comment_v5/";

  // 评论正文是一小段网页；用 DOMParser 解析（不会加载图片、不会执行里面的脚本），取出文字
  const plain = (html) => {
    const body = new DOMParser().parseFromString(html || "", "text/html").body;
    body.querySelectorAll("img, a.comment_img").forEach((e) => e.replaceWith("[图片]"));
    body.querySelectorAll("br").forEach((e) => e.replaceWith("\n"));
    return body.textContent.trim();
  };
  const time = (seconds) => {
    const d = new Date(seconds * 1000);
    const two = (n) => String(n).padStart(2, "0");
    return `${d.getFullYear()}-${two(d.getMonth() + 1)}-${two(d.getDate())} ${two(d.getHours())}:${two(d.getMinutes())}`;
  };
  // 知乎给的 IP 属地有时只有地名（"广东"），统一写成 "IP 属地广东"
  const ipText = (text) => (!text ? "" : text.startsWith("IP") ? text : `IP 属地${text}`);
  const one = (c) => ({
    author: (c.author && c.author.name) || "",
    text: plain(c.content),
    likes: c.like_count || 0,
    time: c.created_time ? time(c.created_time) : "",
    ip: ipText(((c.comment_tag || []).find((t) => t.type === "ip_info") || {}).text),
  });
  const answer = (c) => ({ ...one(c), replyTo: (c.reply_to_author && c.reply_to_author.name) || "" });

  async function readAll(key, R) {
    const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
    const get = async (url) => {
      for (let attempt = 0; ; attempt++) {
        let problem;
        try {
          const response = await fetch(url.replace(/^http:/, "https:"), { credentials: "include" });
          if (response.ok) return await response.json();
          problem = new Error(`HTTP ${response.status}`);
          problem.login = response.status === 401 || response.status === 403;
        } catch (error) {
          problem = error;
        }
        if (problem.login || attempt === 2) throw problem;
        await wait(1000 * (attempt + 1));
      }
    };
    // 到了条数或时间的上限 → 记下原因，所有正在读的都停
    const full = () => {
      if (R.read >= MAX_COMMENTS) R.limit = "已经读到 5000 条，先停在这里";
      else if (Date.now() - R.began > MAX_MS) R.limit = "读了 5 分钟，先停在这里";
      return Boolean(R.limit);
    };
    const queue = [];  // 还有回复没读的评论：{ id, comment, weight（赞数加回复数） }
    let rootsDone = false;

    const readRoots = async () => {
      let url = `${API}${key}/root_comment?order_by=score&limit=20`;
      try {
        while (url && !full()) {
          const page = await get(url);
          const paging = page.paging || {};
          R.total = (page.counts && page.counts.total_counts) || paging.totals || R.total;
          for (const c of page.data || []) {
            if (R.ids.has(c.id)) continue;
            R.ids.add(c.id);
            // 接口只顺带给前几条回复；还有更多时先放着这几条，等读到完整的再换掉
            const comment = { ...one(c), replies: (c.child_comments || []).map(answer) };
            R.list.push(comment);
            R.read += 1 + comment.replies.length;
            if (c.child_comment_count > comment.replies.length) {
              queue.push({ id: c.id, comment, weight: (c.like_count || 0) + c.child_comment_count });
            }
          }
          url = paging.is_end === false ? paging.next : "";
        }
      } finally {
        rootsDone = true;
      }
    };

    const readReplies = async () => {
      while (!full()) {
        if (!queue.length) {
          if (rootsDone) return;
          await wait(200);
          continue;
        }
        queue.sort((a, b) => b.weight - a.weight);
        const { id, comment } = queue.shift();
        const replies = [], ids = new Set();
        let url = `${API}comment/${id}/child_comment?order_by=ts&limit=20`;
        try {
          while (url && !full()) {
            const page = await get(url);
            for (const c of page.data || []) {
              if (!ids.has(c.id)) { ids.add(c.id); replies.push(answer(c)); }
            }
            if (replies.length >= comment.replies.length) {
              R.read += replies.length - comment.replies.length;
              comment.replies = replies.slice();
            }
            url = page.paging && page.paging.is_end === false ? page.paging.next : "";
          }
        } catch (error) {
          if (error.login) throw error;
          R.error = `有些回复没读到（${error.message || error}）`;
        }
      }
    };

    try {
      await Promise.all([readRoots(), ...Array.from({ length: REPLY_READERS }, readReplies)]);
    } catch (error) {
      if (error.login) R.login = true;
      R.error = error.login ? "知乎要登录才能看评论" : `读到一半出错（${error.message || error}）`;
    }
    R.done = true;
  }

  const href = location.href;
  if (/\/signin|\/account\/unhuman|\/login/.test(href)) return JSON.stringify({ state: "login" });
  let R = window.__zhihuComments;
  if (!R) {
    const article = (href.match(/zhuanlan\.zhihu\.com\/p\/(\d+)/) || [])[1];
    const answerId = (href.match(/\/answer\/(\d+)/) || [])[1];
    // 正文出来了才开始，说明反爬检查已经过了
    if (!(article || answerId) || !document.querySelector(".RichText")) return JSON.stringify({ state: "loading" });
    R = window.__zhihuComments = { list: [], total: 0, read: 0, error: "", limit: "", login: false, done: false, ids: new Set(), began: Date.now(), sentAt: 0 };
    readAll(article ? `articles/${article}` : `answers/${answerId}`, R);
  }
  if (R.done && R.login && !R.list.length) return JSON.stringify({ state: "login" });
  if (!R.done && Date.now() - R.sentAt < 2000) return JSON.stringify({ state: "reading" });
  R.sentAt = Date.now();
  return JSON.stringify({ state: R.done ? "done" : "reading", comments: R.list, total: R.total, error: R.limit || R.error });
})()
