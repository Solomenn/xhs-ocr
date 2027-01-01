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

// 读知乎只用这一个窗口，登录也在这个窗口里：换一个新窗口的话，登录状态不一定跟过去
const zhihu = new WebView();
const NEED_LOGIN = "知乎要登录或验证一下";

// 在 zhihu 这个窗口里打开链接（不显示出来），每 0.5 秒执行一次服务器上的 zhihu_extract.js：
//   读到了正文 → 返回 { page, link }
//   连着 3 秒都是登录页或验证页 → 报错 NEED_LOGIN
//   45 秒还没读到 → 报错，写明知乎当时显示的是什么
async function readZhihu(link) {
  const script = await new Request(BASE + "/zhihu_extract.js").loadString();
  // 网页一直加载不完时最多等 15 秒：正文往往已经有了，先去读
  await Promise.race([zhihu.loadURL(link), wait(15)]);
  let asked = 0;
  for (let i = 0; i < 90; i++) {
    let page = { state: "loading" };
    try {
      page = JSON.parse(await zhihu.evaluateJavaScript(script));
    } catch (error) {
      // 知乎的页面正在自己刷新，等一下再试
    }
    if (page.state === "ok") return { page, link: await zhihu.evaluateJavaScript("location.href") };
    asked = page.state === "login" ? asked + 1 : 0;
    if (asked === 6) throw new Error(NEED_LOGIN);
    await wait(0.5);
  }
  const seen = await zhihu.evaluateJavaScript("location.href + ' ' + (document.body ? document.body.innerText.trim().slice(0, 80) : '')");
  throw new Error("没读到正文，知乎显示的是：" + seen);
}

// 把 body 发给服务器，返回状态码和服务器的说明
async function post(path, body) {
  const request = new Request(BASE + path);
  request.method = "POST";
  request.headers = { "Content-Type": "application/json" };
  request.body = JSON.stringify(body);
  const result = await request.loadJSON();
  return { code: request.response.statusCode, detail: typeof result.detail === "string" ? result.detail : "" };
}

// 在 web 里打开图文提取的页面（path 是 "/?app=1" 或 "/?app=1&link=..."），带着密码登录。
// 这里不执行脚本：苹果的网页窗口显示出来之前就执行脚本，有时会一直是白屏
async function open(web, path, secret) {
  const request = new Request(BASE + "/login");
  request.method = "POST";
  request.headers = { "Content-Type": "application/x-www-form-urlencoded" };
  request.body = `password=${encodeURIComponent(secret)}&next=${encodeURIComponent(path)}`;
  await web.loadRequest(request);
}

// 读一条知乎链接并发给服务器，返回知乎最后的网址
async function fetchZhihu(link, secret) {
  const result = await readZhihu(link);
  const { code, detail } = await post("/api/zhihu-page", { password: secret, link: result.link, page: result.page });
  if (code !== 200) throw new Error(detail || "服务器没有收下这条内容。");
  return result.link;
}

// 打开脚本时就带着知乎链接：图文提取的页面还没显示，先读完再显示
//   读到了 → 发给服务器，返回网址
//   知乎要登录或验证 → 把知乎那个页面显示出来，用户做完、点左上角关掉以后再读；最多显示 2 次
//   别的原因没读到 → 报错
async function firstZhihu(link, secret) {
  for (let shown = 0; ; shown++) {
    try {
      return await fetchZhihu(link, secret);
    } catch (error) {
      if (error.message !== NEED_LOGIN || shown === 2) throw error;
      await message("知乎要登录或验证一下。在下一个页面里点「登录知乎」，登录完点左上角关掉，会自动接着读。");
      await zhihu.present(true);
    }
  }
}

// 一开始打开哪个页面：
//   分享菜单或网页传来了链接 → 直接提取它
//   没有传来链接，剪贴板里有一条新的知乎或小红书链接 → 提取它（和 Mac 上点菜单栏图标一样）
//   都没有，或者剪贴板里的链接上次已经读过 → 打开空的提取页面
function firstLink() {
  const shared = findLink([...args.urls, ...args.plainTexts, args.queryParameters.link || ""].join(" "));
  if (shared) Keychain.set(LAST, shared);
  return shared || copiedLink(true);
}

// 从一段文字里找出第一个知乎或小红书链接；没有 → 空字符串
function findLink(text) {
  return (text.match(/https?:\/\/[^\s，。】]+/g) || []).find((l) => /zhihu\.com|xhslink\.com|xiaohongshu\.com|rednote\.com/.test(l)) || "";
}

// 剪贴板里的链接；没有 → 空字符串。onlyNew 是 true 时，和上一次读的链接一样也返回空字符串
function copiedLink(onlyNew) {
  const copied = findLink(Pasteboard.paste() || "");
  if (!copied || (onlyNew && Keychain.contains(LAST) && Keychain.get(LAST) === copied)) return "";
  Keychain.set(LAST, copied);
  return copied;
}

async function main() {
  let link = firstLink();
  let secret = await password();
  while ((await post("/api/phone-password", { password: secret })).code === 401) {
    Keychain.remove(KEY);  // 密码不对：删掉，重新问
    await message("密码不对");
    secret = await password();
    if (!secret) return;
  }
  if (/zhihu\.com/.test(link)) {
    try {
      link = await firstZhihu(link, secret);
    } catch (error) {
      await message(error.message);
      link = "";
    }
  }
  const web = new WebView();
  await open(web, "/?app=1" + (link && "&link=" + encodeURIComponent(link)), secret);
  let closed = false;
  const showing = web.present(true).then(() => { closed = true; });
  await wait(2);  // 等窗口完全显示出来，再开始执行脚本（原因见 open 的说明）
  // 页面显示出来以后，用户又贴了知乎链接：在后台读，页面上的内容不换掉，读完自动显示
  while (!closed) {
    await wait(0.5);
    // 页面正在跳转时执行不了，当作没有新链接
    const [wanted, ask] = JSON.parse(
      await web.evaluateJavaScript("(() => { const a = [window.phoneWanted || '', window.phoneAsk || '']; window.phoneWanted = window.phoneAsk = ''; return JSON.stringify(a); })()").catch(() => '["", ""]'),
    );
    if (ask) {  // 页面要剪贴板里的链接（见 index.html 的 phoneAsk）
      const copied = copiedLink(ask === "new");
      if (copied || ask === "any") await web.evaluateJavaScript(`window.fromPhoneClipboard(${JSON.stringify(copied)}); 1`).catch(() => {});
    }
    if (!wanted) continue;
    let problem = "";
    try {
      await fetchZhihu(wanted, secret);
    } catch (error) {
      problem = error.message;
      if (problem === NEED_LOGIN) {
        Keychain.set(LAST, "");  // 下次打开时，剪贴板里的这条链接重新算新的
        problem = "知乎要重新登录：点左上角关掉这个窗口，复制链接再打开一次图文提取，会显示登录页。";
      }
    }
    // 最后写 1：phoneDone 返回 Promise，苹果的网页窗口不认这种返回值，会当成出错
    if (!closed) await web.evaluateJavaScript(`window.phoneDone(${JSON.stringify(problem)}); 1`).catch(() => {});
  }
  await showing;
}

await main();
