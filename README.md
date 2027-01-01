<img src="xhs_ocr/static/icon.png" width="96" alt="图文提取图标">

# xhs-ocr

菜单栏小工具：在小红书或知乎里复制一个帖子的链接，点菜单栏图标，弹出的小窗口里就显示这个帖子的正文、每张图片，以及每张图片上识别出的文字。每段文字和每张图片旁边都有复制按钮。点星星收藏的帖子，可以在主界面里回看和搜索。

读取小红书笔记用的是 [XHS-Downloader](https://github.com/JoeanAmier/XHS-Downloader)（放在 vendor/XHS-Downloader）。读取知乎用 macOS 自带的网页引擎（和 Safari 同一个）在后台打开链接：专栏文章不用登录；回答要先在工具里登录一次知乎。识别图片上的文字用 DeepSeek 的 OCR 接口（每 1000 张 1.5 元）；没存 DeepSeek 的 API key，或者 DeepSeek 出错时，用 macOS 自带的文字识别，在本机完成。菜单栏应用在 Mac 上用；iPhone 上用网页版，收藏和 Mac 同步，见下面的「在服务器上部署，在 iPhone 上用」。

## 安装（只做一次）

**下载应用（推荐）**：在 [Releases](https://github.com/Solomenn/xhs-ocr/releases/tag/mac-app) 下载 xhs-ocr-mac.zip，解压后把 图文提取.app 拖进「应用程序」文件夹，双击打开，菜单栏出现图标。第一次打开时 macOS 会拦下：打开「系统设置 → 隐私与安全性」，往下找到「仍要打开」点一下。以前用 启动.command 装过的，先双击 卸载.command，不然两个会抢同一个端口。

**从源代码运行**：在终端里运行：

```bash
git clone --recursive https://github.com/Solomenn/xhs-ocr ~/xhs-ocr
```

## 存 DeepSeek 的 API key（只做一次）

右键点菜单栏图标 →「DeepSeek API key」，在弹出的框里粘贴 key，点「保存」。已经存了 key 时，框里多一个「删除已存的 key」按钮。也可以在终端里运行下面这行，按提示粘贴 key（输入时不显示，要粘贴两次）。key 存进 macOS 的钥匙串，不会写进任何文件：

```bash
security add-generic-password -U -s xhs-ocr-deepseek -a deepseek -w
```

存完马上生效，不用重启。不存的话，用 macOS 自带的文字识别。

## 使用

1. 在访达里打开 ~/xhs-ocr，双击 启动.command。第一次会安装 uv 和依赖，大约一两分钟。菜单栏出现图标后，可以关掉终端窗口。以后每次登录 Mac，图标都会自动出现。
2. 在小红书或知乎里复制帖子的链接，再点菜单栏图标。小窗口会读出剪贴板里的链接，自动开始提取。也可以把链接粘贴进小窗口的输入框，粘贴后自动开始提取（框里原来有字也一样）。知乎支持回答（zhihu.com/question/…/answer/…）和专栏文章（zhuanlan.zhihu.com/p/…），评论也一起读下来（最多 200 条评论，每条最多 100 条回复），放在帖子最后，标题右边的按钮复制全部评论。
3. 正文卡片右上角的按钮：收藏（星星），复制全部图文，复制全部文字（正文加上所有图片上的文字），复制正文。复制全部图文把标题、正文、每张图片和图上的文字按原来的顺序一次放进剪贴板，粘贴到备忘录、Pages、Word、Obsidian 等能放图片的地方，图片和文字都在。右键点图片复制这张图片；图片旁边的按钮复制这张图上识别出的文字。
4. 点小窗口输入框右边的书本图标，或者右键点菜单栏图标选"打开主界面"，打开主界面。左边是所有收藏，上面的搜索框能搜标题、正文和图片上的文字，拖动帖子可以手动排序；右边显示选中的帖子，右上角多了两个按钮：在浏览器里打开原帖、取消收藏（星星）。取消收藏后底部出现「撤销」，6 秒内点它或按 ⌘Z 就放回来。点过左边列表以后，上下方向键换帖子，Delete 键取消收藏；⌘F 跳到搜索框。右键点列表里的帖子，可以在浏览器里打开原帖、移到文件夹、取消收藏。收藏存在你的 Mac 上：~/Library/Application Support/xhs-ocr/library，每个帖子一个文件夹，里面是图片和 note.json。
5. 文件夹：主界面左边，搜索框下面是文件夹列表（全部收藏、未分类、自己建的文件夹）。点列表上面的"多选"（或者按住 ⌘ 点帖子；按住 Shift 点，选上两条之间的所有帖子）选几条，然后点"用选中的 N 条新建文件夹"输名字按回车，或者从最下面的"移到…"选一个文件夹。也可以把一条帖子直接拖到文件夹上。鼠标移到文件夹上，右边的铅笔改名、× 删掉文件夹（里面的帖子回到"未分类"，不会删掉）。
6. 自动收藏：右键点菜单栏图标，勾上"读取后自动收藏到「未分类」"，以后每读一条帖子都自动收藏，不用点星星；不勾（默认）就只在点星星时收藏。

## 登录知乎（读知乎回答时要用，只做一次）

读知乎回答时如果提示"这条知乎内容要登录才能看"，点提示后面的"登录知乎"按钮（或者右键点菜单栏图标选"登录知乎"），在弹出的窗口里用知乎 App 扫码登录。登录成功后窗口自动关掉，小窗口重新读取刚才那个回答。登录状态保存在你的 Mac 上，以后不用再登录。

## 在服务器上部署，在 iPhone 上用

服务器上跑同一个网页服务，用你的域名提供 https 访问，iPhone 用 Safari 打开。打开网页要输密码，iPhone 上输一次，一年内不用再输。服务器上识别图片文字只用 DeepSeek（服务器上没有 macOS 自带的文字识别）。

### 1. 把域名指向服务器

在域名服务商那里加一条 A 记录，例如把 xhs.example.com 指向服务器的 IP。服务器的防火墙要放行 80 和 443 端口。

### 2. 在服务器上安装（Ubuntu / Debian）

```bash
git clone --recursive https://github.com/Solomenn/xhs-ocr ~/xhs-ocr
cd ~/xhs-ocr && bash deploy/install-server.sh xhs.example.com
```

deploy/install-server.sh 会：装 uv 和依赖、装读知乎用的 Chromium、写配置文件 ~/.config/xhs-ocr/env（里面有随机生成的网页密码）、装一个开机自动运行的服务 xhs-ocr、装 Caddy 把 https://xhs.example.com 接到服务上（证书自动申请和续期）。以后要更新，再运行一次同样的命令就行。

### 3. 填 DeepSeek API key，看网页密码

```bash
nano ~/.config/xhs-ocr/env      # 在 DEEPSEEK_API_KEY= 后面填 key；XHS_OCR_PASSWORD= 后面是网页密码，可以改
sudo systemctl restart xhs-ocr
```

收藏存在配置文件里 XHS_OCR_LIBRARY 写的文件夹（默认 ~/xhs-ocr-library）。看日志：journalctl -u xhs-ocr -n 50

### 4. iPhone 上

1. 用 Safari 打开 https://xhs.example.com，输一次密码。点底部的分享按钮 →"添加到主屏幕"，以后从主屏幕的"图文提取"图标打开。
2. 建快捷指令，以后在小红书 App 里点"分享"就能直接提取：
   1. 打开"快捷指令"App，点右上角的 +。
   2. 点底部的 ⓘ，打开"在共享表单中显示"；"共享表单类型"只留"URL"和"文本"。
   3. 添加动作"URL 编码"，编码的内容选"快捷指令输入"。
   4. 添加动作"文本"，内容填：https://xhs.example.com/?link= ，后面接上一步的"URL 编码后的文本"。
   5. 添加动作"打开 URL"，URL 选上一步的"文本"。
   6. 把快捷指令命名为"图文提取"。
   7. 在小红书 App 里点"分享"→"更多"→"图文提取"。
3. 手机端：页面和电脑端一样，收藏也是同一份，知乎帖子由 iPhone 自己在后台读（知乎会拒绝服务器），小红书仍由服务器读，贴进链接就自动分开处理。用 Safari 打开 https://xhs.example.com/iphone ，照页面上的步骤装一次（用免费的 Scriptable App），以后点 Scriptable 里的"图文提取"打开。从 Safari 或主屏幕图标打开的页面里贴知乎链接，会自动跳到手机端。复制了新链接再打开或回到手机端，会自动开始提取；也可以点输入框右边的粘贴图标。知乎要登录时会显示登录页，登录后自动接着读。

### 5. Mac 和 iPhone 同步收藏

右键点 Mac 菜单栏图标 →「iPhone 同步」，填 https://xhs.example.com 和网页密码，点「保存」。以后两边的收藏自动保持一样：在哪边收藏、取消收藏、移到文件夹、改文件夹名，另一边都跟着变，图片和图上的文字也一起同步。

- 第一次同步时，两边原有的收藏合在一起。
- Mac 上改动后马上同步；iPhone 上的改动，Mac 开着时 30 秒内同步过来，Mac 没开就等下次打开。
- iPhone 上切到别的 App 再回来，收藏列表自动更新。
- 右键菜单里「iPhone 同步」后面写着几点同步完的；没同步成时写着原因。
- 不想同步了，点「iPhone 同步」→「停止同步」，两边的收藏都留着。

## 退出和卸载

右键点菜单栏图标可以退出；退出后想再用，双击 启动.command。想彻底停掉、登录时也不再自动启动，双击 卸载.command。

## 更新 XHS-Downloader

小红书改了网页、读取失败时，更新 XHS-Downloader 到最新版：

```bash
cd ~/xhs-ocr && git submodule update --remote vendor/XHS-Downloader
```

## 许可证

GPL-3.0，和 XHS-Downloader 一样。
