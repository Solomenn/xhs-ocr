// 图文提取：在 iPhone 的 Scriptable App 里运行。
// 知乎会拒绝服务器，不拒绝 iPhone，所以知乎帖子由这台 iPhone 打开、读出正文，再交给服务器识别图片、收藏。
// 怎么运行：在知乎或小红书 App 里点"分享"→"图文提取"；或者在网页里点"用 iPhone 读取"。
const BASE = "https://xhs.example.com";  // 服务器的网址（在 /iphone 页面复制脚本时自动换成你的）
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

// 打开知乎链接，每秒执行一次服务器上的 zhihu_extract.js，直到读出正文；最多 40 秒
async function readZhihu(link) {
  const script = await new Request(BASE + "/zhihu_extract.js").loadString();
  const web = new WebView();
  await web.loadURL(link);
  for (let i = 0; i < 40; i++) {
    let page = { state: "loading" };
    try {
      page = JSON.parse(await web.evaluateJavaScript(script));
    } catch (error) {
      // 知乎的页面正在自己刷新，等一秒再试
    }
    if (page.state === "ok") return { page, link: await web.evaluateJavaScript("location.href") };
    if (page.state === "login") throw new Error("知乎没有显示这条内容，可能要登录才能看。");
    await wait(1);
  }
  throw new Error("知乎页面 40 秒都没加载出正文。");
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
Script.complete();
