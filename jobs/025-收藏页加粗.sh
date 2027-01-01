# 真的服务器程序 + iPhone 模拟器 + 真的知乎和小红书。模拟器里的小程序提供 Scriptable 的那些对象，原样运行 /iphone.js
git fetch -q origin phone && git checkout -q -f FETCH_HEAD && git submodule update -q --init --recursive
W="$(mktemp -d)"; APP="$W/S.app"; mkdir -p "$APP"
XHS_OCR_PASSWORD=pass1 XHS_OCR_LIBRARY="$W/lib" XHS_OCR_PORT=5670 uv run python -m xhs_ocr --server-only > "$OUT/server.log" 2>&1 &
SRV=$!
for i in $(seq 1 60); do curl -s http://127.0.0.1:5670/login >/dev/null && break; sleep 1; done
cat > "$APP/shim.js" <<'JS'
const P = (f) => new Promise((ok, no) => f((v, e) => (e ? no(new Error(e)) : ok(v === undefined ? undefined : v))));
class Alert { addAction() {} addSecureTextField() {} textFieldValue() { return __pw(); } present() { __say("弹框：" + this.message); return Promise.resolve(0); } }
class Request { constructor(u) { this.url = u; this.method = "GET"; this.headers = {}; this.body = ""; }
  async loadString() { const r = JSON.parse(await P((c) => __req(this.url, this.method, this.headers, this.body, c))); this.response = { statusCode: r.code }; return r.text; } async loadJSON() { return JSON.parse(await this.loadString()); } }
class WebView { constructor() { this.id = __web(); } loadURL(u) { return P((c) => __load(this.id, u, "GET", {}, "", c)); } loadRequest(r) { return P((c) => __load(this.id, r.url, r.method, r.headers, r.body, c)); }
  async evaluateJavaScript(s) { return JSON.parse(await P((c) => __eval(this.id, s, c)))[0]; } present() { return P((c) => __present(this.id, c)); } }
const __kc = {}; const Keychain = { contains: (k) => k in __kc, get: (k) => __kc[k], set: (k, v) => { __kc[k] = v; }, remove: (k) => { delete __kc[k]; } };
const Timer = { schedule: (ms, r, f) => __timer(ms, f) }; const Script = { complete() { __say("脚本结束"); } }; const Pasteboard = { paste: () => "看看这个回答 https://www.zhihu.com/question/2069036702111360902/answer/2069113507560404365?share_code=abc&utm_psn=1" };
const args = { urls: [], plainTexts: [], queryParameters: {} };
JS
curl -s http://127.0.0.1:5670/iphone.js | sed 's#https://xhs.example.com#http://127.0.0.1:5670#' > "$APP/user.js"
cat > "$W/main.swift" <<'SW'
import UIKit
import WebKit
import JavaScriptCore
var log = ""; let doc = NSHomeDirectory() + "/Documents/"
func say(_ s: String) { log += s + "\n"; try? log.write(toFile: doc + "log.txt", atomically: true, encoding: .utf8) }
class Nav: NSObject, WKNavigationDelegate { var cb: JSValue?
  func fin(_ e: Error?) { let c = cb; cb = nil; if let e = e { c?.call(withArguments: [NSNull(), e.localizedDescription]) } else { c?.call(withArguments: [NSNull()]) } }
  func webView(_ w: WKWebView, didFinish n: WKNavigation!) { fin(nil) }
  func webView(_ w: WKWebView, didFail n: WKNavigation!, withError e: Error) { fin(e) }
  func webView(_ w: WKWebView, didFailProvisionalNavigation n: WKNavigation!, withError e: Error) { fin(e) } }
class D: UIResponder, UIApplicationDelegate { var window: UIWindow?; let js = JSContext()!; var webs: [(WKWebView, Nav)] = []; var shown: WKWebView?; var closeCb: JSValue?
  func application(_ a: UIApplication, didFinishLaunchingWithOptions o: [UIApplication.LaunchOptionsKey: Any]?) -> Bool {
    window = UIWindow(frame: UIScreen.main.bounds); window!.rootViewController = UIViewController(); window!.makeKeyAndVisible()
    js.exceptionHandler = { _, e in say("脚本异常 \(e!)") }
    func def(_ n: String, _ b: Any) { js.setObject(b, forKeyedSubscript: n as NSString) }
    let s: @convention(block) (String) -> Void = { say("  " + $0) }; def("__say", s)
    let pw: @convention(block) () -> String = { "pass1" }; def("__pw", pw)
    let tm: @convention(block) (Double, JSValue) -> Void = { ms, f in DispatchQueue.main.asyncAfter(deadline: .now() + ms / 1000) { f.call(withArguments: []) } }; def("__timer", tm)
    func mk(_ u: String, _ m: String, _ h: JSValue, _ b: String) -> URLRequest { var r = URLRequest(url: URL(string: u)!); r.httpMethod = m; if m != "GET" { r.httpBody = b.data(using: .utf8) }; for (k, v) in (h.toDictionary() as? [String: String]) ?? [:] { r.setValue(v, forHTTPHeaderField: k) }; return r }
    let rq: @convention(block) (String, String, JSValue, String, JSValue) -> Void = { u, m, h, b, c in URLSession.shared.dataTask(with: mk(u, m, h, b)) { d, r, e in DispatchQueue.main.async { if let e = e { c.call(withArguments: [NSNull(), e.localizedDescription]); return }
      let o: [String: Any] = ["code": (r as! HTTPURLResponse).statusCode, "text": String(data: d!, encoding: .utf8) ?? ""]; c.call(withArguments: [String(data: try! JSONSerialization.data(withJSONObject: o), encoding: .utf8)!]) } }.resume() }; def("__req", rq)
    let wb: @convention(block) () -> Int = { [self] in let v = WKWebView(frame: .zero); let n = Nav(); v.navigationDelegate = n; webs.append((v, n)); return webs.count - 1 }; def("__web", wb)
    let ld: @convention(block) (Int, String, String, JSValue, String, JSValue) -> Void = { [self] i, u, m, h, b, c in webs[i].1.cb = c; webs[i].0.load(mk(u, m, h, b)) }; def("__load", ld)
    let ev: @convention(block) (Int, String, JSValue) -> Void = { [self] i, t, c in webs[i].0.evaluateJavaScript(t) { r, e in if let e = e { c.call(withArguments: [NSNull(), e.localizedDescription]); return }
      c.call(withArguments: [String(data: try! JSONSerialization.data(withJSONObject: [r ?? NSNull()]), encoding: .utf8)!]) } }; def("__eval", ev)
    let pr: @convention(block) (Int, JSValue) -> Void = { [self] i, c in let v = webs[i].0; v.frame = window!.bounds; window!.rootViewController!.view.addSubview(v); shown = v; closeCb = c }; def("__present", pr)
    let rd = { (n: String) in try! String(contentsOfFile: Bundle.main.path(forResource: n, ofType: "js")!, encoding: .utf8) }
    js.evaluateScript(rd("shim")); js.evaluateScript("(async () => {" + rd("user") + "\n})().catch((e) => __say('脚本出错 ' + e));"); step(0); return true }
  let steps: [(String, String)] = [("知乎回答（剪贴板里的）", ""), ("知乎专栏文章（贴进去）", "https://zhuanlan.zhihu.com/p/2040123971681658644?share_code=x"), ("小红书（贴进去）", "https://xhslink.com/o/Ab6jVYsCN1m"), ("知乎回答（再贴一条）", "https://www.zhihu.com/question/2117593105037893837/answer/2117982404795286015")]
  func step(_ n: Int) { if n == steps.count { lib(); return }; let t0 = Date(); if n == 3 { run("input.value=''; document.querySelector(\"button[title='粘贴']\").click(); 1") { _ in } } else if n > 0 { run("input.value=\(quote(steps[n].1)); form.requestSubmit(); 1") { _ in } }
    DispatchQueue.main.asyncAfter(deadline: .now() + 1) { self.watch(n, t0) } }
  func quote(_ s: String) -> String { "\"" + s + "\"" }
  func run(_ c: String, _ f: @escaping (Any?) -> Void) { guard let v = shown else { f(nil); return }; v.evaluateJavaScript(c) { r, e in f(r) } }
  func watch(_ n: Int, _ t0: Date) { let dt = Date().timeIntervalSince(t0)
    run("JSON.stringify([window.__state, document.getElementById('status')?.innerText, document.querySelector('#result h1')?.innerText, document.querySelector('#result .muted')?.innerText, (document.querySelector('#result .card .text')?.innerText||'').replace(/\\s/g,'').length, document.querySelectorAll('#result .pic img.loaded').length, [...document.querySelectorAll('#result .row .text')].map(e=>e.innerText.length).join(',')])") { [self] r in
      let s = (r as? String) ?? "还没打开"
      if s.hasPrefix("[\"done\"") || s.hasPrefix("[\"error\"") || dt > 90 { say("\(steps[n].0)：\(Int(dt))秒 \(s)")
        shown?.takeSnapshot(with: nil) { [self] i, _ in try? i?.pngData()?.write(to: URL(fileURLWithPath: doc + "\(n).png")); run("document.querySelector(\"button[title='收藏']\")?.click(); 1") { _ in DispatchQueue.main.asyncAfter(deadline: .now() + 2) { self.step(n + 1) } } }; return }
      DispatchQueue.main.asyncAfter(deadline: .now() + 0.5) { self.watch(n, t0) } } }
  func pic(_ n: String, _ then: @escaping () -> Void) { shown?.takeSnapshot(with: nil) { i, _ in try? i?.pngData()?.write(to: URL(fileURLWithPath: doc + n + ".png")); then() } }
  func wait(_ s: Double, _ f: @escaping () -> Void) { DispatchQueue.main.asyncAfter(deadline: .now() + s, execute: f) }
  func lib() { run("location.href='/library.html'; 1") { _ in }; wait(5) { [self] in
    run("show(notes.find(n=>n.source=='zhihu'&&(n.styles||[]).length).id); JSON.stringify(notes.map(n=>[n.source,n.title,n.desc.length,n.images.length,(n.styles||[]).length,document.querySelectorAll('.b.h').length]))") { [self] r in say("收藏页：\(r ?? "没有")"); wait(1.5) { [self] in pic("a") { [self] in
    run("setType({font:'song'}); 1") { [self] _ in wait(5) { [self] in run("[...document.fonts].filter(f=>f.status=='loaded').length") { r in say("宋体下载了 \(r ?? 0) 个小文件") }; pic("b") { [self] in
    run("setType({font:'song',size:17}); document.querySelector('.bold,.b.h').scrollIntoView({block:'center'}); 1") { [self] _ in wait(5) { [self] in pic("c") { [self] in
    run("setType({font:'hei',size:17}); const r=document.createRange(); r.selectNodeContents(document.querySelectorAll('.b')[1]); getSelection().addRange(r); 1") { [self] _ in wait(1) { [self] in pic("d") { [self] in
    run("pill.dispatchEvent(new PointerEvent('pointerdown',{bubbles:true,cancelable:true})); 1") { [self] _ in wait(1.5) { [self] in run("JSON.stringify(notes.find(n=>n.id==current).marks)") { r in say("划线：\(r ?? "没有")") }; pic("e") { [self] in
    run("art.querySelector('.comments')?.scrollIntoView(); 1") { [self] _ in wait(1) { [self] in pic("f") { say("完") } } } } } } } } } } } } } } } } } } } } }
UIApplicationMain(CommandLine.argc, CommandLine.unsafeArgv, nil, NSStringFromClass(D.self))
SW
cat > "$APP/Info.plist" <<'P'
<?xml version="1.0" encoding="UTF-8"?><!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd"><plist version="1.0"><dict><key>CFBundleIdentifier</key><string>t.phone</string><key>CFBundleExecutable</key><string>S</string><key>CFBundleName</key><string>S</string><key>CFBundlePackageType</key><string>APPL</string><key>UILaunchScreen</key><dict/><key>LSRequiresIPhoneOS</key><true/><key>MinimumOSVersion</key><string>17.0</string><key>NSAppTransportSecurity</key><dict><key>NSAllowsArbitraryLoads</key><true/></dict></dict></plist>
P
xcrun -sdk iphonesimulator swiftc -target arm64-apple-ios17.0-simulator "$W/main.swift" -o "$APP/S" 2>&1 | grep error; codesign -f -s - "$APP" 2>/dev/null
ID=$(xcrun simctl list devices available | grep iPhone | head -1 | grep -oE '[0-9A-F-]{36}'); xcrun simctl bootstatus "$ID" -b >/dev/null; xcrun simctl install "$ID" "$APP"; xcrun simctl launch "$ID" t.phone >/dev/null; C=$(xcrun simctl get_app_container "$ID" t.phone data)
( for i in $(seq 1 420); do [ -f "$C/Documents/0.png" ] && { xcrun simctl io "$ID" screenshot "$OUT/屏幕.png" >/dev/null 2>&1; break; }; sleep 0.3; done ) &
for i in $(seq 1 420); do grep -q '^完' "$C/Documents/log.txt" 2>/dev/null && break; sleep 1; done
cat "$C/Documents/log.txt"; cp "$C"/Documents/*.png "$OUT/"; kill $SRV
