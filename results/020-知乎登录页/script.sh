# 手机端要登录时打开的是 https://www.zhihu.com/signin?next=%2F ，看它在 iPhone 的网页窗口里是不是空白
W="$(mktemp -d)"; APP="$W/L.app"; mkdir -p "$APP"
cat > "$W/main.swift" <<'SW'
import UIKit
import WebKit
var log = ""; let doc = NSHomeDirectory() + "/Documents/"
func say(_ s: String) { log += s + "\n"; try? log.write(toFile: doc + "log.txt", atomically: true, encoding: .utf8) }
let urls = ["https://www.zhihu.com/signin?next=%2F", "https://www.zhihu.com/", "https://www.zhihu.com/account/unhuman?type=S6E3V1&need_login=true"]
class D: UIResponder, UIApplicationDelegate { var window: UIWindow?; var v: WKWebView!
  func application(_ a: UIApplication, didFinishLaunchingWithOptions o: [UIApplication.LaunchOptionsKey: Any]?) -> Bool { window = UIWindow(frame: UIScreen.main.bounds); window!.rootViewController = UIViewController(); window!.makeKeyAndVisible(); go(0, 0); return true }
  // 每个地址试两种：一开始就显示；先在看不见的窗口里打开 4 秒，再显示出来
  func go(_ n: Int, _ m: Int) { if n == urls.count { say("完"); return }; v?.removeFromSuperview(); v = WKWebView(frame: m == 0 ? window!.bounds : .zero); if m == 0 { window!.rootViewController!.view.addSubview(v) }; v.load(URLRequest(url: URL(string: urls[n])!))
    DispatchQueue.main.asyncAfter(deadline: .now() + (m == 0 ? 0 : 4)) { [self] in if m == 1 { v.frame = window!.bounds; window!.rootViewController!.view.addSubview(v) }
      for s in [3.0, 9.0] { DispatchQueue.main.asyncAfter(deadline: .now() + s) { [self] in v.evaluateJavaScript("location.href+' | 字数 '+document.body.innerText.trim().length+' | '+document.body.innerText.trim().slice(0,120).replace(/\\n+/g,' / ')") { [self] r, e in say("\(n)-\(m) \(Int(s))秒 \(r ?? "\(e!)")")
        v.takeSnapshot(with: nil) { [self] i, _ in try? i?.pngData()?.write(to: URL(fileURLWithPath: doc + "\(n)-\(m)-\(Int(s)).png")); if s > 5 { go(m == 1 ? n + 1 : n, 1 - m) } } } } } } } }
UIApplicationMain(CommandLine.argc, CommandLine.unsafeArgv, nil, NSStringFromClass(D.self))
SW
cat > "$APP/Info.plist" <<'P'
<?xml version="1.0" encoding="UTF-8"?><!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd"><plist version="1.0"><dict><key>CFBundleIdentifier</key><string>t.login</string><key>CFBundleExecutable</key><string>L</string><key>CFBundleName</key><string>L</string><key>CFBundlePackageType</key><string>APPL</string><key>UILaunchScreen</key><dict/><key>LSRequiresIPhoneOS</key><true/><key>MinimumOSVersion</key><string>17.0</string></dict></plist>
P
xcrun -sdk iphonesimulator swiftc -target arm64-apple-ios17.0-simulator "$W/main.swift" -o "$APP/L" 2>&1 | grep error; codesign -f -s - "$APP" 2>/dev/null
ID=$(xcrun simctl list devices available | grep iPhone | head -1 | grep -oE '[0-9A-F-]{36}'); xcrun simctl bootstatus "$ID" -b >/dev/null; xcrun simctl install "$ID" "$APP"; xcrun simctl launch "$ID" t.login >/dev/null; C=$(xcrun simctl get_app_container "$ID" t.login data)
for i in $(seq 1 120); do grep -q '^完' "$C/Documents/log.txt" 2>/dev/null && break; sleep 1; done; cat "$C/Documents/log.txt"; cp "$C"/Documents/*.png "$OUT/"
