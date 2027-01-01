cat > a.swift <<'S'
import Cocoa
import WebKit
class N: NSObject, WKNavigationDelegate { var did=false; let v = WKWebView(frame: NSRect(x:0,y:0,width:1000,height:800)); func go(){ v.navigationDelegate=self; v.load(URLRequest(url: URL(string:"https://zhuanlan.zhihu.com/p/2040123971681658644")!)) }
 func webView(_ w: WKWebView, didFinish n: WKNavigation!) { DispatchQueue.main.asyncAfter(deadline:.now()+12){ if self.did {return}; self.did=true; w.callAsyncJavaScript("""
 const g=async u=>{try{const r=await fetch(u,{credentials:'include'});const t=await r.text();return r.status+' '+t}catch(e){return ''+e}};
 for(let i=0;i<40&&!document.getElementById("js-initialData");i++) await new Promise(r=>setTimeout(r,500));
 const d=JSON.parse(document.getElementById('js-initialData')?.textContent||'{}');const a=Object.values(d.initialState?.entities?.articles||{})[0];
 const c=await g('https://www.zhihu.com/api/v4/comment_v5/articles/2040123971681658644/root_comment?order_by=score&limit=3');
 const e=await g('https://www.zhihu.com/api/v4/me/sticker-groups/emoji');
 return [location.href,JSON.stringify(a?.author)?.slice(0,700),c.slice(0,2500),e.length+' '+e.slice(0,900)].join('\\n----\\n')
 """, arguments: [:], in: nil, in: .page) { r in print(r); exit(0) } } } }
let n=N(); n.go(); NSApplication.shared.run()
S
swiftc a.swift -o a 2>&1 | grep error; ./a & P=$!; for i in $(seq 60); do kill -0 $P 2>/dev/null || break; sleep 1; done; kill $P 2>/dev/null
