# 在 iPhone 模拟器里用 WKWebView（Scriptable 的 WebView 就是它）打开知乎，执行仓库里的 zhihu_extract.js，看手机版页面能不能读出正文
W="$(mktemp -d)"; APP="$W/T.app"; mkdir -p "$APP"
git fetch -q origin phone && git show FETCH_HEAD:xhs_ocr/zhihu_extract.js > "$APP/extract.js"
cat > "$W/main.swift" <<'SW'
import UIKit
import WebKit
let urls = ["https://zhuanlan.zhihu.com/p/28852607", "https://www.zhihu.com/question/2117593105037893837/answer/2117982404795286015"]
var log = ""
func say(_ s: String) { log += s + "\n"; try? log.write(toFile: NSHomeDirectory() + "/Documents/log.txt", atomically: true, encoding: .utf8) }
class D: UIResponder, UIApplicationDelegate {
  var window: UIWindow?; var v: WKWebView!; var n = 0; var t = 0
  func application(_ a: UIApplication, didFinishLaunchingWithOptions o: [UIApplication.LaunchOptionsKey: Any]?) -> Bool {
    window = UIWindow(frame: UIScreen.main.bounds); let c = UIViewController(); v = WKWebView(frame: window!.bounds); c.view.addSubview(v); window!.rootViewController = c; window!.makeKeyAndVisible(); go(); return true }
  func go() { if n == urls.count { say("完"); return }; t = 0; say("===== " + urls[n]); v.load(URLRequest(url: URL(string: urls[n])!)); poll() }
  func poll() { DispatchQueue.main.asyncAfter(deadline: .now() + 1) { [self] in
    let js = try! String(contentsOfFile: Bundle.main.path(forResource: "extract", ofType: "js")!, encoding: .utf8)
    v.evaluateJavaScript(js) { [self] r, e in t += 1
      let s = (r as? String) ?? "出错 \(String(describing: e))"
      let end = !s.contains("\"loading\"") && r != nil
      if end || t % 8 == 0 { say("\(t)s " + String(s.prefix(700))) }
      if !end && t < 40 { poll(); return }
      v.evaluateJavaScript("JSON.stringify({url:location.href,title:document.title,ua:navigator.userAgent,classes:[...new Set([...document.querySelectorAll('[class]')].flatMap(e=>[...e.classList]).filter(c=>/RichText|RichContent|Answer|Post|Question|Author|sign|Modal|OpenIn|collaps/i.test(c)))].slice(0,90),names:[...document.querySelectorAll('[name]')].map(e=>e.className+':'+e.getAttribute('name')).slice(0,10),rich:[...document.querySelectorAll('.RichText')].map(e=>e.innerText.length),full:(()=>{try{const e=JSON.parse(document.getElementById('js-initialData').textContent).initialState.entities;return ['answers','articles'].flatMap(k=>Object.values(e[k]||{}).map(v=>{const d=new DOMParser().parseFromString(v.content||'','text/html').body;d.querySelectorAll('noscript').forEach(n=>n.remove());return [k,v.id,v.author&&v.author.name,d.textContent.replace(/\\s/g,'').length,d.textContent.slice(-40)]}))}catch(x){return String(x)}})(),got:[...document.querySelectorAll('.RichText')].map(e=>[e.innerText.replace(/\\s/g,'').length,e.innerText.slice(-40)]),body:document.body.innerText.slice(0,500)})") { [self] r, _ in
        say("页面 " + ((r as? String) ?? "无")); v.takeSnapshot(with: nil) { [self] i, _ in try? i?.pngData()?.write(to: URL(fileURLWithPath: NSHomeDirectory() + "/Documents/\(n).png")); n += 1; go() } } } } } }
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
for i in $(seq 1 120); do grep -q '^完' "$C/Documents/log.txt" 2>/dev/null && break; sleep 1; done
cat "$C/Documents/log.txt"; cp "$C"/Documents/*.png "$OUT/"
