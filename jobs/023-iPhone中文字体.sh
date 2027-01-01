W="$(mktemp -d)"; APP="$W/F.app"; mkdir -p "$APP"
cat > "$APP/f.html" <<'H'
<meta charset=utf-8><meta name=viewport content="width=device-width"><body style="font-size:20px;margin:70px 10px"><script>
const fs=["-apple-system","PingFang SC","Songti SC","STSong","Kaiti SC","STKaiti","Yuanti SC","Heiti SC","ui-serif","ui-rounded","serif","Hiragino Mincho ProN","Noto Serif SC"];
const c=document.createElement("canvas").getContext("2d");
function px(f){c.canvas.width=400;c.canvas.height=60;c.font="40px "+(f.includes("-")||f=="serif"?f:'"'+f+'"');c.fillText("国学读书适合",2,45);const d=c.getImageData(0,0,400,60).data;let h=0;for(let i=3;i<d.length;i+=4)h=(h*31+d[i])>>>0;return h}
window.out=fs.map(f=>{document.body.insertAdjacentHTML("beforeend",`<div style='font-family:${f.includes("-")||f=="serif"?f:'"'+f+'"'}'>${f} 训练读书适合划线</div>`);return f+"="+px(f)}).join("\n")</script>
H
cat > "$W/main.swift" <<'SW'
import UIKit
import WebKit
class D: UIResponder, UIApplicationDelegate { var window: UIWindow?; var v: WKWebView!
  func application(_ a: UIApplication, didFinishLaunchingWithOptions o: [UIApplication.LaunchOptionsKey: Any]?) -> Bool { window = UIWindow(frame: UIScreen.main.bounds); let c = UIViewController(); v = WKWebView(frame: window!.bounds); c.view.addSubview(v); window!.rootViewController = c; window!.makeKeyAndVisible()
    v.loadFileURL(Bundle.main.url(forResource: "f", withExtension: "html")!, allowingReadAccessTo: Bundle.main.bundleURL)
    DispatchQueue.main.asyncAfter(deadline: .now() + 3) { [self] in v.evaluateJavaScript("out") { [self] r, _ in let doc = NSHomeDirectory() + "/Documents/"; v.takeSnapshot(with: nil) { i, _ in try? i!.pngData()!.write(to: URL(fileURLWithPath: doc + "f.png")); let fam = UIFont.familyNames.filter { $0.contains("SC") || $0.contains("Song") || $0.contains("Kai") }.joined(separator: ","); try? ((r as? String ?? "") + "\n" + fam).write(toFile: doc + "log.txt", atomically: true, encoding: .utf8) } } }; return true } }
UIApplicationMain(CommandLine.argc, CommandLine.unsafeArgv, nil, NSStringFromClass(D.self))
SW
cat > "$APP/Info.plist" <<'P'
<?xml version="1.0" encoding="UTF-8"?><!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd"><plist version="1.0"><dict><key>CFBundleIdentifier</key><string>t.font</string><key>CFBundleExecutable</key><string>F</string><key>CFBundleName</key><string>F</string><key>CFBundlePackageType</key><string>APPL</string><key>UILaunchScreen</key><dict/><key>LSRequiresIPhoneOS</key><true/><key>MinimumOSVersion</key><string>17.0</string></dict></plist>
P
xcrun -sdk iphonesimulator swiftc -target arm64-apple-ios17.0-simulator "$W/main.swift" -o "$APP/F" 2>&1 | grep error; codesign -f -s - "$APP" 2>/dev/null
ID=$(xcrun simctl list devices available | grep iPhone | head -1 | grep -oE '[0-9A-F-]{36}'); xcrun simctl bootstatus "$ID" -b >/dev/null; xcrun simctl install "$ID" "$APP"; xcrun simctl launch "$ID" t.font >/dev/null; C=$(xcrun simctl get_app_container "$ID" t.font data); sleep 8; cat "$C/Documents/log.txt"; cp "$C/Documents/f.png" "$OUT/"
