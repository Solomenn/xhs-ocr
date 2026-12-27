// 菜单栏小窗口（index.html）和主界面（library.html）共用的代码：图标、按钮、复制、把一个帖子画成卡片。

const ICON = {
  copy: '<svg viewBox="0 0 24 24"><rect x="9" y="9" width="11" height="11" rx="2"/><path d="M5 15V6a2 2 0 0 1 2-2h9"/></svg>',
  all: '<svg viewBox="0 0 24 24"><path d="M8 4h8M6 8h12"/><rect x="4" y="12" width="16" height="8" rx="2"/></svg>',
  image: '<svg viewBox="0 0 24 24"><rect x="3" y="4" width="18" height="16" rx="2"/><circle cx="9" cy="10" r="2"/><path d="M21 16l-5-5-8 9"/></svg>',
  ok: '<svg viewBox="0 0 24 24"><path d="M5 12l5 5 9-10"/></svg>',
  star: '<svg viewBox="0 0 24 24"><path d="M12 3.5l2.6 5.3 5.9.9-4.3 4.1 1 5.8L12 16.9l-5.2 2.7 1-5.8-4.3-4.1 5.9-.9z"/></svg>',
  starFilled: '<svg viewBox="0 0 24 24" class="filled"><path d="M12 3.5l2.6 5.3 5.9.9-4.3 4.1 1 5.8L12 16.9l-5.2 2.7 1-5.8-4.3-4.1 5.9-.9z"/></svg>',
  books: '<svg viewBox="0 0 24 24"><path d="M4 5h4v14H4zM10 5h4v14h-4z"/><path d="M16.5 5.5l3.8 1-3.5 13-3.8-1z"/></svg>',
  trash: '<svg viewBox="0 0 24 24"><path d="M4 7h16M10 11v6M14 11v6M6 7l1 13h10l1-13M9 7V4h6v3"/></svg>',
  open: '<svg viewBox="0 0 24 24"><path d="M14 4h6v6M20 4l-9 9M18 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5"/></svg>',
  rich: '<svg viewBox="0 0 24 24"><rect x="3" y="3" width="8" height="8" rx="1.5"/><path d="M14 5h7M14 9h7M3 15h18M3 19h18"/></svg>',
  folder: '<svg viewBox="0 0 24 24"><path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/></svg>',
  pencil: '<svg viewBox="0 0 24 24"><path d="M4 20h4L19 9l-4-4L4 16z"/></svg>',
  close: '<svg viewBox="0 0 24 24"><path d="M6 6l12 12M18 6L6 18"/></svg>',
  person: '<svg viewBox="0 0 24 24"><circle cx="12" cy="8" r="4"/><path d="M4 20c1.5-4 4.5-6 8-6s6.5 2 8 6"/></svg>',
};

// 在菜单栏程序的窗口里打开时，xhs_ocr/menubar.py 提供了 webkit.messageHandlers.app：
// 复制、打开主界面、登录知乎、在浏览器里打开原帖，都交给它做。
// 在浏览器里打开时没有它，复制用浏览器自己的剪贴板接口，其余的按钮不显示。
const native = window.webkit && window.webkit.messageHandlers && window.webkit.messageHandlers.app;

// 图片下载完或下载失败时给它加上 loaded，xhs_ocr/static/motion.css 让加上 loaded 的图片从透明淡入
// （在 document 上听，不管图片是哪里放进页面的都能听到；load 和 error 事件不冒泡，所以第三个参数写 true）
// 小窗口里（#result 里面）的图片：加 loaded 之前是 3:4 占位的高度，加了以后变成真实高度；
// 先量出两个高度，再用 0.35 秒从占位的高度变到真实的高度（系统打开了"减弱动态效果"时直接变）
const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)");
for (const type of ["load", "error"]) {
  document.addEventListener(type, (e) => {
    const img = e.target;
    if (img.tagName !== "IMG" || img.classList.contains("loaded")) return;
    const before = img.offsetHeight;
    img.classList.add("loaded");
    const after = img.offsetHeight;
    if (img.closest("#result") && before && after && before !== after && !reduceMotion.matches) {
      img.animate([{ height: before + "px", objectFit: "cover" }, { height: after + "px", objectFit: "cover" }],
        { duration: 350, easing: "cubic-bezier(.22, 1, .36, 1)" });
    }
  }, true);
}

function tell(message) {
  if (native) native.postMessage(message);
}

async function copyText(text) {
  if (native) return tell({ action: "copy-text", text });
  await navigator.clipboard.writeText(text);
}

async function copyImage(img) {
  if (native) return tell({ action: "copy-image", src: img.getAttribute("src") });
  // 浏览器的剪贴板只收 PNG：先把图片画到画布上，再从画布导出 PNG
  const png = new Promise((resolve, reject) => {
    const canvas = document.createElement("canvas");
    canvas.width = img.naturalWidth;
    canvas.height = img.naturalHeight;
    canvas.getContext("2d").drawImage(img, 0, 0);
    canvas.toBlob((blob) => (blob ? resolve(blob) : reject(new Error("图片转换失败"))), "image/png");
  });
  await navigator.clipboard.write([new ClipboardItem({ "image/png": png })]);
}

// 一个只有图标的按钮。点了以后 onClick 正常结束 → 图标变成对勾 1.2 秒（flash 为 false 时不变）
function button(icon, title, onClick, flash = true) {
  const b = document.createElement("button");
  b.type = "button";
  b.title = title;
  b.innerHTML = icon;
  b.onclick = async () => {
    try {
      await onClick(b);
      if (!flash) return;
      b.innerHTML = ICON.ok;
      b.classList.add("done");
      setTimeout(() => { b.innerHTML = icon; b.classList.remove("done"); }, 1200);
    } catch (e) {
      if (window.setStatus) window.setStatus("出错了：" + e.message, true);
    }
  };
  return b;
}

const SOURCE_NAME = { xhs: "小红书", zhihu: "知乎" };

// 知乎正文里每张图片原来的位置有一行标记 [[图片1]]、[[图片2]]……（xhs_ocr/zhihu_extract.js 放的）。
// 显示和复制正文时去掉这些标记；主界面（library.html）按标记把图片放回原位。
function plainText(text) {
  return (text || "").replace(/\n*\[\[图片\d+\]\]\n*/g, "\n\n").replace(/\n{3,}/g, "\n\n").trim();
}

// 去掉小红书的话题标签（"#保持美丽的秘诀" 这种：行首或空格后面的 # 加一串不含空格的字），去完变空的行也删掉。
// 正文默认不显示、不复制这些标签；收藏里照样保存，搜索照样能搜到。
// 例子："今天的穿搭\n#穿搭 #日常" → "今天的穿搭"；"学 C# 编程" 里的 # 前面不是空格，不动
function stripTags(text) {
  return (text || "")
    .split("\n")
    .map((line) => line.replace(/(^|\s)#[^\s#]+(?=\s|$)/g, "$1").replace(/\s+$/, ""))
    .filter((line, i, all) => line.trim() || (i > 0 && all[i - 1].trim()))
    .join("\n")
    .trim();
}

// 图上识别出的文字：DeepSeek 常在每行之间多空一行，显示和复制时去掉空行，一行接一行
function ocrText(text) {
  return (text || "").replace(/\n\s*\n+/g, "\n").trim();
}

// 每张图开头和前一张图开头一样的几行（例如每张图上都印着的标题"女生去土味的 / 6个习惯"）只在第一张图显示。
// texts：每张图识别出的文字（已经过 ocrText）；返回去掉重复开头之后的文字，张数不变。
// 比较时不看空格和换行：同一个标题，DeepSeek 有时排成一行"女生去土味的6个习惯"，有时排成两行，都算一样。
// 例子：第 1 张 "女生去土味的6个习惯\n1.头发\n……"，第 2 张 "女生去土味的\n6个习惯\n2.穿搭\n……"
//      → 第 2 张的前两行拼起来"女生去土味的6个习惯"是第 1 张的开头 → 第 2 张显示成 "2.穿搭\n……"
// 比较时用的是前一张原来的文字，所以第 3 张也照样去掉；一张图至少留最后一行，不会整张变空
function dropRepeatedHeads(texts) {
  const squash = (t) => (t || "").replace(/\s/g, "");
  return texts.map((text, i) => {
    if (i === 0 || !text) return text;
    const prev = squash(texts[i - 1]);
    const lines = text.split("\n");
    let cut = 0;      // 去掉前 cut 行
    let head = "";    // 前 k 行去掉空白后拼起来
    for (let k = 0; k < lines.length - 1; k++) {
      head += squash(lines[k]);
      if (!prev.startsWith(head)) break;
      if (head) cut = k + 1;
    }
    // 只去掉"整行都和前一张开头一样"的部分，并且至少要有 4 个字一样，避免只因为开头一两个字相同就删掉
    return head && cut && squash(lines.slice(0, cut).join("")).length >= 4 ? lines.slice(cut).join("\n") : text;
  });
}

// 把一张图片放进 pic 里，并让它能复制：
//   在 Mac 菜单栏程序里 → 右键点图片直接复制，图片上闪一下"已复制"，不放复制按钮
//   在浏览器里（例如 iPhone，没有右键）→ 图片右上角放一个复制按钮
function addCopyableImage(pic, img) {
  pic.append(img);
  if (!native) {
    // 图片下载完以后才显示复制按钮：没下载完时图片的宽和高都是 0，复制会报"图片转换失败"
    const b = button(ICON.image, "复制图片", () => copyImage(img));
    const showButton = () => { b.style.display = ""; };
    if (!(img.complete && img.naturalWidth)) {
      b.style.display = "none";
      img.addEventListener("load", showButton, { once: true });
    }
    pic.append(b);
    return;
  }
  img.title = "右键复制图片";
  img.addEventListener("contextmenu", async (event) => {
    event.preventDefault();
    if (!img.naturalWidth) return;  // 图片还没下载完
    await copyImage(img);
    const tip = document.createElement("div");
    tip.className = "copied";
    tip.textContent = "已复制";
    pic.append(tip);
    setTimeout(() => tip.remove(), 1000);
  });
}

// "复制全部文字"复制出来的内容：正文和每张图上的文字分开，各自带一行标题。
// body：标题加正文；imageTexts：每张图上的文字（没识别出文字的图是空字符串，跳过）
// 例子："正文\n女生悄悄变美的6个习惯！\n#保持美丽的秘诀……\n\n图 2 上的文字\n1.头发\n发质很影响……"
function joinAllText(body, imageTexts) {
  const parts = [`正文\n${body}`];
  imageTexts.forEach((t, i) => { if (t) parts.push(`图 ${i + 1} 上的文字\n${t}`); });
  return parts.join("\n\n");
}

// "复制全部图文"要复制的内容，按原帖里的顺序排好：每一项是 {text: 一段文字} 或 {image: 图片地址}。
//   最前面是标题（title 为 true）
//   正文每一行一段（去掉话题标签）；知乎正文里 [[图片N]] 那一行换成第 N 张图片，图片后面紧跟这张图上识别出的文字
//   没放进正文的图片（小红书的图片都是这样）依次放在正文后面，每张图片后面紧跟它上面的文字
// imageTexts：每张图片上识别出的文字（没识别出的是空字符串）；和主界面显示的一样，先去空行、去掉和前一张重复的开头
// 例子（小红书）：[{标题}, {正文第 1 段}, {正文第 2 段}, {图片 1}, {图 1 上的文字}, {图片 2}, {图 2 上的文字}……]
function richBlocks(note, imageTexts) {
  const blocks = note.title ? [{ text: note.title, title: true }] : [];
  const texts = dropRepeatedHeads(imageTexts.map(ocrText));
  const placed = new Set();
  const addImage = (i) => {
    blocks.push({ image: note.images[i] });
    if (texts[i]) blocks.push({ text: texts[i] });
    placed.add(i);
  };
  for (const para of stripTags(note.desc).split(/\n+/)) {
    const mark = para.trim().match(/^\[\[图片(\d+)\]\]$/);
    if (mark) {
      const i = Number(mark[1]) - 1;
      if (i < note.images.length && !placed.has(i)) addImage(i);
    } else if (para.trim()) {
      blocks.push({ text: para.trim() });
    }
  }
  note.images.forEach((_, i) => { if (!placed.has(i)) addImage(i); });
  return blocks;
}

// 把 richBlocks 排好的图文一次放进剪贴板，粘贴到备忘录、Pages、Word、Obsidian 等能放图片的地方，图片和文字都在、顺序不变：
//   在 Mac 菜单栏程序里 → 交给 xhs_ocr/menubar.py 的 copy_rich
//   在浏览器里（例如 iPhone）→ 写一段网页格式（图片直接嵌在里面）和一份纯文字进剪贴板
async function copyRich(blocks) {
  if (native) return tell({ action: "copy-rich", blocks });
  const escape = (t) => t.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/\n/g, "<br>");
  const dataUrl = async (src) => {
    const blob = await (await fetch(src)).blob();
    return new Promise((resolve) => { const r = new FileReader(); r.onload = () => resolve(r.result); r.readAsDataURL(blob); });
  };
  // Safari 要求点按钮时立刻调用 clipboard.write，所以图片的下载放在传进去的 Promise 里
  const html = (async () => {
    const parts = [];
    for (const b of blocks) {
      if (b.image) parts.push(`<p><img src="${await dataUrl(b.image)}" style="max-width:100%"></p>`);
      else parts.push(b.title ? `<h1>${escape(b.text)}</h1>` : `<p>${escape(b.text)}</p>`);
    }
    return new Blob([parts.join("\n")], { type: "text/html" });
  })();
  const plain = blocks.filter((b) => b.text).map((b) => b.text).join("\n\n");
  await navigator.clipboard.write([new ClipboardItem({ "text/html": html, "text/plain": new Blob([plain], { type: "text/plain" }) })]);
}

// 评论（note.comments，每条的样子见 xhs_ocr/zhihu_comments.js 开头的注释；小红书的样子一样）
// 复制时的文字：每条评论一段，第一行"作者（IP 属地）· 时间 · 赞 N"，下一行是评论；回复缩进两格，写成"作者 回复 某某"
// 还没读全时第一行写明读到了几条，例如"评论 412 条（读到 120 条）"
// 例子："评论 21 条\n\n梁非凡 · 2026-12-19 10:02 · 赞 37\n文化工作者要有文化\n  Hongssd 回复 养猪就用金坷垃 · …\n  这种稿子……"
function commentLine(c, isReply) {
  const who = isReply && c.replyTo ? `${c.author} 回复 ${c.replyTo}` : c.author;
  return [who + (c.ip ? `（${c.ip}）` : ""), c.time, c.likes ? `赞 ${c.likes}` : ""].filter(Boolean).join(" · ");
}
function countComments(comments) {  // 评论加回复一共几条
  return (comments || []).reduce((n, c) => n + 1 + c.replies.length, 0);
}
function commentsText(note) {
  const read = countComments(note.comments), total = Math.max(note.comments_total || 0, read);
  const parts = [`评论 ${total} 条` + (read < total ? `（读到 ${read} 条）` : "")];
  for (const c of note.comments) {
    const lines = [commentLine(c, false), c.text];
    for (const r of c.replies) lines.push("  " + commentLine(r, true), "  " + r.text.replace(/\n/g, "\n  "));
    parts.push(lines.join("\n"));
  }
  return parts.join("\n\n");
}

// 把评论画进 box，评论还在后台读时，读到新的就补进去。box 是一个空元素；没有评论、也没有在读时，box 藏起来。
//   正在读     → 标题写"评论 412 条，正在读（已读到 120 条）"
//   读完了     → 标题写"评论 N 条"（N 是网站显示的总数，含回复）；读到的比总数少时，后面注明读到了几条，有原因的写上原因
//   一条都没读到，有原因 → 只写一行原因和怎么办；原因是没登录时，后面放一个登录按钮（loginButton）
// 标题右边的按钮复制到现在读到的全部评论（commentsText）。open 为 false 时整块收起，点标题展开。
// onChange({ state, read, total, error })：每次有变化时调用，小窗口用它把评论读到哪了写在最上面。
//   state 是 "reading"、"login"、"done"（见 xhs_ocr/server.py 的 COMMENTS），或者 "none"（没有在读这个帖子的评论）
// 返回 reread()：登录以后调用它，重新读一次评论；上一次不是因为没登录而停下的话，什么都不做
function loginButton(source) {  // 打开登录窗口的按钮，只在 Mac 菜单栏程序里用
  const b = document.createElement("button");
  b.type = "button";
  b.className = "text-button";
  b.textContent = `登录${SOURCE_NAME[source]}`;
  b.onclick = () => tell({ action: `${source}-login` });
  return b;
}
function commentsBlock(note, box, open, onChange = () => {}) {
  const block = document.createElement("details");
  block.className = "comments";
  block.open = open;
  const summary = document.createElement("summary");
  const label = document.createElement("span");
  const copy = button(ICON.copy, "复制全部评论", () => copyText(commentsText(note)));
  copy.addEventListener("click", (e) => e.preventDefault());  // 点按钮不展开 / 收起
  summary.append(label, copy);
  block.append(summary);
  const line = document.createElement("div");
  line.className = "comments none";

  const item = (c, isReply) => {
    const div = document.createElement("div");
    div.className = isReply ? "cm reply" : "cm";
    const who = document.createElement("div");
    who.className = "who";
    who.textContent = commentLine(c, isReply);
    const text = document.createElement("div");
    text.className = "txt";
    text.textContent = c.text;
    div.append(who, text);
    return div;
  };
  // 已经画出来的评论：drawn[i] = { div: 第 i 条评论的元素, replies: 画的时候它有几条回复 }
  // 收起时不画，展开时才画；有新评论时只画新的，回复变多了的那条重画，其余不动
  const drawn = [];
  const draw = () => {
    if (!block.open) return;
    // 记住屏幕上第一条完整露出来的评论在哪，画完再滚回去，免得上面插进新回复时正在看的内容往下跑
    const seen = drawn.findIndex((d) => d.div.getBoundingClientRect().top >= 0);
    const before = seen > 0 ? drawn[seen].div.getBoundingClientRect().top : null;
    note.comments.forEach((c, i) => {
      if (drawn[i] && drawn[i].replies === c.replies.length) return;
      const div = item(c, false);
      div.append(...c.replies.map((r) => item(r, true)));
      if (drawn[i]) drawn[i].div.replaceWith(div);
      else block.append(div);
      drawn[i] = { div, replies: c.replies.length };
    });
    if (before !== null) window.scrollBy(0, drawn[seen].div.getBoundingClientRect().top - before);
  };
  block.addEventListener("toggle", draw);

  let state = "reading";
  const show = () => {
    const error = note.comments_error || "";
    const read = countComments(note.comments);
    const total = Math.max(note.comments_total || 0, read);
    box.hidden = !read && !error && state !== "reading";
    onChange({ state, read, total, error });
    if (!read) {
      const canLogin = state === "login" && native;
      line.textContent = state === "reading" ? "正在读评论…"
        : `评论没读到：${error}。` + (canLogin ? "" : "重新读取一次这个帖子的链接，会再读一次评论。");
      if (canLogin) line.append(loginButton(note.source));
      if (line.parentNode !== box) box.replaceChildren(line);
      return;
    }
    copy.title = read < total ? `复制已经读到的 ${read} 条评论` : "复制全部评论";
    label.textContent = `评论 ${total} 条` + (state === "reading" ? `，正在读（已读到 ${read} 条）`
      : read < total ? `（读到 ${read} 条${error ? "：" + error : ""}）` : "");
    if (block.parentNode !== box) box.replaceChildren(block);
    draw();
  };

  // 每秒问一次 /api/comments/帖子 ID，直到读完；404（没有在读，例如以前收藏的帖子）或者页面换成别的帖子了 → 不再问
  let version = -1;
  const watch = async () => {
    do {
      try {
        const res = await fetch(`/api/comments/${note.id}?version=${version}`);
        if (res.status === 404) { state = window.__commentsState = "none"; show(); break; }
        const data = await res.json();
        if (!box.isConnected) return;
        state = data.state;
        version = data.version;
        // 收藏里已有的评论比现在读到的多 → 先留着已有的
        if (data.comments && countComments(data.comments) >= countComments(note.comments)) {
          note.comments = data.comments;
          note.comments_total = data.total;
          note.comments_error = data.error;
        }
      } catch { /* 这一次没问到，下次再问 */ }
      window.__commentsState = state;  // GitHub Actions 自动测试读它
      show();
      if (state === "reading") await new Promise((resolve) => setTimeout(resolve, 1000));
    } while (state === "reading" && box.isConnected);
  };
  window.__commentsState = "reading";
  show();
  watch();
  return async () => {
    if (state !== "login") return;
    await fetch(`/api/comments/${note.id}`, { method: "POST" });
    version = -1;
    state = "reading";
    note.comments_error = "";
    show();
    watch();
  };
}

// 每隔 0.4 秒问一次 /api/progress/帖子 ID（返回什么见 xhs_ocr/server.py 的 progress），直到每张图片都有结果：
//   第 i 张图片能显示了 → 调用一次 onImage(i)
//   第 i 张图上的文字识别完了，或者出错了 → 调用一次 onText(i, 文字, 出错原因)
// alive() 返回 false（页面已经换成别的帖子）→ 不再问
async function watchProgress(id, alive, onImage, onText) {
  const shown = new Set(), settled = new Set();
  while (alive()) {
    let items = null;
    try {
      const res = await fetch(`/api/progress/${id}`);
      if (res.ok) items = await res.json();
      else if (res.status === 404) return;
    } catch { /* 这一次没问到，下次再问 */ }
    if (items && alive()) {
      items.forEach((item, i) => {
        if (item.image && !shown.has(i)) { shown.add(i); onImage(i); }
        if ((item.text !== null || item.error) && !settled.has(i)) { settled.add(i); onText(i, item.text, item.error); }
      });
      if (settled.size === items.length) return;
    }
    await new Promise((resolve) => setTimeout(resolve, 400));
  }
}

// 把一个帖子画进 root：先是正文卡片，再是每张图片一张卡片（图片 + 图片上识别出的文字）。
// note.texts 有值（主界面里的收藏）→ 直接显示这些文字；
// note.texts 没有值（小窗口里刚读取的帖子）→ 用 watchProgress 等，哪张图片下载完、识别完，就先显示哪张。
// tools 是正文卡片右上角额外的按钮（收藏、删除、打开原帖）；onComments 是评论有变化时调用的函数（commentsBlock 的 onChange）。
// 返回 result = { texts, allText, done, rereadComments }：texts[0] 是正文，texts[i + 1] 是第 i 张图片的文字；
// allText() 返回"复制全部文字"要复制的内容（见 joinAllText）；done 在所有图片都识别完时结束；
// rereadComments() 在登录以后重新读一次评论。
function renderNote(root, note, tools = [], onComments = undefined) {
  root.innerHTML = "";
  const body = [note.title, stripTags(plainText(note.desc))].filter(Boolean).join("\n\n");
  const texts = [body];  // texts[0] 是正文，texts[i + 1] 是第 i 张图片上的文字
  const allText = () => joinAllText(body, texts.slice(1).map((t) => t || ""));

  const card = document.createElement("div");
  card.className = "card";
  const toolbar = document.createElement("div");
  toolbar.className = "tools";
  toolbar.append(
    ...tools,
    // 复制全部图文：图片还在识别时先等识别完，再复制
    button(ICON.rich, "复制全部图文（正文、图片和图上的文字，按原来的顺序）", async () => {
      await result.done;
      await copyRich(richBlocks(note, note.images.map((_, i) => texts[i + 1] || "")));
    }),
    button(ICON.all, "复制全部文字（正文 + 所有图片上的文字）", () => copyText(allText())),
    button(ICON.copy, "复制正文", () => copyText(body)),
  );
  const h1 = document.createElement("h1");
  h1.textContent = note.title || "（无标题）";
  const meta = document.createElement("div");
  meta.className = "muted small";
  meta.textContent = [SOURCE_NAME[note.source], note.author, note.saved_at && "收藏于 " + note.saved_at].filter(Boolean).join(" · ");
  const desc = document.createElement("div");
  desc.className = "text";
  desc.textContent = stripTags(plainText(note.desc));
  card.append(toolbar, h1, meta, desc);
  root.append(card);

  const result = { texts, allText, done: null, rereadComments: null };
  const rows = note.images.map((src, i) => {
    const row = document.createElement("div");
    row.className = "card row";
    const pic = document.createElement("div");
    pic.className = "pic";
    const img = document.createElement("img");
    if (note.texts) img.src = src;  // 刚读取的帖子等图片下载完再放（下面的 watchProgress）
    img.alt = `第 ${i + 1} 张图片`;
    addCopyableImage(pic, img);
    const text = document.createElement("div");
    text.className = "text";
    const rowTools = document.createElement("div");
    rowTools.className = "tools";
    row.append(pic, text, rowTools);
    root.append(row);

    const show = (raw) => {
      const t = ocrText(raw);
      texts[i + 1] = t;
      if (!note.texts) text.classList.add("appear");  // 刚识别完的文字换掉转圈时淡入；收藏里的文字本来就有，不用
      if (t) {
        text.textContent = t;
        rowTools.append(button(ICON.copy, "复制这张图上的文字", () => copyText(t)));
      } else {
        text.innerHTML = '<span class="muted">这张图上没有识别出文字</span>';
      }
    };
    if (note.texts) {
      show(note.texts[i]);
    } else {
      text.innerHTML = '<div class="spin"></div>';
    }
    const fail = (error) => {
      text.classList.add("appear");
      text.innerHTML = '<span class="muted"></span>';
      text.firstChild.textContent = error;
    };
    return { row, img, src, show, fail };
  });
  // 评论放在最后，默认收起
  const box = document.createElement("div");
  box.className = "card";
  root.append(box);
  result.rereadComments = commentsBlock(note, box, false, onComments);
  result.done = note.texts || !rows.length ? Promise.resolve() : watchProgress(
    note.id,
    () => rows[0].row.isConnected,
    (i) => { rows[i].img.src = rows[i].src; },
    (i, text, error) => (error ? rows[i].fail(error) : rows[i].show(text)),
  );
  return result;
}
