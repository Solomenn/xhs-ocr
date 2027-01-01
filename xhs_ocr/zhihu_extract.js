// 知乎读取器在页面里执行的脚本，返回一段 JSON：
//   {"state": "login"}   页面跳到了登录页，或者弹出登录框而且页面上没有正文
//   {"state": "login", "blocked": true}
//                        知乎拒绝了这次访问：页面上没有文章，只有一段 {"error":{"message":"您当前请求存在异常，暂时限制本次访问……","code":40362}}，
//                        这段话不会自己变成正文，所以不用再等
//   {"state": "loading"} 页面还没加载出正文（例如知乎的反爬检查还在跑），过一秒再试
//   {"state": "loading", "partial": {...}}
//                        正文出来了，评论还在读（见下面的 loadComments），过一秒再试。partial 和下面的 "ok" 一样，只是没有评论，
//                        只在第一次给；iPhone 用它先显示正文，Mac 不用它
//   {"state": "ok", "title", "author", "avatar"（作者头像的网址）, "text", "styles", "images", "comments", "commentsTotal", "commentsError"}
// styles 是正文里的小标题和加粗，按先后排：[{ "h": true, "text": "小标题这一行" }, { "h": false, "text": "加粗的几个字" }, …]，主界面按它画
// text 里每张图片原来所在的位置放一行标记 [[图片1]]、[[图片2]]……，数字是这张图片在 images 里的序号（从 1 开始），
// 主界面按这个标记把图片放回原文里的位置。例子："……如下图。\n\n[[图片1]]\n\n论文的图3b\n\n……"
// comments 是这篇回答或文章下的评论，样子见 loadComments 的注释。
// Mac 菜单栏（xhs_ocr/menubar.py）、服务器（xhs_ocr/zhihu_browser.py）和 iPhone 上的脚本（xhs_ocr/static/iphone-run.js）都用这个文件，在知乎页面里执行。
// 读评论：调用知乎网页自己用的评论接口（www.zhihu.com/api/v4/comment_v5/…），带着这个网页的登录 cookie。
// key 是 "answers/回答号" 或 "articles/文章号"。返回 { list, total, error }：
//   list  评论按知乎的"默认"排序（赞多的在前），每条是
//         { author, avatar（头像的网址）, text, likes, time（发表时间，"2026-12-20 14:03"）, ip（"IP 属地广东"，没有时是空字符串）,
//           replies: [ { author, avatar, replyTo（回复的是谁，没有时是空字符串）, text, likes, time, ip }, … ] }
//   total 知乎显示的评论总数（含回复）
//   error 读到一半出错时的原因，list 里是出错前已经读到的
// 最多读 200 条评论，每条评论最多 100 条回复，总共最多花 20 秒，超出的部分不读。
// 评论里的图片和表情包不下载：图片写成"[图片]"，知乎表情本来就是 [捂脸] 这样的文字。
async function loadComments(key) {
  const api = "https://www.zhihu.com/api/v4/comment_v5/";
  const deadline = Date.now() + 20000;
  const result = { list: [], total: 0, error: "" };
  const get = async (url) => {
    // 没连上（网页显示 "Load failed"）→ 隔 1 秒再试，最多试 3 次
    let response;
    for (let n = 1; !response; n++) {
      try {
        response = await fetch(url.replace(/^http:/, "https:"), { credentials: "include" });
      } catch (error) {
        if (n === 3) throw new Error("没连上知乎的评论");
        await new Promise((resolve) => setTimeout(resolve, 1000));
      }
    }
    // 没登录知乎时评论接口返回 403
    if (response.status === 403) throw new Error("知乎要登录才能看评论");
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    return response.json();
  };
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
    avatar: ((c.author && c.author.avatar_url) || "").replace(/^http:/, "https:"),
    replyTo: (c.reply_to_author && c.reply_to_author.name) || "",
    text: plain(c.content),
    likes: c.like_count || 0,
    time: c.created_time ? time(c.created_time) : "",
    ip: ipText(((c.comment_tag || []).find((t) => t.type === "ip_info") || {}).text),
  });
  try {
    let url = `${api}${key}/root_comment?order_by=score&limit=20`;
    while (url && result.list.length < 200 && Date.now() < deadline) {
      const page = await get(url);
      result.total = (page.paging && page.paging.totals) || result.total;
      for (const c of page.data || []) {
        const comment = one(c);
        delete comment.replyTo;
        comment.replies = (c.child_comments || []).map(one);
        // 接口只顺带给前几条回复；还有更多时，单独读这条评论的回复
        let more = c.child_comment_count > comment.replies.length ? `${api}comment/${c.id}/child_comment?order_by=ts&limit=20` : "";
        if (more) comment.replies = [];
        while (more && comment.replies.length < 100 && Date.now() < deadline) {
          const replies = await get(more);
          comment.replies.push(...(replies.data || []).map(one));
          more = replies.paging && !replies.paging.is_end ? replies.paging.next : "";
        }
        result.list.push(comment);
      }
      url = page.paging && !page.paging.is_end ? page.paging.next : "";
    }
  } catch (error) {
    result.error = String(error.message || error);
  }
  return result;
}

// 页面自带的数据 <script id="js-initialData"> 里这篇回答或文章的全部内容（作者、标题、正文的网页代码）；没有 → null
//   kind 是 "answers" 或 "articles"，id 是回答号或文章号
function dataOf(kind, id) {
  try {
    return JSON.parse(document.getElementById("js-initialData").textContent).initialState.entities[kind][id] || null;
  } catch {
    return null;
  }
}

// 把一段正文的网页内容转成文字：一段一行，段落之间空一行；公式写成 $公式$
// 什么时候用：innerText 读不到字时。innerText 只认画在屏幕上的字，iPhone 的 Scriptable 在看不见的地方打开网页，innerText 可能是空的
function textOf(root) {
  const blocks = /^(P|DIV|FIGURE|FIGCAPTION|UL|OL|LI|BLOCKQUOTE|PRE|H[1-6]|HR|TABLE|TR|SECTION)$/;
  const walk = (node, inPre) => {
    if (node.nodeType === 3) return inPre ? node.data : node.data.replace(/\s+/g, " ");
    if (node.nodeType !== 1 || /^(SCRIPT|STYLE|NOSCRIPT)$/.test(node.tagName)) return "";
    if (node.tagName === "BR") return "\n";
    const tex = node.getAttribute("data-tex") || (/equation/.test(node.getAttribute("src") || "") && node.getAttribute("alt"));
    if (tex) return `$${tex.trim()}$`;
    const inside = [...node.childNodes].map((child) => walk(child, inPre || node.tagName === "PRE")).join("");
    return blocks.test(node.tagName) ? `\n\n${inside}\n\n` : inside;
  };
  return walk(root, false).replace(/[ \t]*\n[ \t]*/g, "\n").replace(/\n{3,}/g, "\n\n").trim();
}

(() => {
  const href = location.href;
  if (/\/signin|\/account\/unhuman|\/login/.test(href)) return JSON.stringify({ state: "login" });
  const isArticle = /zhuanlan\.zhihu\.com\/p\//.test(href);
  let content, title, author;
  if (isArticle) {
    content = document.querySelector(".Post-RichText") || document.querySelector("article .RichText");
    title = (document.querySelector(".Post-Title") || document.querySelector("h1") || {}).innerText;
    const a = document.querySelector(".Post-Author .AuthorInfo-name, .AuthorInfo-name");
    author = a ? a.innerText : "";
  } else {
    // 回答页下面还会接着显示同一个问题的其他回答，所以按链接里的回答号找：
    //   链接是 .../answer/2117264764237881568 → 找 name="2117264764237881568" 的那一篇
    //   页面上还没有这一篇（还在加载） → content 为空，下面返回 loading，过一会儿再读
    const answerId = (href.match(/\/answer\/(\d+)/) || [])[1];
    const item = answerId && document.querySelector(`.AnswerItem[name="${answerId}"]`);
    content = item && item.querySelector(".RichText");
    title = (document.querySelector(".QuestionHeader-title") || {}).innerText;
    const a = item && (item.querySelector('.AuthorInfo meta[itemprop="name"]') || item.querySelector(".AuthorInfo-name"));
    author = a ? (a.content || a.innerText) : "";
  }
  // innerText 读到的字够不够：和页面自带数据里的正文比（都去掉空格和换行再数字数）
  //   够（不少于自带正文的 95%），或者没有自带数据 → 用页面上的正文
  //   不够（一个字都没有，或者缺了代码块等没画出来的部分） → 改用自带数据里的正文
  // 例子：iPhone 上一篇文章全文 5477 字，innerText 只读到 2407 字 → 用自带数据
  const id = (href.match(/\/(?:p|answer)\/(\d+)/) || [])[1];
  const data = dataOf(isArticle ? "articles" : "answers", id);
  const size = (t) => t.replace(/\s/g, "").length;
  let drawn = Boolean(content && content.innerText.trim());
  if (data && data.content) {
    const full = new DOMParser().parseFromString(data.content, "text/html").body;
    full.querySelectorAll("noscript").forEach((e) => e.remove());  // 里面是同一张图片的备用写法，不去掉会重复
    if (!drawn || size(content.innerText) < size(textOf(full)) * 0.95) {
      content = full;
      drawn = false;
    }
  }
  title = title || (data && (data.title || (data.question && data.question.title))) || "";
  author = author || (data && data.author && data.author.name) || "";
  const face = document.querySelector(isArticle ? ".Post-Author img" : `.AnswerItem[name="${id}"] .AuthorInfo img`);
  const avatar = ((data && data.author && data.author.avatarUrl) || (face && face.src) || "").replace(/^http:/, "https:");
  if (!content || !(drawn || textOf(content) || content.querySelector("img"))) {
    const page = document.body ? document.body.innerText.trim() : "";
    if (page.startsWith('{"error"') && /"code":\s*40362\b/.test(page)) return JSON.stringify({ state: "login", blocked: true });
    const loginBox = document.querySelector(".signFlowModal, .SignContainer-content");
    return JSON.stringify({ state: loginBox && !isArticle ? "login" : "loading" });
  }
  // 正文出来以后开始读评论（只开始一次，结果放在 window.__xhsComments）；评论读完以前都返回 loading
  if (!window.__xhsComments) {
    window.__xhsComments = { done: false };
    loadComments(`${isArticle ? "articles" : "answers"}/${id}`).then((r) => { window.__xhsComments = { done: true, ...r }; });
  }
  const { done, given, list: comments = [], total: commentsTotal = 0, error: commentsError = "" } = window.__xhsComments;
  if (!done && given) return JSON.stringify({ state: "loading" });
  window.__xhsComments.given = true;
  // 图片地址：原图在 data-original，其次 data-actualsrc，最后才是 src；跳过公式图片和 data: 开头的占位图
  // 每收下一张图片，就在它前面临时插一段文字"[[图片 序号]]"，读完正文再删掉这些临时插的段落
  const images = [];
  const markers = [];
  for (const img of content.querySelectorAll("img")) {
    const src = img.getAttribute("data-original") || img.getAttribute("data-actualsrc") || img.getAttribute("src") || "";
    if (!/^https?:/.test(src) || /equation|\.svg/.test(src) || images.includes(src)) continue;
    images.push(src);
    const marker = document.createElement("p");
    marker.textContent = `[[图片${images.length}]]`;
    const place = img.closest("figure") || img;
    place.parentNode.insertBefore(marker, place);
    markers.push(marker);
  }
  const text = drawn ? content.innerText.trim() : textOf(content);
  markers.forEach((m) => m.remove());
  const styles = [];
  for (const e of content.querySelectorAll("h1, h2, h3, h4, h5, h6, b, strong")) {
    const h = /^H/.test(e.tagName);
    if (!h && e.parentElement.closest("h1, h2, h3, h4, h5, h6, b, strong")) continue;  // 外面一层已经算过了
    for (const line of textOf(e).split("\n")) if (line.trim()) styles.push({ h, text: line.trim() });
  }
  const page = {
    state: "ok", title: title || "", author: author || "", avatar, text, styles, images, comments, commentsTotal, commentsError,
  };
  return JSON.stringify(done ? page : { state: "loading", partial: { ...page, commentsPending: true } });
})()
