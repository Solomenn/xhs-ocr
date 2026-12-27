// 知乎读取器在页面里执行的脚本，返回一段 JSON：
//   {"state": "login"}   页面跳到了登录页，或者弹出登录框而且页面上没有正文
//   {"state": "loading"} 页面还没加载出正文（例如知乎的反爬检查还在跑），过一秒再试
//   {"state": "ok", "title", "author", "text", "images"}
// text 里每张图片原来所在的位置放一行标记 [[图片1]]、[[图片2]]……，数字是这张图片在 images 里的序号（从 1 开始），
// 主界面按这个标记把图片放回原文里的位置。例子："……如下图。\n\n[[图片1]]\n\n论文的图3b\n\n……"
// 评论不在这里读，由 xhs_ocr/zhihu_comments.js 另外读，这样正文不用等评论。
// Mac 菜单栏（xhs_ocr/menubar.py）和服务器（xhs_ocr/zhihu_browser.py）都读这个文件，在知乎页面里执行。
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
  if (!content) {
    const loginBox = document.querySelector(".signFlowModal, .SignContainer-content");
    return JSON.stringify({ state: loginBox && !isArticle ? "login" : "loading" });
  }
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
  const text = content.innerText.trim();
  markers.forEach((m) => m.remove());
  return JSON.stringify({ state: "ok", title: title || "", author: author || "", text, images });
})()
