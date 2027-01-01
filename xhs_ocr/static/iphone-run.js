// 图文提取的手机端：在 iPhone 的 Scriptable App 里运行，由粘贴在 Scriptable 里的 xhs_ocr/static/iphone.js 每次运行时从服务器取来执行，BASE 是它定义的服务器网址。
// 页面和电脑端一样（都是 xhs_ocr/static/index.html），收藏也是服务器上同一份，只有知乎的读法不同：
//   小红书链接 → 服务器读
//   知乎链接   → 知乎会拒绝服务器，不拒绝 iPhone，所以这台 iPhone 在后台打开它、读出正文，发给服务器，页面自动显示
// 页面和这个脚本怎么配合：页面遇到知乎链接，把它放进 window.phoneWanted；这个脚本每 0.5 秒看一次，有就去读，读完调用页面的 window.phoneDone
const KEY = "xhs-ocr-password";  // 网页密码存在 Scriptable 的钥匙串里，用的是这个名字
const LAST = "xhs-ocr-last";  // 上一次从剪贴板读的链接，也存在钥匙串里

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

// 在后台打开知乎链接，每 0.5 秒执行一次服务器上的 zhihu_extract.js：
//   读到了正文 → 返回 { page, link }
//   连着 3 秒都是登录页或验证页 → 返回 { login: true }
//   45 秒还没读到 → 报错，写明知乎当时显示的是什么
async function readZhihu(link) {
  const script = await new Request(BASE + "/zhihu_extract.js").loadString();
  const web = new WebView();
  // 网页一直加载不完时最多等 15 秒：正文往往已经有了，先去读
  await Promise.race([web.loadURL(link), wait(15)]);
  let asked = 0;
  for (let i = 0; i < 90; i++) {
    let page = { state: "loading" };
    try {
      page = JSON.parse(await web.evaluateJavaScript(script));
    } catch (error) {
      // 知乎的页面正在自己刷新，等一下再试
    }
    if (page.state === "ok") return { page, link: await web.evaluateJavaScript("location.href") };
    asked = page.state === "login" ? asked + 1 : 0;
    if (asked === 6) return { login: true };
    await wait(0.5);
  }
  const seen = await web.evaluateJavaScript("location.href + ' ' + (document.body ? document.body.innerText.trim().slice(0, 80) : '')");
  throw new Error("没读到正文，知乎显示的是：" + seen);
}

async function send(path, body) {
  const request = new Request(BASE + path);
  request.method = "POST";
  request.headers = { "Content-Type": "application/json" };
  request.body = JSON.stringify(body);
  const result = await request.loadJSON();
  if (request.response.statusCode !== 200) throw new Error(typeof result.detail === "string" ? result.detail : "服务器没有收下这条内容。");
}

// 在 web 里打开图文提取的页面（path 是 "/?app=1" 或 "/?app=1&link=..."），带着密码登录；返回密码对不对
async function open(web, path, secret) {
  const request = new Request(BASE + "/login");
  request.method = "POST";
  request.headers = { "Content-Type": "application/x-www-form-urlencoded" };
  request.body = `password=${encodeURIComponent(secret)}&next=${encodeURIComponent(path)}`;
  await web.loadRequest(request);
  return (await web.evaluateJavaScript("location.pathname")) !== "/login";
}

// 读一条知乎链接，发给服务器，再让页面显示它。知乎要登录时，在同一个窗口里打开知乎的登录页，用户登录完自动接着读
async function handle(web, link, secret, isClosed) {
  let result = await readZhihu(link);
  if (result.login) {
    await web.loadURL("https://www.zhihu.com/signin?next=%2F");
    while (/signin|unhuman|\/login/.test(await web.evaluateJavaScript("location.href").catch(() => "signin"))) {
      if (isClosed()) return;
      await wait(1);
    }
    result = await readZhihu(link);
    if (result.login) {
      await open(web, "/?app=1", secret);
      throw new Error("登录后知乎还是没有显示这条内容。");
    }
    await send("/api/zhihu-page", { password: secret, link: result.link, page: result.page });
    await open(web, "/?app=1&link=" + encodeURIComponent(result.link), secret);
    return;
  }
  await send("/api/zhihu-page", { password: secret, link: result.link, page: result.page });
  await web.evaluateJavaScript("window.phoneDone(''); 1");  // 最后写 1：phoneDone 返回 Promise，苹果的网页窗口不认这种返回值，会当成出错
}

// 一开始打开哪个页面：
//   分享菜单或网页传来了链接 → 直接提取它
//   没有传来链接，剪贴板里有一条新的知乎或小红书链接 → 提取它（和 Mac 上点菜单栏图标一样）
//   都没有，或者剪贴板里的链接上次已经读过 → 打开空的提取页面
function firstLink() {
  const find = (text) => (text.match(/https?:\/\/[^\s，。】]+/g) || []).find((l) => /zhihu\.com|xhslink\.com|xiaohongshu\.com|rednote\.com/.test(l)) || "";
  const shared = find([...args.urls, ...args.plainTexts, args.queryParameters.link || ""].join(" "));
  if (shared) return shared;
  const copied = find(Pasteboard.paste() || "");
  if (!copied || (Keychain.contains(LAST) && Keychain.get(LAST) === copied)) return "";
  Keychain.set(LAST, copied);
  return copied;
}

async function main() {
  const link = firstLink();
  const web = new WebView();
  let secret = await password();
  while (!(await open(web, "/?app=1" + (link && "&link=" + encodeURIComponent(link)), secret))) {
    Keychain.remove(KEY);  // 密码不对：删掉，重新问
    await message("密码不对");
    secret = await password();
    if (!secret) return;
  }
  let closed = false;
  const showing = web.present(true).then(() => { closed = true; });
  while (!closed) {
    // 页面正在跳转时执行不了，当作没有新链接
    const wanted = await web.evaluateJavaScript("(() => { const l = window.phoneWanted || ''; window.phoneWanted = ''; return l; })()").catch(() => "");
    if (wanted) {
      try {
        await handle(web, wanted, secret, () => closed);
      } catch (error) {
        if (!closed) await web.evaluateJavaScript(`window.phoneDone(${JSON.stringify(error.message)}); 1`).catch(() => {});
      }
    }
    await wait(0.5);
  }
  await showing;
}

await main();
