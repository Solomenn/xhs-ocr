# 在 iPhone 模拟器里用 WKWebView（Scriptable 的 WebView 就是它）打开知乎，执行仓库里的 zhihu_extract.js，看手机版页面能不能读出正文
W="$(mktemp -d)"; APP="$W/T.app"; mkdir -p "$APP"
git fetch -q origin main && git show FETCH_HEAD:xhs_ocr/zhihu_extract.js > "$APP/extract.js"
cat > "$W/main.swift" <<'SW'
import UIKit
import WebKit
let urls = ["https://www.zhihu.com/question/2117593105037893837/answer/2117982404795286015?share_code=abc&utm_psn=1", "https://www.zhihu.com/question/2069036702111360902/answer/2069113507560404365", "https://www.zhihu.com/answer/2069113507560404365", "https://zhuanlan.zhihu.com/p/2106675320329856322?share_code=x", "https://zhuanlan.zhihu.com/p/2040123971681658644"]
var log = ""
func say(_ s: String) { log += s + "\n"; try? log.write(toFile: NSHomeDirectory() + "/Documents/log.txt", atomically: true, encoding: .utf8) }
class D: UIResponder, UIApplicationDelegate, WKNavigationDelegate {
  var window: UIWindow?; var v: WKWebView!; var n = 0; var t = 0
  func application(_ a: UIApplication, didFinishLaunchingWithOptions o: [UIApplication.LaunchOptionsKey: Any]?) -> Bool {
    window = UIWindow(frame: UIScreen.main.bounds); let c = UIViewController(); v = WKWebView(frame: window!.bounds); c.view.addSubview(v); window!.rootViewController = c; window!.makeKeyAndVisible(); go(); return true }
  func go() { if n == urls.count { say("完"); return }; t = 0; last = ""; say("===== " + urls[n]); v.navigationDelegate = self; started = false; v.load(URLRequest(url: URL(string: urls[n])!)) }
  var last = ""; var started = false
  func webView(_ w: WKWebView, didFinish x: WKNavigation!) { say("  加载完 " + (v.url?.absoluteString ?? "")); if !started { started = true; poll() } }
  func webView(_ w: WKWebView, decidePolicyFor r: WKNavigationResponse, decisionHandler h: @escaping (WKNavigationResponsePolicy) -> Void) { if let q = r.response as? HTTPURLResponse, r.isForMainFrame { say("  返回码 \(q.statusCode) \(q.url?.absoluteString ?? "")") }; h(.allow) }
  func poll() {
    let js = try! String(contentsOfFile: Bundle.main.path(forResource: "extract", ofType: "js")!, encoding: .utf8)
    v.evaluateJavaScript(js) { [self] r, e in t += 1
      let s = (r as? String) ?? "脚本出错"; let k = String(s.prefix(60))
      if k != last { last = k; say("  第\(t)次 " + String(s.prefix(160)))
        if s.contains("\"login\"") { v.evaluateJavaScript("location.href+' | '+document.body.innerText.slice(0,300).replace(/\\n+/g,' / ')+' | 弹窗 '+[...document.querySelectorAll('.signFlowModal,.SignContainer-content')].length+' | 自带数据 '+!!document.getElementById('js-initialData')") { r, _ in say("  当时的页面 " + ((r as? String) ?? "")) } } }
      if !s.contains("\"ok\"") && t < 90 { DispatchQueue.main.asyncAfter(deadline: .now() + 0.3) { [self] in poll() }; return }
      n += 1; DispatchQueue.main.asyncAfter(deadline: .now() + 1) { [self] in go() } } } }
UIApplicationMain(CommandLine.argc, CommandLine.unsafeArgv, nil, NSStringFromClass(D.self))
SW
cat > "$APP/Info.plist" <<'P'
<?xml version="1.0" encoding="UTF-8"?><!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd"><plist version="1.0"><dict><key>CFBundleIdentifier</key><string>t.zhihu</string><key>CFBundleExecutable</key><string>T</string><key>CFBundleName</key><string>T</string><key>CFBundlePackageType</key><string>APPL</string><key>UILaunchScreen</key><dict/><key>LSRequiresIPhoneOS</key><true/><key>MinimumOSVersion</key><string>17.0</string></dict></plist>
P
xcrun -sdk iphonesimulator swiftc -parse-as-library -target arm64-apple-ios17.0-simulator "$W/main.swift" -o "$APP/T" 2>/dev/null || xcrun -sdk iphonesimulator swiftc -target arm64-apple-ios17.0-simulator "$W/main.swift" -o "$APP/T" || exit 1
codesign -f -s - "$APP"
ID=$(xcrun simctl list devices available | grep -E 'iPhone' | head -1 | grep -oE '[0-9A-F-]{36}'); xcrun simctl list devices available | grep iPhone | head -1
xcrun simctl bootstatus "$ID" -b >/dev/null; xcrun simctl install "$ID" "$APP"; xcrun simctl launch "$ID" t.zhihu
C=$(xcrun simctl get_app_container "$ID" t.zhihu data)
for i in $(seq 1 240); do grep -q '^完' "$C/Documents/log.txt" 2>/dev/null && break; sleep 1; done
cat "$C/Documents/log.txt"; cp "$C"/Documents/*.png "$OUT/"
