// 图文提取：在 iPhone 的 Scriptable App 里运行。
// 真正的脚本放在服务器上（xhs_ocr/static/iphone-run.js），每次运行时取最新的，所以这里粘贴一次，以后不用再改。
const BASE = "https://xhs.example.com";  // 服务器的网址（在 /iphone 页面复制脚本时自动换成你的）
const code = await new Request(BASE + "/iphone-run.js").loadString();
await eval("(async () => {" + code + "\n})()");
Script.complete();
