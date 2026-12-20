// 知乎读取器在页面里执行的脚本，返回一段 JSON：
//   {"state": "login"}   页面跳到了登录页，或者弹出登录框而且页面上没有正文
//   {"state": "loading"} 页面还没加载出正文（例如知乎的反爬检查还在跑），过一秒再试
//   {"state": "ok", "title", "author", "text", "images"}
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
    const item = document.querySelector(".QuestionAnswer-content") || document.querySelector(".AnswerItem");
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
  const images = [];
  for (const img of content.querySelectorAll("img")) {
    const src = img.getAttribute("data-original") || img.getAttribute("data-actualsrc") || img.getAttribute("src") || "";
    if (/^https?:/.test(src) && !/equation|\.svg/.test(src) && !images.includes(src)) images.push(src);
  }
  return JSON.stringify({ state: "ok", title: title || "", author: author || "", text: content.innerText.trim(), images });
})()
