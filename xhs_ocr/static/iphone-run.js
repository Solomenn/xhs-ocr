// 图文提取：在 iPhone 的 Scriptable App 里运行，由粘贴在 Scriptable 里的 xhs_ocr/static/iphone.js 每次运行时从服务器取来执行，BASE 是它定义的服务器网址。
// 知乎会拒绝服务器，不拒绝 iPhone，所以知乎帖子由这台 iPhone 打开、读出正文，再交给服务器识别图片、收藏。
// 怎么运行：在知乎或小红书 App 里点"分享"→"图文提取"；或者在网页里点"用 iPhone 读取"。
const KEY = "xhs-ocr-password";  // 网页密码存在 Scriptable 的钥匙串里，用的是这个名字

async function message(text) {
  const alert = new Alert();
  alert.message = text;
  alert.addAction("好");
  await alert.present();
}

const wait = (seconds) => new Promise((resolve) => Timer.schedule(seconds * 1000, false, resolve));

// 第一次运行时问网页密码，存起来，以后不再问
async function password() {
  if (Keychain.contains(KEY)) return Keychain.get(KEY);
  const alert = new Alert();
  alert.message = "图文提取的网页密码";
  alert.addSecureTextField("密码");
  alert.addAction("好");
  await alert.present();
  const value = alert.textFieldValue(0).trim();
  Keychain.set(KEY, value);
  return value;
}

// 打开知乎链接，每秒执行一次服务器上的 zhihu_extract.js，读出正文：
//   读到了正文 → 返回
//   知乎弹出登录页、验证页，或者 20 秒还没有正文 → 把知乎的页面显示出来，让用户登录或完成验证；用户关掉页面后，重新打开链接再读
//   显示过 2 次还是读不到 → 报错，写明知乎当时显示的是什么
// 例子：第一次运行，知乎跳到登录页 → 显示登录页 → 用户登录，点左上角关掉 → 重新打开链接，读到正文；以后运行已经登录，直接读到
async function readZhihu(link) {
  const script = await new Request(BASE + "/zhihu_extract.js").loadString();
  const web = new WebView();
  for (let shown = 0; ; shown++) {
    await web.loadURL(link);
    for (let i = 0; i < 20; i++) {
      let page = { state: "loading" };
      try {
        page = JSON.parse(await web.evaluateJavaScript(script));
      } catch (error) {
        // 知乎的页面正在自己刷新，等一秒再试
      }
      if (page.state === "ok") return { page, link: await web.evaluateJavaScript("location.href") };
      if (page.state === "login" && i >= 3) break;  // 刚打开时可能先闪一下登录框，等 3 秒还是这样才算
      await wait(1);
    }
    if (shown === 2) break;
    await message("知乎要你登录或验证一下。在下一个页面里做完，再点左上角关掉它，会自动接着读。");
    await web.present(true);
  }
  const seen = await web.evaluateJavaScript("location.href + '\\n' + (document.body ? document.body.innerText.trim().slice(0, 150) : '')");
  throw new Error("还是没读到正文，把这个框截图发给 Claude。知乎显示的是：\n" + seen);
}

async function send(path, body) {
  const request = new Request(BASE + path);
  request.method = "POST";
  request.headers = { "Content-Type": "application/json" };
  request.body = JSON.stringify(body);
  const result = await request.loadJSON();
  if (request.response.statusCode === 200) return;
  if (request.response.statusCode === 401) Keychain.remove(KEY);  // 密码不对：删掉，下次运行重新问
  throw new Error(typeof result.detail === "string" ? result.detail : "服务器没有收下这条内容。");
}

// 显示结果：带着密码登录网页，登录后直接跳到 /?link=...，和在网页里提取时看到的一样
async function show(link, secret) {
  const request = new Request(BASE + "/login");
  request.method = "POST";
  request.headers = { "Content-Type": "application/x-www-form-urlencoded" };
  request.body = `password=${encodeURIComponent(secret)}&next=${encodeURIComponent("/?link=" + encodeURIComponent(link))}`;
  const web = new WebView();
  await web.loadRequest(request);
  await web.present(true);
}

async function main() {
  // 链接来自分享菜单、网页里的"用 iPhone 读取"，都没有时看剪贴板
  const shared = [...args.urls, ...args.plainTexts, args.queryParameters.link || ""].join(" ").trim() || Pasteboard.paste() || "";
  const links = shared.match(/https?:\/\/[^\s，。】]+/g) || [];
  let link = links.find((l) => /zhihu\.com|xhslink\.com|xiaohongshu\.com|rednote\.com/.test(l));
  if (!link) return message("没有找到知乎或小红书的链接。");
  const secret = await password();
  try {
    if (/zhihu\.com/.test(link)) {
      const result = await readZhihu(link);
      link = result.link;
      await send("/api/zhihu-page", { password: secret, link, page: result.page });
    }
    await show(link, secret);
  } catch (error) {
    await message(error.message);
  }
}

await main();
